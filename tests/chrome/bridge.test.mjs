import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { connect, createFolder, disconnect, folders, sendClip } from '../../extensions/iris-chrome/bridge.mjs';

const libraryId = '11111111-1111-4111-8111-111111111111';
const root = { id: '22222222-2222-4222-8222-222222222222', name: '插画', parentId: null };
const child = { id: '33333333-3333-4333-8333-333333333333', name: '建筑', parentId: root.id };
const listing = { libraryId, libraryName: '测试', folders: [root], busy: false };
const token = 'A'.repeat(42) + '_';
const clip = 'IRISCLIP/1\n{}';

function install(t) {
  const session = {}, local = {}, requests = [];
  const storage = data => ({
    get: async key => ({ [key]: data[key] }),
    setAccessLevel: async ({accessLevel}) => assert.equal(accessLevel, 'TRUSTED_CONTEXTS'),
    set: async entries => Object.assign(data, entries),
    remove: async key => { delete data[key]; },
  });
  globalThis.chrome = {
    runtime: { id: 'a'.repeat(32), getManifest: () => ({ version: '0.3.2' }) },
    storage: { session: storage(session), local: storage(local), onChanged: { addListener() {} } },
  };
  t.after(() => { delete globalThis.chrome; });
  const fetch = t.mock.method(globalThis, 'fetch', async (url, options) => {
    requests.push({ url, ...options });
    const response = url.endsWith('/create') ? child :
      url.endsWith('/import') ? { status: 'pending', message: '请在 Iris 确认。' } :
      url.endsWith('/connect') ? { ...listing, token } : listing;
    return Response.json({ ...response, privateData: 'not visible' });
  });
  return { session, local, requests, fetch };
}

test('approval keeps only the installation identifier and reconnect preference in local storage', async t => {
  const { session, local, requests } = install(t);
  await assert.rejects(folders(), /连接/);
  assert.equal(requests.length, 0);
  assert.deepEqual(await connect(), listing);
  assert.deepEqual(session, { irisBridge: { port: 41583, token, libraryId } });
  assert.deepEqual(Object.keys(local).sort(), ['irisClient', 'irisResume']);
  assert.match(local.irisClient, /^[a-zA-Z0-9_-]{43}$/);
  assert.notEqual(local.irisClient, token);
  assert.deepEqual(await folders(), listing);
  assert.deepEqual(await createFolder(libraryId, root.id, ' 建筑 '), child);
  assert.deepEqual(await sendClip(libraryId, child.id, clip), { status: 'pending', message: '请在 Iris 确认。' });
  await sendClip(libraryId, null, clip);
  for (const req of requests) {
    assert.ok(req.url.startsWith('http://127.0.0.1:41583/v1/'));
    assert.equal(req.method, 'POST');
    assert.equal(req.credentials, 'omit');
    assert.equal(req.redirect, 'error');
    assert.equal(req.cache, 'no-store');
    assert.equal(req.referrerPolicy, 'no-referrer');
    assert.ok(req.signal instanceof AbortSignal);
    assert.equal(req.headers['Content-Type'], 'text/plain; charset=utf-8');
    assert.ok(!req.url.includes(token));
    if (req.url.endsWith('/connect')) {
      assert.equal(req.headers.Authorization, undefined);
      assert.equal(req.headers['X-Iris-Extension'], chrome.runtime.id);
      assert.equal(req.headers['X-Iris-Client'], local.irisClient);
      assert.equal(req.headers['X-Iris-Interactive'], '1');
    } else {
      assert.equal(req.headers.Authorization, 'Bearer ' + token);
      assert.equal(req.headers['X-Iris-Client'], undefined);
    }
  }
  assert.deepEqual(requests.map(r => r.url.split('/').at(-1)), ['connect', 'folders', 'create', 'import', 'import']);
  assert.deepEqual(requests.map(r => r.body), ['', '', '建筑', clip, clip]);
  assert.equal(requests[2].headers['X-Iris-Library'], libraryId);
  assert.equal(requests[2].headers['X-Iris-Folder'], root.id);
  assert.equal(requests[3].headers['X-Iris-Folder'], child.id);
  assert.equal(requests[4].headers['X-Iris-Folder'], undefined);
  delete session.irisBridge;
  await Promise.all([folders(), folders()]);
  assert.equal(requests.length, 6);
  assert.equal(requests.at(-1).headers['X-Iris-Interactive'], '0');
  assert.equal(requests.at(-1).headers['X-Iris-Client'], local.irisClient);
  await disconnect();
  assert.deepEqual(session, {});
  assert.equal(local.irisResume, false);
  await assert.rejects(folders(), /连接/);
  assert.equal(requests.length, 6);
});

test('invalid destinations cannot redirect or retarget requests', async t => {
  const { requests, session } = install(t);
  for (const bad of [80, 65536, '9999@evil.example', '9988']) await assert.rejects(connect(true, bad), /连接/);
  assert.equal(requests.length, 0);
  await connect();
  await assert.rejects(sendClip(undefined, null, clip), /素材库/);
  await assert.rejects(sendClip(child.id, null, clip), /素材库/);
  await assert.rejects(createFolder(root.id, child.id, '图集'), /素材库/);
  await assert.rejects(sendClip(libraryId, '../bad', clip), /文件夹/);
  await assert.rejects(createFolder(libraryId, null, ' '), /名称/);
  await assert.rejects(sendClip(libraryId, '', 'http://site.example'), /图片/);
  session.irisBridge.port = '88@site.example';
  await assert.rejects(folders(), /连接/);
  assert.equal(requests.length, 1);
});

test('reject incomplete approvals and never replay writes on session expiry, busy or timeout', async t => {
  const { session, fetch, local } = install(t);
  fetch.mock.mockImplementation(async () => Response.json({ error: 'denied' }, { status: 403 }));
  await assert.rejects(connect(), /允许连接/);
  assert.equal(local.irisResume, undefined);
  fetch.mock.mockImplementation(async () => Response.json({ ...listing, folders: [{}] }));
  await assert.rejects(connect(), /数据不完整/);
  fetch.mock.mockImplementation(async () => Response.json(listing));
  await assert.rejects(connect(), /数据不完整/);
  assert.deepEqual(session, {});
  session.irisBridge = { port: 41583, token, libraryId };
  local.irisResume = true;
  fetch.mock.mockImplementation(async () => Response.json({ ...listing, libraryId: root.id }));
  await assert.rejects(folders(), /素材库/);
  fetch.mock.mockImplementation(async () => Response.json({ error: 'expired' }, { status: 401 }));
  await assert.rejects(sendClip(libraryId, root.id, clip), /允许连接/);
  fetch.mock.mockImplementation(async () => Response.json({ error: '正在处理任务' }, { status: 409 }));
  await assert.rejects(sendClip(libraryId, root.id, clip), /正在处理任务/);
  fetch.mock.mockImplementation(async () => { throw new DOMException('Timed out', 'TimeoutError'); });
  await assert.rejects(sendClip(libraryId, null, clip), /超时/);
  fetch.mock.mockImplementation(async () => { throw new TypeError('offline'); });
  await assert.rejects(folders(), /无法连接/);
  assert.equal(fetch.mock.callCount(), 8);
});

test('a restarted Iris can renew a session with a silent read after explicit approval', async t => {
  const { fetch, session } = install(t);
  await connect();
  fetch.mock.mockImplementation(async (url, {headers}) => {
    if (url.endsWith('/folders')) return Response.json({}, {status:401});
    assert.ok(url.endsWith('/connect'));
    assert.equal(headers['X-Iris-Interactive'], '0');
    return Response.json({...listing, token: 'b'.repeat(43)});
  });
  assert.deepEqual(await folders(), listing);
  assert.equal(session.irisBridge.token, 'b'.repeat(43));
  assert.equal(fetch.mock.callCount(), 3);
});

test('another installation must be revoked in Iris and a denied request is never remembered', async t => {
  const { fetch, session, local } = install(t);
  for (const prefix of ['已连接其他扩展', '已授权其他扩展']) {
    fetch.mock.mockImplementation(async () => Response.json({error:prefix}, {status:403}));
    await assert.rejects(connect(), /撤销旧授权/);
  }
  fetch.mock.mockImplementation(async () => Response.json({error:'Iris 未允许此次连接。'}, {status:403}));
  await assert.rejects(connect(), /未允许此次连接/);
  assert.equal(local.irisResume, undefined);
  assert.deepEqual(session, {});
});

test('settings have a single connect action without site lists or code input', async t => {
  const { session, local, requests } = install(t);
  const tick = () => new Promise(resolve => setImmediate(resolve));
  class Element extends EventTarget {
    classList = {toggle() {}, remove() {}};
    click() { if (!this.disabled) this.dispatchEvent(new Event('click')); }
  }
  const html = readFileSync(new URL('../../extensions/iris-chrome/connect.html', import.meta.url), 'utf8');
  assert.doesNotMatch(html, /配对码|<input|添加网站/);
  assert.match(html, /<a href="review\.html" [^>]*>手动收藏<\/a>/);
  assert.match(html, /刷新/);
  const ids = new Map([...html.matchAll(/id="(\w+)"/g)].map(([,id]) => [id,new Element()]));
  const el = id => ids.get(id);
  globalThis.document = Object.assign(new EventTarget(), { getElementById: el, visibilityState: 'visible' });
  t.after(() => { delete globalThis.document; });
  await import('../../extensions/iris-chrome/connect.mjs?ui');
  await tick();
  assert.equal(requests.length, 0);
  assert.equal(el('version').textContent, 'v0.3.2');
  assert.equal(el('connect').textContent, '连接 Iris');
  assert.equal(el('library').hidden, true);
  el('connect').click();
  assert.equal(el('state').textContent, '等待允许');
  await tick();
  assert.equal(el('library').hidden, false);
  assert.equal(el('title').textContent, listing.libraryName);
  assert.equal(el('connect').hidden, true);
  assert.match(el('guidance').textContent, /拖动图片到右下角面板/);
  fetch.mock.mockImplementationOnce(async () => { throw new TypeError('offline'); });
  document.dispatchEvent(new Event('visibilitychange'));
  await tick();
  assert.equal(el('connect').hidden, false);
  assert.equal(el('connect').textContent, '重新连接 Iris');
  assert.equal(el('disconnect').hidden, false);
  el('connect').click();
  await tick();
  assert.equal(el('library').hidden, false);
  el('disconnect').click();
  await tick();
  assert.deepEqual(session, {});
  assert.equal(local.irisResume, false);
  assert.equal(el('connect').hidden, false);
  assert.equal(el('connect').textContent, '连接 Iris');
  assert.equal(el('disconnect').hidden, true);
});

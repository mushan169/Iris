import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { collectFields, dragPacket, imageBlob, LIMIT, MAX_DRAG, packet, readFile, readImage, remoteOrigin }
  from '../../extensions/iris-chrome/transfer.mjs';

const details = {
  sourceUrl: 'https://x.com/test/status/126?ref=abc',
  profileUrl: 'https://twitter.com/test/media',
  caption: '夜空 🌠\r\n画师主页  https://x.com/xx', imageUrl: 'https://art.example/image?sig=secret',
};

test('dragging and downloading use identical five-field packets, with no URI list', () => {
  const png = readFileSync(new URL('../../extensions/iris-chrome/iris48.png', import.meta.url)).toString('base64');
  const text = packet(details, png);
  const drag = {
    clearData() { this.cleared = true; },
    setData(type, content) { assert.ok(this.cleared); this.type = type; this.value = content; },
  };
  dragPacket(drag, text);
  assert.equal(drag.value, text);
  assert.equal(drag.type, 'text/plain');
  assert.equal(drag.effectAllowed, 'copy');
  assert.ok(text.startsWith('IRISCLIP/1\n'));
  assert.deepEqual(JSON.parse(text.split('\n')[1]), {
    sourceUrl: 'https://x.com/test/status/126', imageUrl: 'https://art.example/image',
    profileUrl: 'https://x.com/test', caption: '夜空 🌠 画师主页 https://x.com/xx', data: png,
  });
});

test('preview respects the image format and preserves file bytes', async () => {
  const png = readFileSync(new URL('../../extensions/iris-chrome/iris32.png', import.meta.url));
  const image = imageBlob(png.toString('base64'));
  assert.equal(image.type, 'image/png');
  assert.deepEqual(Buffer.from(await image.arrayBuffer()), png);
  assert.throws(() => imageBlob(btoa('<html>')), /JPG/);
  assert.throws(() => readFile({ size: LIMIT + 1 }), /32 MiB/);
  assert.equal(MAX_DRAG, 8 * 1024 * 1024);
  assert.equal(LIMIT, 32 * 1024 * 1024);
});

test('explicit author profile input excludes posts, work IDs and malformed schemes', () => {
  for (const profileUrl of ['https://x.com/testing/status/12', 'https://pixiv.net/artworks/1',
    'https://x.com.evil.example/hello', 'file:///x']) {
    assert.throws(() => collectFields({ ...details, profileUrl }), /画师主页/);
  }
  assert.equal(collectFields({ ...details, profileUrl: '' }).profileUrl, '');
  assert.throws(() => packet({ ...details, sourceUrl: 'javascript:void(0)' }, 'AAAA'), /来源/);
  assert.throws(() => packet({ ...details, caption: 'a'.repeat(501) }, 'AAAA'), /500/);
  assert.throws(() => packet(details, ''), /32 MiB/);
});

test('optional naming hints exclude paths, hidden controls, invalid lengths and unsupported authors', () => {
  const fields = { ...details, displayName: '作者', fileName: '海 01.png' };
  assert.equal(collectFields(fields).displayName, '作者');
  assert.equal(collectFields(fields).fileName, '海 01.png');
  assert.equal(collectFields({ ...fields, profileUrl: '' }).displayName, undefined);
  for (const displayName of ['\x00名', '人'.repeat(101), '', '  ', 42]) {
    assert.equal(collectFields({ ...fields, displayName }).displayName, undefined);
  }
  for (const fileName of ['../file', 'C:\\folder\\file.png', 'a\u202eb', 'a\u2028b', 'a'.repeat(256), '', true]) {
    assert.equal(collectFields({ ...fields, fileName }).fileName, undefined);
  }
});

test('HTTP and HTTPS public hosts are supported without private network privileges', () => {
  assert.equal(remoteOrigin('https://pbs.twimg.com/media/123?a=bc'), 'https://pbs.twimg.com/*');
  assert.equal(remoteOrigin('http://site.example/image.jpg'), 'http://site.example/*');
  for (const address of ['file:///x', 'http://localhost/', 'https://user:p@x.com/',
    'https://localhost/', 'https://[::1]/', 'https://127.0.0.1/', 'https://0x7f000001/',
    'https://site.example:8888', 'https://server.lan/', 'https://secret.internal/']) {
    assert.equal(remoteOrigin(address), '');
  }
});

test('streaming reader bounds compressed and decoded lengths, omits credentials and redirects', async t => {
  const mock = t.mock.method(globalThis, 'fetch', async (src, options) => {
    assert.equal(options.credentials, 'omit');
    assert.equal(options.redirect, 'error');
    assert.equal(options.referrerPolicy, 'no-referrer');
    return new Response(new Uint8Array(24));
  });
  assert.deepEqual(await readImage('https://cdn.example/file', 8), { error: 'large' });
  mock.mock.mockImplementation(async () => new Response('a', { headers: { 'Content-Length': '256' } }));
  assert.deepEqual(await readImage('https://cdn.example/file', 16), { error: 'large' });
  mock.mock.mockImplementation(async () => new Response('not authorized', { status: 403 }));
  assert.deepEqual(await readImage('https://cdn.example/file', LIMIT), { error: 'blocked' });
  mock.mock.mockImplementation(async () => { throw new TypeError('network error'); });
  assert.deepEqual(await readImage('https://cdn.example/file', LIMIT), { error: 'blocked' });
});

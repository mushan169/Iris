import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';

const png = readFileSync(new URL('../../extensions/iris-chrome/iris32.png', import.meta.url));
const key = 'draft-12345678-1234-4000-8888-123456789012';
const raw = 'https://cdn.example/image.png?token=test';
const selector = id => document.getElementById(id);
const tick = () => new Promise(resolve => setImmediate(resolve));

class Control extends EventTarget {
  dataset = {};
  value = '';
  files = [];
  querySelector() { return this.label ||= {}; }
  setAttribute(name, value) { this[name] = value; }
  removeAttribute(name) { delete this[name]; }
  fire(type, fields = {}) {
    const event = Object.assign(new Event(type, { cancelable: true }), fields);
    this.dispatchEvent(event);
    return event;
  }
}

async function render(t, name, imageResult, metadata = {}) {
  const nodes = new Map();
  const html = readFileSync(new URL('../../extensions/iris-chrome/review.html', import.meta.url), 'utf8');
  for (const [, id] of html.matchAll(/id="(\w+)"/g)) nodes.set(id, new Control());
  const draft = {
    metadata: { sourceUrl: 'https://pixiv.net/artworks/7', profileUrl: '', imageUrl: 'https://cdn.example/image.png',
      caption: '风景', ...metadata },
    target: { tabId: 3, documentIds: ['doc'] }, raw, created: Date.now(),
  };
  const access = [], removed = [];
  globalThis.location = { hash: '#' + key };
  globalThis.document = Object.assign(new Control(), { getElementById: id => nodes.get(id) });
  globalThis.chrome = {
    storage: { session: { get: async () => ({ [key]: draft }), remove: async k => removed.push(k) } },
    permissions: {
      contains: async () => false,
      request: async input => { access.push(input); return false; },
    },
    scripting: { executeScript: async ({ target, args }) => {
      assert.deepEqual(target, draft.target);
      assert.equal(args[0], raw);
      return [{ result: imageResult }];
    } },
  };
  globalThis.Image = class {
    naturalHeight = 32;
    naturalWidth = 32;
    async decode() {}
  };
  t.after(() => {
    if (selector('preview').src) URL.revokeObjectURL(selector('preview').src);
    for (const name of ['document', 'location', 'chrome', 'Image']) delete globalThis[name];
  });
  await import('../../extensions/iris-chrome/review.mjs?' + name);
  await tick();
  assert.deepEqual(removed, [key]);
  assert.equal(access.length, 0);
  return access;
}

test('host access requires clicking the grant button, denial leaves manual input available', async t => {
  const access = await render(t, 'blocked', { error: 'blocked' });
  assert.equal(selector('grant').hidden, false);
  assert.equal(selector('save').disabled, true);
  selector('grant').fire('click');
  await tick();
  assert.deepEqual(access, [{ origins: ['https://cdn.example/*'] }]);
  assert.match(selector('status').textContent, /Ctrl\+V/);
  assert.equal(selector('source').value, 'https://pixiv.net/artworks/7');
});

test('review drops stale nicknames after editing attribution and keeps the latest local file name', async t => {
  await render(t, 'naming', { data: png.toString('base64') }, {
    sourceUrl: 'https://x.com/sspqdn/status/87', profileUrl: 'https://x.com/sspqdn', displayName: 'ててて',
  });
  const send = () => {
    const dataTransfer = { clearData() {}, setDragImage() {}, setData(type, data) { this.text = data; } };
    selector('handle').fire('dragstart', { dataTransfer });
    return JSON.parse(dataTransfer.text.split('\n')[1]);
  };
  assert.equal(send().displayName, 'ててて');
  selector('profile').value = 'https://x.com/another';
  selector('profile').fire('input');
  assert.equal(send().displayName, undefined);
  selector('profile').value = 'https://x.com/sspqdn';
  selector('source').value = 'https://example.org/gallery';
  selector('source').fire('input');
  assert.equal(send().profileUrl, '');
  assert.equal(send().displayName, undefined);
  globalThis.FileReader = class {
    readAsDataURL() {
      this.result = 'data:image/png;base64,' + png.toString('base64');
      this.onload();
    }
  };
  t.after(() => { delete globalThis.FileReader; });
  for (const name of ['风景.png', '湖 夜.png']) {
    selector('file').files = [{ name, size: png.length }];
    selector('file').fire('change');
    await tick();
    assert.equal(send().fileName, name);
    assert.equal(send().imageUrl, '');
    assert.equal(send().displayName, undefined);
  }
});

test('drag uses the edited profile and a failed replacement cannot send the old image', async t => {
  await render(t, 'ok', { data: png.toString('base64') });
  assert.equal(selector('handle').draggable, true);
  selector('profile').value = 'https://www.pixiv.net/artworks/18';
  selector('profile').fire('input');
  assert.equal(selector('save').disabled, true);
  assert.equal(selector('stage').draggable, false);
  selector('profile').value = 'https://www.pixiv.net/users/28';
  selector('profile').fire('input');
  const dataTransfer = {
    clearData() {}, setDragImage() {},
    setData(type, data) { this.text = data; },
  };
  selector('stage').fire('dragstart', { dataTransfer });
  assert.equal(JSON.parse(dataTransfer.text.split('\n')[1]).profileUrl, selector('profile').value);
  const event = document.fire('paste', { clipboardData: { files: [{ size: 0, type: 'image/png' }] } });
  await tick();
  assert.ok(event.defaultPrevented);
  assert.equal(selector('save').disabled, true);
  assert.equal(selector('preview').hidden, true);
  assert.equal(selector('handle').fire('dragstart', { dataTransfer }).defaultPrevented, true);
});

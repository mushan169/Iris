import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync, existsSync } from 'node:fs';
import { contextForImage } from '../../extensions/iris-chrome/context.mjs';
import { inferOrigin } from '../../extensions/iris-chrome/origin.mjs';

test('manifest contains only HTTP(S) web pages, top-level isolated content script and local assets', () => {
  const dir = new URL('../../extensions/iris-chrome/', import.meta.url);
  const manifest = JSON.parse(readFileSync(new URL('manifest.json', dir)));
  assert.equal(manifest.manifest_version, 3);
  assert.equal(manifest.version, '0.3.2');
  assert.match(manifest.action.default_title, /连接/);
  assert.equal(manifest.action.default_popup, undefined);
  assert.equal(manifest.options_ui.open_in_tab, true);
  assert.deepEqual(manifest.permissions.sort(), ['activeTab', 'contextMenus', 'scripting', 'storage']);
  assert.deepEqual(manifest.host_permissions, ['http://*/*', 'https://*/*']);
  assert.equal(manifest.options_ui.page, 'connect.html');
  assert.deepEqual(manifest.content_scripts, [{
    matches: manifest.host_permissions, run_at: 'document_start', js: ['overlay.js'], all_frames: false,
  }]);
  assert.equal(manifest.optional_host_permissions, undefined);
  for (const path of [...Object.values(manifest.icons), manifest.background.service_worker, 'review.html']) {
    assert.ok(existsSync(new URL(path, dir)), path);
  }
  for (const [, url] of readFileSync(new URL('review.html', dir), 'utf8').matchAll(/(?:src|href)="([^"]+)"/g)) {
    assert.ok(!url.includes(':') && existsSync(new URL(url, dir)), url);
  }
});

test('toolbar restores just the active page and opens settings without creating a review draft', async () => {
  const events = {}, opened = [], session = {}, scripts = [];
  let settings = 0;
  const on = event => ({ addListener(listener) { events[event] = listener; } });
  globalThis.chrome = {
    runtime: { onInstalled: on('install'), onStartup: on('startup'), onMessage: on('message'),
      openOptionsPage: async () => { settings++; },
      getURL: path => 'chrome-extension://example/' + path },
    permissions: { onAdded: on('added'), onRemoved: on('removed') },
    tabs: { onRemoved: on('closed') },
    contextMenus: { onClicked: on('menu'), create: spec => { events.spec = spec; } },
    action: { onClicked: on('action') },
    windows: { create: async spec => { opened.push(spec); } },
    scripting: { getRegisteredContentScripts: async () => [], executeScript: async spec => {
      scripts.push(spec);
      return [{ documentId: 'doc', result: { alt: '星空', profileUrl: 'https://pixiv.net/users/48',
        authorLinks: [{ url: 'https://pixiv.net/users/48', text: '空谷' }] } }];
    } },
    storage: { onChanged: on('change'), local: { get: async () => ({}), remove: async key => assert.equal(key, "irisDragSites") }, session: {
      get: async () => ({ ...session }),
      set: async entries => Object.assign(session, entries),
      remove: async keys => { for (const key of [keys].flat()) delete session[key]; },
    } },
  };
  try {
    await import('../../extensions/iris-chrome/worker.mjs');
    await events.install();
    assert.deepEqual(events.spec.contexts, ['image']);
    await events.action({ id: 23, url: 'https://x.com/iris/status/35' });
    assert.equal(settings, 1);
    assert.deepEqual(scripts.pop(), { target: {tabId: 23}, files: ['overlay.js'] });
    await events.action({ id: 24, url: 'chrome://settings' });
    assert.equal(settings, 2);
    assert.equal(scripts.length, 0);
    assert.equal(opened.length, 0);
    assert.deepEqual(session, {});
    const info = {
      menuItemId: events.spec.id, srcUrl: 'https://i.pximg.net/file.png?token=abc', frameId: 5,
      pageUrl: 'https://pixiv.net/artworks/721',
    };
    await events.menu(info, { id: 12 });
    assert.equal(opened.length, 1);
    assert.equal(scripts.length, 1);
    assert.deepEqual(scripts[0].target, { tabId: 12, frameIds: [5] });
    const draft = session[opened[0].url.split('#')[1]];
    assert.deepEqual(draft.target, { tabId: 12, documentIds: ['doc'] });
    assert.equal(draft.metadata.profileUrl, 'https://www.pixiv.net/users/48');
    assert.equal(draft.metadata.displayName, '空谷');
    assert.equal(draft.metadata.caption, '星空');
    assert.equal(draft.metadata.imageUrl, 'https://i.pximg.net/file.png');
    assert.ok(!opened[0].url.includes('token'));
    chrome.scripting.executeScript = async () => { throw new Error('no access'); };
    await events.action({ id: 15, url: 'https://gallery.example.org/' });
    assert.equal(settings, 3);
    assert.equal(opened.length, 1);
    assert.equal(Object.keys(session).length, 1);
    await events.menu(info, { id: 15 });
    assert.equal(session[opened[1].url.split('#')[1]].metadata.profileUrl, '');
    assert.equal(session[opened[1].url.split('#')[1]].target, undefined);
    assert.notEqual(opened[0].url, opened[1].url);
  } finally {
    delete globalThis.chrome;
  }
});

test('duplicate on-page images and ambiguous profile links make no guess', () => {
  const links = [];
  const root = { querySelectorAll: () => links };
  const src = 'https://i.pximg.net/1.jpg';
  const image = { src, closest: selector => selector.startsWith('main') ? root : null };
  globalThis.location = new URL('https://www.pixiv.net/artworks/1');
  globalThis.document = { images: [image, image] };
  try {
    assert.deepEqual(contextForImage(src), {});
    assert.equal(contextForImage(src, 1).alt, '');
    assert.deepEqual(contextForImage(src, 2), {});
    document.images.pop();
    links.push(new URL('https://www.pixiv.net/users/123'));
    assert.equal(contextForImage(src).profileUrl, 'https://www.pixiv.net/users/123');
    const selected = () => inferOrigin({ pageUrl: location.href, srcUrl: src }, contextForImage(src));
    assert.equal(selected().displayName, undefined);
    links[0].innerText = '一葉';
    assert.equal(selected().displayName, '一葉');
    const closest = image.closest;
    image.closest = s => s === 'a[href]' ? { href: 'https://www.pixiv.net/artworks/2' } : closest(s);
    assert.equal(contextForImage(src).profileUrl, undefined);
    image.closest = closest;
    links.push(new URL('https://www.pixiv.net/users/124'));
    assert.equal(contextForImage(src).profileUrl, undefined);
    assert.equal(selected().displayName, undefined);
  } finally {
    delete globalThis.document;
    delete globalThis.location;
  }
});

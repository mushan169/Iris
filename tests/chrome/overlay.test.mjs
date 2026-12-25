import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { setImmediate as settle } from 'node:timers/promises';
import { runInNewContext } from 'node:vm';

const source = readFileSync(new URL('../../extensions/iris-chrome/overlay.js', import.meta.url), 'utf8');
const catalog = { nonce:'gesture', libraryName:'示例', folders:[{ id:'sea', name:'海岸', parentId:null }] };

// Only the parts of a post, a closed shadow root and browser events touched by the content script.
class Element {
  children = [];
  style = {};
  isConnected = true;
  events = {};
  classList = { add: name => this.hot = name, remove: () => this.hot = '' };
  constructor(tag = 'div') { this.tagName = tag.toUpperCase(); }
  append(...nodes) {
    for (const node of nodes) {
      node.parentElement = this;
      this.children.push(node);
    }
  }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  remove() { this.isConnected = false; this.parentElement.children = this.parentElement.children.filter(n => n !== this); }
  setAttribute(name, value) { this[name] = value; }
  flat() { return [this, ...this.children.flatMap(n => n.flat())]; }
  contains(node) { return this.flat().includes(node); }
  getBoundingClientRect() { return { top:20, bottom:220, left:20, right:320, width:300, height:200 }; }
  closest(selector) {
    if ((this.href && selector.includes('a[')) || (this.photo && selector.includes('tweetPhoto'))) return this;
    if (this.className && selector.split(/,\s*/).includes('.' + this.className)) return this;
    return this.parentElement?.closest(selector) || null;
  }
  querySelectorAll(selector) { return selector.includes('img') ? this.flat().filter(n => n instanceof Image) : []; }
  addEventListener(type, handler) { (this.events[type] ??= []).push(handler); }
  attachShadow({mode}) {
    assert.equal(mode, 'closed');
    this.root = new Element();
    this.root.host = this;
    this.root.elementFromPoint = (x, y) => x === 620 && y === 115 ? this.root.flat().find(n => n.className === 'label') : null;
    return this.root;
  }
}

class Image extends Element {
  src = 'https://pbs.twimg.com/media/fixture.jpg?format=jpg&name=large';
  draggable = false;
  naturalWidth = 300;
  naturalHeight = 200;
  constructor() { super('img'); }
}

function page(begin = () => catalog) {
  const window = new Element(), html = new Element(), img = new Image(), cover = new Element();
  const link = new Element('a'), photo = new Element(), location = new URL('https://x.com/art/status/123');
  link.href = location.href + '/photo/1';
  link.append(photo);
  photo.photo = true;
  photo.append(img, cover);
  const document = {
    images:[img], documentElement:html, createElement:tag => new Element(tag),
    createElementNS:(ns,tag) => new Element(tag), elementsFromPoint:() => [cover, photo, link],
  };
  const sent = [];
  const runtime = {
    id:'iris',
    async sendMessage(message) {
      sent.push(message);
      if (message.type === 'iris.begin') return {value:await begin()};
      return {value:{status:'imported',message:'OK'}};
    },
  };
  runInNewContext(source, {
    window, document, location, URL, Element, HTMLImageElement:Image, chrome:{runtime},
    getComputedStyle:node => ({ visibility:'visible', display:'block', ...node.style }),
    CSSStyleSheet:class {replaceSync() {}}, clearTimeout, setTimeout:(fn,ms) => setTimeout(fn,ms).unref(),
  });
  function fire(type, props = {}, receiver = window) {
    const event = {
      isTrusted:true, target:img, pointerId:1, isPrimary:true, pointerType:'mouse', button:0,
      buttons:type === 'pointerup' ? 0 : 1, clientX:80, clientY:100,
      dataTransfer:type.startsWith('drag') || type === 'drop' ? {} : undefined,
      preventDefault(){ this.defaultPrevented = true; }, stopPropagation(){}, stopImmediatePropagation(){},
      composedPath() {
        const path = [];
        for (let n = this.target; n; n = n.parentElement) path.push(n);
        return [...path, document, window];
      },
      ...props,
    };
    for (const listener of receiver.events[type] || []) listener(event);
    return event;
  }
  const nodes = () => html.children.flatMap(host => host.root.flat());
  const find = name => nodes().find(n => n.className?.split(' ').includes(name));
  const types = () => sent.map(r => r.type);
  return { img, photo, cover, fire, nodes, find, types, sent };
}

const overFolder = {clientX:620, clientY:115};

test('X photo cover and suppressed native drag still reach the exact folder on mouse release', async () => {
  const p = page();
  p.fire('pointerdown', { target:p.cover });
  p.fire('pointermove', { target:p.cover, clientX:98 });
  await settle();
  assert.ok(p.find('row'));
  assert.equal(p.sent[0].src, p.img.src);
  assert.equal(p.sent[0].anchor, 'https://x.com/art/status/123/photo/1');
  p.fire('pointermove', overFolder);
  p.fire('pointerup', overFolder);
  p.fire('dragend');
  await settle();
  assert.deepEqual(p.types(), ['iris.begin', 'iris.drop']);
  assert.equal(p.sent[1].folderId, 'sea');
  assert.equal(p.sent[1].nonce, catalog.nonce);
  assert.equal(p.find('panel'), undefined);
});

test('a site-cancelled dragstart can continue as a pointer drag', async () => {
  const p = page();
  p.fire('pointerdown');
  p.fire('dragstart', { defaultPrevented:true });
  p.fire('pointermove', { clientX:100 });
  await settle();
  assert.ok(p.find('row'));
  p.fire('pointerup', overFolder);
  await settle();
  assert.deepEqual(p.types(), ['iris.begin','iris.drop']);
});

test('a later site listener cancelling dragstart reuses the live gesture without a second submission', async () => {
  const p = page();
  p.fire('pointerdown');
  p.fire('pointermove', { clientX:95 });
  p.fire('dragstart').preventDefault();
  await settle();
  p.fire('pointerup', { ...overFolder, isTrusted:false });
  assert.deepEqual(p.types(), ['iris.begin']);
  p.fire('pointerup', overFolder);
  p.fire('dragend');
  await settle();
  assert.deepEqual(p.types(), ['iris.begin','iris.drop']);
});

test('the native drag shows immediate feedback while waiting for folders and survives pointercancel', async () => {
  let release;
  const p = page(() => new Promise(resolve => { release = resolve; }));
  p.img.draggable = true;
  p.fire('pointerdown');
  p.fire('dragstart');
  assert.ok(p.find('panel'));
  p.fire('pointercancel');
  release(catalog);
  await settle();
  const row = p.find('row');
  assert.ok(row);
  p.fire('drop', {target:row}, row);
  p.fire('dragend');
  await settle();
  assert.deepEqual(p.types(), ['iris.begin', 'iris.drop']);
});

test('a click, tiny movement, simulated gesture or ambiguous cover cannot start a drag', async () => {
  const p = page();
  p.fire('pointerdown');
  p.fire('pointermove', { clientX:83 });
  p.fire('pointerup');
  p.fire('pointerdown', { isTrusted:false });
  p.fire('pointermove', { isTrusted:false, clientX:130 });
  p.fire('pointerup');
  p.fire('pointerdown');
  p.fire('pointermove', { isTrusted:false, clientX:130 });
  p.fire('pointerup');
  p.photo.append(new Image());
  p.fire('pointerdown', { target:p.cover });
  p.fire('pointermove', { target:p.cover, clientX:130 });
  await settle();
  assert.deepEqual(p.types(), []);
});

test('a late folder reply cannot resurrect a dismissed drag', async () => {
  let release;
  const p = page(() => new Promise(resolve => { release = resolve; }));
  p.fire('dragstart');
  p.fire('dragend');
  release(catalog);
  await settle();
  assert.deepEqual(p.types(), ['iris.begin', 'iris.cancel']);
  assert.equal(p.find('panel'), undefined);
});

test('Escape, cancellation or a release outside the panel can never submit', async () => {
  for (const end of ['keydown','pointercancel','pointerup']) {
    const p = page();
    p.fire('pointerdown');
    p.fire('pointermove', { clientX:100 });
    await settle();
    assert.ok(p.find('row'));
    p.fire(end, { key:'Escape' });
    p.fire('pointerup', overFolder);
    await settle();
    assert.deepEqual(p.types(), ['iris.begin', 'iris.cancel'], end);
    assert.equal(p.find('panel'), undefined);
  }
});

test('an unconnected extension explains how to connect on the page', async () => {
  const p = page(() => ({ disabled:true }));
  p.fire('dragstart');
  await settle();
  assert.match(p.nodes().map(n => n.textContent).join(' '), /连接/);
  assert.deepEqual(p.types(), ['iris.begin']);
});

test('native drag takes over a moving pointer without duplicating the request', async () => {
  const p = page();
  p.fire('pointerdown');
  p.fire('pointermove', { clientX:100 });
  p.fire('dragstart');
  p.fire('pointercancel');
  await settle();
  const row = p.find('row');
  p.fire('drop', {target:row}, row);
  p.fire('pointerup', overFolder);
  p.fire('dragend');
  await settle();
  assert.deepEqual(p.types(), ['iris.begin', 'iris.drop']);
});

test('losing focus after the site cancels a native drag clears the pointer fallback', async () => {
  const p = page();
  p.fire('pointerdown');
  p.fire('dragstart', {defaultPrevented:true});
  p.fire('pointermove', {clientX:110});
  await settle();
  p.fire('blur');
  p.fire('pointerup', overFolder);
  await settle();
  assert.equal(p.find('panel'), undefined);
  assert.deepEqual(p.types(), ['iris.begin','iris.cancel']);
});

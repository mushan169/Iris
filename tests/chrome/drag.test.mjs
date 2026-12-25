import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';

import { knownArtwork, routeDrag } from '../../extensions/iris-chrome/drag.mjs';

const sample = JSON.parse(readFileSync(new URL('../../docs/benchmarks/iris-demo.irisclip', import.meta.url), 'utf8').split('\n')[1]);
const libraryId = '00000000-0000-4000-8000-000000000001';
const folderId = '00000000-0000-4000-8000-000000000002';
const sender = { id: 'iris', tab: {id: 22}, documentId: 'doc', frameId: 0, url: 'https://www.pixiv.net/users/305' };
const begin = { type: 'iris.begin', src: 'https://i.pximg.net/img-master/test.png?token=abc',
  anchor: 'https://www.pixiv.net/artworks/608' };

function setup(t) {
  const state = { irisBridge: { port: 20000, token: 'a'.repeat(43), libraryId } };
  const catalog = { libraryId, libraryName: '绘画', folders: [{id:folderId, name:'风景', parentId:null}], busy:false };
  const api = { state, catalog, calls: [], enabled: true, grants: [], frames: [], review: null };
  globalThis.chrome = {
    runtime: { id: 'iris' },
    storage: {
      local: { get: async () => ({ irisResume: api.enabled }) },
      session: {
        get: async () => ({ ...state }),
        set: async data => Object.assign(state, data),
        remove: async key => { delete state[key]; },
      },
    },
    permissions: { contains: async ({origins}) => api.grants.includes(origins[0]) },
    scripting: {
      executeScript: async ({func, target}) => {
        if (!func) return [{ documentId: 'doc' }];
        api.frames.push(target);
        if (func.name === 'contextForImage') return [{result: api.context ?? {alt:'原图', anchor:begin.anchor,
          profileUrl:'https://www.pixiv.net/users/917'}}];
        return [{result:api.image || {data:sample.data}}];
      },
    },
  };
  t.after(() => { delete globalThis.chrome; });
  t.mock.method(globalThis, 'fetch', async (url, opts) => {
    if (api.cdn && url === api.cdn) {
      api.reads.push({url, ...opts});
      return new Response(Buffer.from(sample.data, 'base64'));
    }
    assert.equal(new URL(url).origin, 'http://127.0.0.1:20000');
    const path = new URL(url).pathname;
    const value = path === '/v1/folders' ? catalog :
      path === '/v1/create' ? {id:folderId, parentId:null, name:opts.body} : {status:'imported',message:'导入成功'};
    api.calls.push({path, ...opts});
    return Response.json(value);
  });
  api.route = (request, origin = sender) => routeDrag(request, origin, draft => { api.review = draft; });
  return api;
}

test('ordinary HTTP and HTTPS pages work without a configured site, never on internal pages', async t => {
  const api = setup(t);
  for (const url of ['http://gallery.example/', 'https://blog.example/path', 'https://x.com/home']) {
    const {nonce} = await api.route(begin, {...sender, url});
    assert.ok(nonce);
  }
  for (const url of ['chrome://settings/', 'file:///local.html', 'data:text/html,x']) {
    await assert.rejects(api.route(begin, {...sender, url}), /普通网页/);
  }
  await assert.rejects(api.route(begin, {...sender,frameId:2}), /普通网页/);
  await assert.rejects(api.route(begin, {...sender,id:'unknown'}), /普通网页/);
  api.enabled = false;
  assert.deepEqual(await api.route(begin), {disabled:true});
  assert.equal(api.calls.length, 3);
});

test('only matching illustration platforms receive the artwork referrer policy', () => {
  assert.equal(knownArtwork(sender.url, begin.src), true);
  assert.equal(knownArtwork(sender.url, 'https://i.pximg.net/c/540x540_70/img-master/a.jpg'), true);
  assert.equal(knownArtwork('https://x.com/home','https://pbs.twimg.com/media/a'), true);
  for (const url of ['https://i.pximg.net.not.test/img-master/x','https://pbs.twimg.com/media/a',
    'https://i.pximg.net/other','http://i.pximg.net/img-master/x','https://localhost/']) {
    assert.equal(knownArtwork(sender.url,url), false);
  }
});

test('ordinary site retries only the selected public CDN image and imports a cleaned address', async t => {
  const api = setup(t);
  api.cdn = 'https://img.example.org/art.png?image_id=99&sig=private';
  api.grants = ['https://img.example.org/*'];
  api.image = {error:'blocked'};
  api.reads = [];
  api.context = {alt:'落日', anchor:'https://ad.example.org/'};
  globalThis.FileReader = class {
    async readAsDataURL(blob) {
      this.result = 'data:image/png;base64,' + Buffer.from(await blob.arrayBuffer()).toString('base64');
      this.onload();
    }
  };
  t.after(() => { delete globalThis.FileReader; });
  const tab = {...sender, url:'https://gallery.example.org/show?id=7&token=sensitive'};
  const {nonce} = await api.route({...begin, src:api.cdn}, tab);
  assert.equal(api.reads.length, 0);
  await api.route({type:'iris.drop', nonce, folderId}, tab);
  assert.equal(api.reads.length, 1);
  assert.equal(api.reads[0].credentials, 'omit');
  assert.equal(api.reads[0].redirect, 'error');
  const saved = JSON.parse(api.calls.at(-1).body.split('\n')[1]);
  assert.deepEqual(saved, {sourceUrl:'https://gallery.example.org/show?id=7',
    imageUrl:'https://img.example.org/art.png?image_id=99',profileUrl:'',caption:'落日',data:sample.data});
  api.context = {};
  const missing = await api.route({...begin,src:api.cdn}, tab);
  assert.equal((await api.route({type:'iris.drop',nonce:missing.nonce,folderId}, tab)).status,'pending');
  assert.equal(api.reads.length, 1);
});

test('no image read or import until the drop, cancellation and stale folder are safe', async t => {
  const api = setup(t);
  const data = await api.route(begin);
  assert.deepEqual(api.calls.map(c => c.path), ['/v1/folders']);
  assert.equal(api.frames.length,0);
  assert.ok(!JSON.stringify(data).includes(api.state.irisBridge.token));
  await api.route({type:'iris.cancel', nonce:data.nonce});
  await assert.rejects(api.route({type:'iris.drop', nonce:data.nonce, folderId}),/过期/);
  const {nonce} = await api.route(begin);
  api.catalog.folders = [];
  await assert.rejects(api.route({type:'iris.drop', nonce, folderId}),/文件夹已变更/);
  assert.ok(api.calls.every(c => c.path === '/v1/folders'));
});

test('only the chosen folder and original work are sent, and the gesture is single-use', async t => {
  const api = setup(t);
  const {nonce} = await api.route(begin);
  const drop = {type:'iris.drop', nonce, folderId};
  assert.equal((await api.route(drop)).status,'imported');
  await assert.rejects(api.route(drop), /过期/);
  const record = api.calls.at(-1);
  assert.equal(record.headers['X-Iris-Folder'],folderId);
  const packet = JSON.parse(record.body.split('\n')[1]);
  assert.equal(packet.sourceUrl,'https://www.pixiv.net/artworks/608');
  assert.equal(packet.profileUrl,'https://www.pixiv.net/users/917');
  assert.equal(packet.data,sample.data);
  assert.equal(packet.imageUrl,'https://i.pximg.net/img-master/test.png');
  assert.deepEqual(api.frames[1], {tabId:22, documentIds:['doc']});
});

test('X drag sends the matched nickname alongside the exact source without enclosing author links', async t => {
  const api = setup(t);
  const tab = {...sender, url:'https://x.com/home'};
  const anchor = 'https://x.com/sspqdn/status/87/photo/1';
  api.context = {alt:'作品图注', anchor, authorLinks:[
    {url:'https://x.com/other', text:'外层作者'}, {url:'https://x.com/sspqdn', text:'ててて'},
  ]};
  const {nonce} = await api.route({...begin, src:'https://pbs.twimg.com/media/id?format=png', anchor}, tab);
  await api.route({type:'iris.drop', nonce, folderId}, tab);
  const record = JSON.parse(api.calls.at(-1).body.split('\n')[1]);
  assert.deepEqual(record, {sourceUrl:'https://x.com/sspqdn/status/87', profileUrl:'https://x.com/sspqdn',
    imageUrl:'https://pbs.twimg.com/media/id?format=png', caption:'作品图注', displayName:'ててて', data:sample.data});
});

test('blocked images stay on the page until an explicit one-time manual recovery', async t => {
  const api = setup(t);
  const {nonce} = await api.route(begin);
  api.image = {error:'blocked'};
  const result = await api.route({type:'iris.drop', nonce, folderId});
  assert.equal(result.status, 'pending');
  assert.ok(result.reviewNonce);
  assert.equal(api.review, null);
  const manual = {type:'iris.review', nonce:result.reviewNonce};
  await assert.rejects(api.route(manual, {...sender,documentId:'elsewhere'}), /过期/);
  await assert.rejects(api.route({...manual,type:'iris.drop',folderId:null}), /过期/);
  await api.route(manual);
  await assert.rejects(api.route(manual), /过期/);
  assert.deepEqual(api.review.destination,{libraryId,folderId,name:'风景'});
  assert.equal(api.review.raw,'');
  assert.ok(!api.calls.some(c => c.path === '/v1/import'));
});

test('new folder gesture and whole-library gesture preserve their distinct destinations', async t => {
  const api = setup(t);
  const {nonce} = await api.route(begin);
  await api.route({type:'iris.drop', nonce, folderId:null, createName:'新图集'});
  assert.equal(api.calls.at(-2).path,'/v1/create');
  assert.equal(api.calls.at(-2).body,'新图集');
  assert.equal(api.calls.at(-1).headers['X-Iris-Folder'],folderId);
  await api.route({type:'iris.drop', nonce:(await api.route(begin)).nonce, folderId:null});
  assert.equal(api.calls.at(-1).headers['X-Iris-Folder'],undefined);
});

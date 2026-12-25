// Local DOM fixture for the Python/Node round trip. No external web page is opened.
import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import {connect} from '../../extensions/iris-chrome/bridge.mjs';
import {routeDrag} from '../../extensions/iris-chrome/drag.mjs';

const args = JSON.parse(readFileSync(0, 'utf8'));
const bytes = JSON.parse(readFileSync('docs/benchmarks/iris-demo.irisclip','utf8').split('\n')[1]).data;
const local = {}, state = {}, sent = [], jobs = [];
const sender = {id:'a'.repeat(32), tab:{id:1}, frameId:0, documentId:'here', url:'https://x.com/home'};
const realFetch = globalThis.fetch;
globalThis.fetch = async (url, opts) => {
  assert.equal(new URL(url).hostname, '127.0.0.1');
  opts.headers.Origin = 'chrome-extension://' + 'a'.repeat(32);
  return realFetch(url,opts);
};
globalThis.chrome = {
  runtime:{
    id:sender.id, onMessage:{addListener(){}},
    sendMessage(request) {
      sent.push(request.type);
      const job = routeDrag(request,sender,()=>assert.fail('unexpected fallback'));
      jobs.push(job);
      return job.then(value=>({value}));
    },
  },
  permissions:{contains:async()=>true},
  storage:{
    local:{get:async()=>({...local}),set:async data=>Object.assign(local,data),setAccessLevel:async()=>{}},
    session:{get:async()=>({...state}), set:async data=>Object.assign(state,data), remove:async key=>delete state[key]},
  },
  scripting:{executeScript:async({func})=>[{result:func.name==='contextForImage'
    ? {alt:'涟漪',anchor:'https://x.com/example_art/status/87/photo/1',
        authorLinks:[{url:'https://x.com/example_art',text:'涟漪画师'}]} : {data:bytes}}]},
};

class Element {
  children = []; events = {}; style = {}; isConnected = true;
  classList = {add: c=>this.highlight=c,remove: ()=>this.highlight=''};
  attachShadow({mode}) {
    assert.equal(mode,'closed');
    this.root = new Element(); this.root.host = this; return this.root;
  }
  append(node) {this.children.push(node);}
  remove() {this.isConnected=false;}
  setAttribute() {}
  replaceChildren(){this.children=[];}
  closest(){return null;}
  addEventListener(type, fn){this.events[type]=fn;}
  getBoundingClientRect(){return {top:20,bottom:220};}
  flat(){return [this,...this.children.flatMap(c=>c.flat())];}
}
globalThis.window = new Element();
globalThis.document = {
  documentElement:new Element(),createElement:()=>new Element(),createElementNS:()=>new Element(),
};
globalThis.CSSStyleSheet = class {replaceSync(){}};
globalThis.HTMLImageElement = class extends Element {src='https://pbs.twimg.com/media/fixture.png';};
await connect(true, args.port);
await import('../../extensions/iris-chrome/overlay.js');
const image = new HTMLImageElement();
document.images = [image];
const event = {isTrusted:true,target:image,composedPath:()=>[image],dataTransfer:{},
  clientX:30,clientY:130,pointerId:1,button:0,buttons:1,preventDefault(){},stopPropagation(){}};
await window.events.dragstart({...event,isTrusted:false});
assert.equal(sent.length,0);
await window.events.dragstart(event);
const cancelled = document.documentElement.children.at(-1);
window.events.dragend(event);
await Promise.all(jobs);
assert.equal(cancelled.isConnected,false);
assert.deepEqual(sent,['iris.begin','iris.cancel']);
if (args.gesture === 'pointer') {
  image.draggable = false;
  window.events.pointerdown(event);
  await window.events.pointermove({...event,clientX:48});
} else {
  await window.events.dragstart(event);
}
const host = document.documentElement.children.at(-1);
const rows = host.root.flat().filter(n=>n.className==='row');
assert.equal(rows.length,4);
assert.equal(host.root.flat().some(n=>['heading','sub','count'].includes(n.className)),false);
assert.equal(host.root.flat().filter(n=>n.className==='more').length,1);
const selected = rows.find(n=>n.title==='乙 / 同名');
if (args.gesture === 'pointer') {
  host.root.elementFromPoint = () => selected;
  window.events.pointermove({...event,clientX:600});
  assert.equal(selected.highlight,'hot');
  window.events.pointerup({...event,clientX:600,buttons:0});
} else {
  selected.events.dragover(event);
  assert.equal(selected.highlight,'hot');
  assert.equal(event.dataTransfer.dropEffect,'copy');
  window.events.drop({...event,target:host});
  selected.events.drop(event);
}
window.events.dragend(event);
const results = await Promise.all(jobs);
assert.equal(results.at(-1).status,'imported');
assert.deepEqual(sent,['iris.begin','iris.cancel','iris.begin','iris.drop']);
assert.equal(host.isConnected,false);
process.stdout.write('ok');
process.exit(0);

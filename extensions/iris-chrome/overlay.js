// Isolated-world script. The page never receives a session key, endpoint or image packet.
(() => {
  const preview = !globalThis.chrome?.runtime?.id && globalThis.irisPreview;
  const runtime = preview || globalThis.chrome?.runtime;
  if (!runtime?.id) return;
  const version = '0.3.2';
  if (globalThis.__irisDragPanel === version) return;
  globalThis.__irisDragPanel = version;
  const css = new CSSStyleSheet();
  css.replaceSync(`
:host { all: initial !important; position: fixed !important; inset: 0 !important; pointer-events: none !important; z-index: 2147483647 !important; }
* { box-sizing: border-box; }
.veil { position: absolute; inset: 0; background: rgb(12 12 16 / 48%); pointer-events:none; }
.panel, .toast {
  color-scheme: light; font: 14px/1.5 "Segoe UI", "Microsoft YaHei UI", sans-serif;
  position: absolute; right: clamp(12px, 6vw, 108px); bottom: clamp(12px, 8vh, 112px);
  color: #29292c; border-radius: 12px;
  background: #fafafa; box-shadow: 0 10px 38px #0002, 0 2px 6px #0002;
  pointer-events: auto; overflow: hidden; user-select: none; direction: ltr;
}
.panel { width: min(548px, 90vw); height: min(284px, 78vh); display:grid; grid-template-columns:1fr 1fr; }
.landing { border-radius: 7px; border: 1px dashed #c5c5c8; color:#77777f;
  display:flex; margin:13px; gap:14px; flex-direction:column; align-items:center; justify-content:center; min-width:0; min-height:0; text-align:center; padding:8px; }
.landing .icon { width: 67%; height: 57%; color: #b7b7bd; }
.landing span { font-size: 13px; }
.pane { min-width:0; min-height:0; border-left:1px solid #dfdfe2; display:flex; flex-direction:column; background:#fff; }
.heading { font-weight:600; display:flex; gap:8px; align-items:center; flex-shrink:0; }
.list { overflow-y:auto; scrollbar-width:thin; scrollbar-color:#c7c7ca transparent; padding:7px 6px; flex:1; min-height:0; overscroll-behavior:contain; }
.row, .more, button { display:flex; align-items:center; gap:9px; border:0; font:inherit; text-align:left; width:100%; color:inherit; background:none; padding:0 11px; height:32px; border-radius:6px; }
.icon { width:18px; height:18px; flex:none; color:#45454a; }
.label { overflow:hidden; text-overflow:ellipsis; white-space:nowrap; min-width:0; }
.more { height:46px; flex-shrink:0; border-top:1px solid #e4e4e6; border-radius:0; padding-inline:17px; }
.more .icon { color:inherit }
.hot, button:hover, button:focus-visible { color:#6240b4; background:#efebff; }
.hot .icon, button:hover .icon { color:#7653cc }
.landing.hot { background:#efebff; border-color:#9575ef; }
.blank { padding:10px 12px; color:#8e8998; font-size:13px; }
.toast { display:flex; align-items:center; gap:12px; padding:14px 19px; max-width:min(405px, 88vw); border-radius:13px; overflow-wrap:anywhere; pointer-events:none; }
.toast::before { content:""; flex:none; display:block; width:9px; height:9px; background:#977ae7; box-shadow:0 0 0 4px #f2eeff; border-radius:50%; }
.toast.success::before { background:#329369; box-shadow:0 0 0 4px #dff5ec; }
.toast.error::before { background:#d07952; box-shadow:0 0 0 4px #faeadc; }
.toast button { width:auto; height:30px; flex:none; white-space:nowrap; color:#6442ae; background:#f1edff; pointer-events:auto; }
.panel.waiting { display:flex; align-items:center; justify-content:center; color:#77777f; }
.panel.picker { display:flex; flex-direction:column; width:min(370px,91vw); height:min(419px,84vh); background:white; padding: 16px; gap:10px; }
.picker .heading { height:28px; padding:0; font-size:15px; color:inherit }
.picker .close { width:30px; height:30px; margin-left:auto; font-size:20px; padding:0; justify-content:center; }
.picker input { width:100%; font:inherit; background:#faf9fd; color:#272630; border:1px solid #dcd7e8; border-radius:8px; padding:8px 10px; min-width:0; }
.picker input:focus { outline:2px solid #b29eee; outline-offset:-1px }
.picker .list { padding:0; }
button { cursor:pointer }
.picker .create { display:flex; gap:7px; }
.picker .submit { font-size:13px; flex:none; width:auto; background:#7451c9; color:white; }
.picker .submit:disabled { background:#aaa5b9; cursor:default }
@media (max-width:500px) {
  .panel { grid-template-columns: 40% 60% }
  .landing { margin:7px; padding:5px }
  .landing .icon { width:61px; height:52px }
  .landing span { font-size:12px }
  .more { font-size:12px; gap:4px; padding-inline:8px }
}`);
  let pressed, active, toast, toastTimer, working = false;

  function mount() {
    const host = document.createElement('div');
    const root = host.attachShadow({ mode: 'closed' });
    root.adoptedStyleSheets = [css];
    document.documentElement.append(host);
    return root;
  }

  function add(parent, tag, className = '', text = '') {
    const node = document.createElement(tag);
    node.className = className;
    node.textContent = text;
    parent.append(node);
    return node;
  }

  function icon(parent, kind = 'folder') {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('class', 'icon');
    svg.setAttribute('aria-hidden', 'true');
    const path = document.createElementNS(ns, 'path');
    path.setAttribute('fill', kind === 'iris' ? '#fdfdfe' : 'none');
    path.setAttribute('stroke', 'currentColor');
    path.setAttribute('stroke-width', kind === 'iris' ? '.54' : '1.6');
    path.setAttribute('stroke-linejoin', 'round');
    path.setAttribute('stroke-linecap', 'round');
    path.setAttribute('d', kind === 'plus' ? 'M12 4V20 M4 12H20' :
      'M2 6a2 2 0 0 1 2-2h5l2.5 2.5H20a2 2 0 0 1 2 2V18a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2Z M2 9H22');
    svg.append(path);
    if (kind === 'iris') {
      for (let i = 0; i < 7; i++) {
        const petal = document.createElementNS(ns, 'ellipse');
        for (const [k,v] of Object.entries({cx:12, cy:12.1, rx:0.85, ry:1.65,
          transform:'rotate(' + i * 360 / 7 + ' 12 14.5)', fill:'currentColor'})) {
          petal.setAttribute(k, String(v));
        }
        svg.append(petal);
      }
    }
    parent.append(svg);
  }

  function tell(message, kind = '', delay = 3600, reviewNonce) {
    toast?.host.remove();
    clearTimeout(toastTimer);
    toast = mount();
    const notice = add(toast, 'div', 'toast ' + kind, message);
    notice.setAttribute('role', 'status');
    if (reviewNonce) {
      const review = add(notice, 'button', '', '手动补图');
      review.onclick = async e => {
        if (!e.isTrusted || review.disabled) return;
        review.disabled = true;
        try {
          await ask('review', {nonce:reviewNonce});
          notice.remove();
        } catch (error) {
          tell(error.message, 'error');
        }
      };
    }
    toastTimer = setTimeout(() => toast?.host.remove(), delay);
  }

  async function ask(type, fields) {
    const reply = await runtime.sendMessage({ type: 'iris.' + type, ...fields });
    if (!reply?.value) throw new Error(reply?.error || '扩展已更新，请刷新网页后重试。');
    return reply.value;
  }

  function clear(item, cancel = true) {
    if (item !== active) return;
    item.root.host.remove();
    clearTimeout(item.timer);
    active = null;
    if (pressed?.item === item) pressed = null;
    if (cancel && item.nonce) ask('cancel', { nonce: item.nonce }).catch(() => {});
  }

  function rowsFor(folders) {
    const children = new Map(), rows = [], seen = new Set();
    for (const folder of folders) {
      if (!children.has(folder.parentId)) children.set(folder.parentId, []);
      children.get(folder.parentId).push(folder);
    }
    const stack = (children.get(null) || []).map(f => ({ f, path: '', depth: 0 })).reverse();
    while (stack.length) {
      const { f, path, depth } = stack.pop();
      if (seen.has(f.id)) continue;
      seen.add(f.id);
      const full = path ? path + ' / ' + f.name : f.name;
      rows.push({ id: f.id, name: f.name, path: full, depth });
      const nested = children.get(f.id) || [];
      for (let i = nested.length - 1; i >= 0; i--) stack.push({ f: nested[i], path: full, depth: depth + 1 });
    }
    return rows;
  }

  async function send(item, row, createName) {
    if (active !== item || working) return;
    working = true;
    clear(item, false);
    const label = createName || row.name;
    tell('正在收藏到「' + label + '」…', '', 45000);
    try {
      const payload = { nonce: item.nonce, folderId: row.id };
      if (createName !== undefined) payload.createName = createName;
      const result = await ask('drop', payload);
      if (result.reviewNonce) return tell(result.message, 'error', 18000, result.reviewNonce);
      const success = ['imported', 'reused'].includes(result.status);
      tell(success ? '「' + label + '」' + result.message : result.message, success ? 'success' : '', success ? 3600 : 6500);
    } catch (error) {
      tell(error.message, 'error', 6500);
    } finally {
      working = false;
    }
  }

  function folderRow(list, row, choose) {
    const node = add(list, choose ? 'button' : 'div', 'row');
    node.title = row.path;
    node.style.paddingLeft = (11 + Math.min(row.depth, 5) * 15) + 'px';
    icon(node);
    add(node, 'span', 'label', row.name);
    if (choose) node.addEventListener('click', e => { if (e.isTrusted) choose(row); });
    return node;
  }

  function picker(item) {
    item.picking = true;
    const pane = item.panel;
    pane.className = 'panel picker';
    pane.replaceChildren();
    const header = add(pane, 'div', 'heading', '选择文件夹');
    const close = add(header, 'button', 'close', '×');
    close.setAttribute('aria-label', '取消收藏');
    close.onclick = () => clear(item);
    const search = add(pane, 'input');
    search.placeholder = '搜索文件夹名称或路径';
    const list = add(pane, 'div', 'list');
    const filter = () => {
      const term = search.value.trim().toLowerCase();
      list.replaceChildren();
      for (const row of [item.all, ...item.rows]) {
        if (!row.path.toLowerCase().includes(term)) continue;
        folderRow(list, term ? { ...row, name: row.path, depth: 0 } : row, selected => send(item, selected));
      }
      if (!list.childElementCount) add(list, 'div', 'blank', '没有匹配的文件夹');
    };
    search.oninput = filter;
    filter();
    const bar = add(pane, 'div', 'create');
    const name = add(bar, 'input');
    name.placeholder = '新建顶层文件夹';
    name.maxLength = 120;
    const submit = add(bar, 'button', 'submit', '新建并收藏');
    submit.disabled = true;
    name.oninput = () => { submit.disabled = !name.value.trim(); };
    submit.onclick = e => { if (e.isTrusted && name.value.trim()) send(item, item.all, name.value.trim()); };
    pane.addEventListener('keydown', e => {
      e.stopPropagation();
      if (e.key === 'Escape') clear(item);
      if (e.isTrusted && e.key === 'Enter' && e.target === name && !e.isComposing && !submit.disabled) {
        send(item, item.all, name.value.trim());
      }
    });
    search.focus();
  }

  function highlight(item, node, y) {
    item.hot?.classList.remove('hot');
    item.hot = node;
    if (!node) return;
    node.classList.add('hot');
    const {list} = item.targets.get(node);
    if (list) {
      const box = list.getBoundingClientRect();
      if (y < box.top + 22) list.scrollTop -= 14;
      if (y > box.bottom - 22) list.scrollTop += 14;
    }
  }

  function commit(item, node, event) {
    const target = item.targets.get(node);
    if (!target || active !== item || item.picking || !event.isTrusted) return;
    event.preventDefault();
    event.stopPropagation();
    pressed = null;
    if (target.row) return send(item, target.row);
    picker(item);
  }

  function arm(item, node, row, list) {
    item.targets.set(node, {row, list});
    const over = e => {
      if (!e.isTrusted || active !== item || item.picking) return;
      e.preventDefault();
      e.stopPropagation();
      e.dataTransfer.dropEffect = 'copy';
      highlight(item, node, e.clientY);
    };
    node.addEventListener('dragenter', over);
    node.addEventListener('dragover', over);
    node.addEventListener('dragleave', e => {
      if (!node.contains(e.relatedTarget)) node.classList.remove('hot');
    });
    node.addEventListener('drop', e => commit(item, node, e));
  }

  function panel(item) {
    add(item.root, 'div', 'veil');
    item.panel = add(item.root, 'div', 'panel');
    item.targets = new Map();
  }

  function render(item, library) {
    if (!item.panel) panel(item);
    item.panel.replaceChildren();
    item.panel.classList.remove('waiting');
    const main = add(item.panel, 'div', 'landing');
    icon(main, 'iris');
    add(main, 'span', '', '拖到这里添加到 Iris');
    main.title = library.libraryName + ' · 全部素材';
    item.all = { id: null, name: '全部素材', path: '全部素材', depth: 0 };
    arm(item, main, item.all);
    const pane = add(item.panel, 'div', 'pane');
    const list = add(pane, 'div', 'list');
    item.rows = rowsFor(library.folders);
    for (const row of item.rows) arm(item, folderRow(list, row), row, list);
    if (!item.rows.length) add(list, 'div', 'blank', '暂时没有文件夹，拖到下方即可新建。');
    const more = add(pane, 'div', 'more');
    icon(more, 'plus');
    add(more, 'span', '', '新建或选择文件夹');
    arm(item, more, null);
  }

  function imageIn(event) {
    const direct = event.composedPath().find(node => node instanceof HTMLImageElement);
    if (direct) return direct;
    // Some galleries place a transparent link over the image. Only accept
    // one image under the cursor inside that same media container.
    const target = event.target;
    const onX = /^(?:(?:www|mobile)\.)?(?:x|twitter)\.com$/i.test(location.hostname);
    const link = target.closest?.('a[href]');
    const scope = onX
      ? target.closest?.('[data-testid="tweetPhoto"]') || link || target.closest?.('[role="dialog"]')
      : link || target.closest?.('figure');
    if (!scope) return null;
    let selected;
    for (const img of scope.querySelectorAll('img')) {
      if (onX && !/^https:\/\/pbs\.twimg\.com\/media\//i.test(img.currentSrc || img.src)) continue;
      const box = img.getBoundingClientRect();
      if (!(event.clientX >= box.left && event.clientX < box.right &&
            event.clientY >= box.top && event.clientY < box.bottom)) continue;
      const style = getComputedStyle(img);
      if (style.visibility === 'hidden' || style.display === 'none') continue;
      if (selected) return null;
      selected = img;
    }
    return selected;
  }

  function hit(item, event) {
    // The event target outside a closed shadow tree is only the host. Test
    // against the real row, even when the site captured the pointer on press.
    let node = item.root.elementFromPoint(event.clientX, event.clientY);
    while (node && !item.targets.has(node)) node = node.parentElement;
    return node;
  }

  function begin(gesture) {
    if (gesture.item) return gesture.item.ready;
    if (active) clear(active);
    toast?.host.remove();
    const item = { root: mount() };
    gesture.item = active = item;
    item.timer = setTimeout(() => clear(item), 115000);
    // Render before the service worker wakes up or the desktop answers.
    panel(item);
    item.panel.classList.add('waiting');
    add(item.panel, 'span', '', '正在读取 Iris 文件夹…');
    item.panel.addEventListener('dragover', event => {
      if (!item.nonce) {
        event.preventDefault();
        event.dataTransfer.dropEffect = 'none';
      }
    });
    item.panel.addEventListener('drop', event => {
      if (!item.nonce) {
        event.preventDefault();
        event.stopPropagation();
        clear(item);
        tell('文件夹尚未加载，未收藏图片。请稍后重试。');
      }
    });
    item.ready = load(item, gesture.img);
    return item.ready;
  }

  async function load(item, img) {
    try {
      const response = await ask('begin', {
        src: img.currentSrc || img.src,
        index: Array.prototype.indexOf.call(document.images, img),
        anchor: img.closest('a[href]')?.href || '',
      });
      if (active !== item) {
        if (response.nonce) ask('cancel', { nonce: response.nonce }).catch(() => {});
        return;
      }
      if (response.disabled) {
        clear(item);
        tell('尚未连接 Iris。请点击工具栏的 Iris 图标，选择「连接 Iris」。', '', 5500);
        return;
      }
      item.nonce = response.nonce;
      if (response.busy) throw new Error('Iris 正忙，请回到素材网格并完成待处理的操作。');
      render(item, response);
    } catch (error) {
      if (active !== item) return;
      clear(item);
      tell(error.message, 'error');
    }
  }

  // The offline sample can show the actual panel without requiring a mouse drag.
  if (preview) {
    preview.show = async () => {
      if (active) clear(active);
      const response = await ask('begin');
      const item = { root: mount(), nonce: response.nonce, preview: true };
      active = item;
      render(item, response);
    };
  }

  function end() {
    pressed = null;
    if (active && !active.picking) clear(active);
  }

  window.addEventListener('pointerdown', e => {
    if (!e.isTrusted) return;
    if (active && (active.preview || e.target !== active.root.host)) clear(active);
    pressed = null;
    if (working || !runtime.id || e.button !== 0 || e.isPrimary === false || e.pointerType === 'touch' ||
        e.ctrlKey || e.shiftKey || e.altKey || e.metaKey || e.target.isContentEditable) return;
    const img = imageIn(e);
    if (img?.isConnected && (img.currentSrc || img.src)) {
      pressed = {img, id:e.pointerId, x:e.clientX, y:e.clientY};
    }
  }, true);

  window.addEventListener('dragstart', e => {
    if (!e.isTrusted || !e.dataTransfer || working || !runtime.id) return;
    const img = imageIn(e) || (e.target.contains?.(pressed?.img) ? pressed?.img : null);
    if (!img?.isConnected || !(img.currentSrc || img.src)) return;
    if (!pressed || img !== pressed.img) pressed = {img};
    // Keep the event until the browser decides whether the page cancelled it.
    // Native drags send pointercancel before dragover. They must keep the panel.
    pressed.native = e;
    if (!e.defaultPrevented) return begin(pressed);
  }, true);

  function pointerGesture(e) {
    return e.isTrusted && pressed && pressed.id === e.pointerId &&
      (!pressed.native || pressed.native.defaultPrevented);
  }

  window.addEventListener('pointermove', e => {
    if (!pointerGesture(e)) return;
    if (!(e.buttons & 1)) return end();
    if (!pressed.item) {
      if (Math.hypot(e.clientX - pressed.x, e.clientY - pressed.y) < 8) return;
      if (!pressed.img.isConnected) return end();
      return begin(pressed);
    }
    if (active?.nonce) highlight(active, hit(active, e), e.clientY);
  }, true);

  window.addEventListener('pointerup', e => {
    if (!pointerGesture(e) || e.button !== 0) return;
    const item = pressed.item;
    pressed = null;
    if (!item || active !== item) return;
    const node = item.nonce && hit(item, e);
    if (node) return commit(item, node, e);
    clear(item);
  }, true);

  window.addEventListener('pointercancel', e => {
    if (pointerGesture(e)) end();
  }, true);
  window.addEventListener('keydown', e => {
    if (e.isTrusted && e.key === 'Escape' && (pressed || active)) {
      pressed = null;
      if (active) clear(active);
    }
  }, true);
  window.addEventListener('dragend', end, true);
  window.addEventListener('drop', e => { if (active && e.target !== active.root.host) end(); }, true);
  window.addEventListener('blur', () => {
    if (pressed && (!pressed.native || pressed.native.defaultPrevented)) end();
  });
  window.addEventListener('pagehide', () => { pressed = null; if (active) clear(active); });
})();

import { inferOrigin, safeLink, profileFor } from './origin.mjs';
import { sendClip } from './bridge.mjs';
import { collectFields, dragPacket, imageBlob, LIMIT, MAX_DRAG, packet, readFile, readImage, remoteOrigin } from './transfer.mjs';

const $ = id => document.getElementById(id);
const stage = $('stage'), preview = $('preview'), handle = $('handle'), save = $('save');
const source = $('source'), profile = $('profile'), caption = $('caption');
let current = null, version = 0, address = '', imageUrl = '', suggestedProfile = '';
let attribution = null;
let message = '', mood = '';
let destination = null, submitting = false;

function fields() {
  const sourceUrl = source.value.trim(), profileUrl = profile.value.trim();
  // An edited source or profile must not inherit the old artist's nickname.
  const sameArtist = attribution && safeLink(sourceUrl) === attribution.sourceUrl &&
    profileFor(profileUrl) === attribution.profileUrl;
  return { sourceUrl, profileUrl, imageUrl, caption: caption.value,
    displayName: sameArtist ? attribution.displayName : '', fileName: current?.fileName };
}

function show(text, kind = '') {
  $('status').textContent = text;
  $('status').dataset.kind = kind;
}

function refresh() {
  const input = fields();
  const link = safeLink(input.sourceUrl);
  $('site').textContent = link ? new URL(link).hostname : '';
  $('count').textContent = Array.from(input.caption).length + ' / 500';
  let problem = '';
  try { collectFields(input); } catch (err) { problem = err.message; }
  const ready = Boolean(current && !problem && !submitting);
  $('direct').disabled = !ready || !destination;
  const draggable = Boolean(ready && current.size <= MAX_DRAG);
  stage.draggable = handle.draggable = draggable;
  handle.setAttribute('aria-disabled', String(!draggable));
  handle.querySelector('span').textContent = current?.size > MAX_DRAG ? '大图请保存图片包' : '拖到 Iris 文件夹';
  save.disabled = !ready;
  if (current && problem) show(problem, 'warn');
  else if (current?.size > MAX_DRAG) show('图片超过 8 MiB，请保存图片包后拖进 Iris。');
  else show(message, mood);
}

function notice(text, kind = '') {
  message = text;
  mood = kind;
  refresh();
}

function readyToRead() {
  const id = ++version;
  if (current) {
    URL.revokeObjectURL(current.url);
    current = null;
    stage.title = '';
    preview.removeAttribute('src');
    preview.hidden = $('dimensions').hidden = true;
    $('empty').hidden = false;
  }
  $('grant').hidden = true;
  $('prompt').textContent = '正在读取图片…';
  notice('正在准备图片，可先核对来源。');
  return id;
}

function failed(id, text) {
  if (id !== version) return;
  $('prompt').textContent = '粘贴图片或将图片文件拖到这里';
  notice(text, 'warn');
}

async function display(id, data, label, fileName = '') {
  if (version !== id) return;
  const blob = imageBlob(data);
  const url = URL.createObjectURL(blob);
  const image = new Image();
  image.src = url;
  try {
    await image.decode();
  } catch {
    URL.revokeObjectURL(url);
    throw new Error('图片无法预览，请重新选择。');
  }
  if (id !== version) {
    URL.revokeObjectURL(url);
    return;
  }
  current = { data, size: blob.size, url, fileName };
  preview.src = url;
  preview.hidden = $('dimensions').hidden = false;
  $('empty').hidden = true;
  const size = blob.size >= 1048576 ? (blob.size / 1048576).toFixed(1) + ' MiB'
    : Math.max(1, Math.round(blob.size / 1024)) + ' KiB';
  $('dimensions').textContent = image.naturalWidth + ' × ' + image.naturalHeight + '   ·   ' + size;
  stage.title = imageUrl ? '图片地址  ' + imageUrl : '将图片拖入 Iris 的素材文件夹';
  notice(label + '，请核对图片和来源后拖入 Iris。', 'ok');
}

async function local(file, label) {
  if (submitting) return;
  const id = readyToRead();
  // A manually supplied picture may differ from the original web image.
  imageUrl = '';
  address = '';
  try {
    await display(id, await readFile(file), label, file.name);
  } catch (err) {
    failed(id, err.message);
  }
}

async function loadRemote(raw, target) {
  const id = readyToRead();
  const origin = remoteOrigin(raw);
  let result;
  try {
    const canFetch = origin && await chrome.permissions.contains({ origins: [origin] });
    if (canFetch) {
      result = await readImage(raw, LIMIT);
    } else if (target && (origin || /^(?:blob:https:|data:image\/(?:jpeg|png|webp|bmp);base64,)/i.test(raw))) {
      // Keep page access tied to the exact document that received the context-menu action.
      const [frame] = await chrome.scripting.executeScript({ target, func: readImage, args: [raw, LIMIT] });
      result = frame.result;
    }
  } catch {
    // A page may have navigated away, or activeTab access may have ended.
  }
  if (version !== id) return;
  if (result?.error === 'large') return failed(id, '图片超过 32 MiB，请选择较小的图片。');
  if (result?.data) {
    try { return await display(id, result.data, '图片就绪'); }
    catch (err) { return failed(id, err.message); }
  }
  if (origin && !(await chrome.permissions.contains({ origins: [origin] })) && id === version) {
    $('grant').hidden = false;
    const domain = new URL(raw).hostname;
    $('grant').title = '向 Chrome 请求 ' + domain + ' 的图片读取权限';
    return failed(id, '可授权读取 ' + domain + '，或复制图片后按 Ctrl+V。');
  }
  failed(id, '网页未提供可用图片，请复制图片后按 Ctrl+V 或选择本地文件。');
}

$('grant').addEventListener('click', async () => {
  const origin = remoteOrigin(address), id = version;
  if (!origin) return;
  try {
    const allowed = await chrome.permissions.request({ origins: [origin] });
    if (id !== version) return;
    if (allowed) return await loadRemote(address, null);
  } catch { /* Local paste and file input remain available. */ }
  failed(id, '未获得读取权限，可复制图片后按 Ctrl+V。');
});

$('connect').addEventListener('click', () => chrome.runtime.openOptionsPage());
$('direct').addEventListener('click', async () => {
  if (!destination || submitting || !current || $('direct').disabled) return;
  submitting = true;
  notice('正在发送到 Iris…');
  try {
    const response = await sendClip(destination.libraryId, destination.folderId, packet(fields(), current.data));
    destination = null;
    $('direct').hidden = true;
    notice(response.message, response.status === 'imported' ? 'ok' : '');
  } catch (err) {
    notice(err.message, 'warn');
  } finally {
    submitting = false;
    refresh();
  }
});
$('replace').addEventListener('click', () => $('file').click());
$('file').addEventListener('change', event => {
  const file = event.target.files[0];
  event.target.value = '';
  if (file) local(file, '已选择本地图片');
});

document.addEventListener('paste', event => {
  const file = Array.from(event.clipboardData.files).find(f => f.type.startsWith('image/'));
  if (file) {
    event.preventDefault();
    local(file, '已粘贴图片');
  }
});

stage.addEventListener('dragover', event => {
  if (!event.dataTransfer.types.includes('Files')) return;
  event.preventDefault();
  event.dataTransfer.dropEffect = 'copy';
  stage.dataset.over = '';
});
stage.addEventListener('dragleave', () => delete stage.dataset.over);
stage.addEventListener('drop', event => {
  event.preventDefault();
  delete stage.dataset.over;
  const files = event.dataTransfer.files;
  if (files.length === 1) local(files[0], '已选择本地图片');
  else notice('请一次拖入一张本地图片。', 'warn');
});

source.addEventListener('input', () => {
  if (profile.value === suggestedProfile) {
    suggestedProfile = inferOrigin({ pageUrl: source.value }).profileUrl;
    profile.value = suggestedProfile;
  }
  refresh();
});
source.addEventListener('change', () => {
  source.value = safeLink(source.value) || source.value;
  refresh();
});
profile.addEventListener('change', () => {
  profile.value = profileFor(profile.value) || profile.value;
  refresh();
});
profile.addEventListener('input', refresh);
caption.addEventListener('input', refresh);

function beginDrag(event) {
  if (!current || !handle.draggable) return event.preventDefault();
  try {
    dragPacket(event.dataTransfer, packet(fields(), current.data));
    event.dataTransfer.setDragImage(handle, 36, 21);
  } catch (err) {
    event.preventDefault();
    notice(err.message, 'warn');
  }
}
for (const zone of [stage, handle]) {
  zone.addEventListener('dragstart', beginDrag);
  zone.addEventListener('dragend', event => {
    if (event.dataTransfer.dropEffect === 'copy') notice('请在 Iris 中查看导入结果。', 'ok');
  });
}

save.addEventListener('click', () => {
  if (!current || save.disabled) return;
  const blob = new Blob([packet(fields(), current.data)], { type: 'application/octet-stream' });
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.download = 'Iris-' + Date.now() + '.irisclip';
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  notice('请把下载的 .irisclip 文件拖到 Iris 的目标文件夹。', 'ok');
});

async function start() {
  notice('支持 JPG、PNG、WebP 和 BMP，最大 32 MiB。');
  const key = location.hash.slice(1);
  if (!/^draft-[0-9a-f-]{36}$/.test(key)) return;
  const draft = (await chrome.storage.session.get(key))[key];
  await chrome.storage.session.remove(key);
  if (!draft || Date.now() - draft.created > 120000) {
    return notice('选图记录已失效，请在图片上重新右键。', 'warn');
  }
  const { metadata, raw, target } = draft;
  attribution = metadata;
  source.value = metadata.sourceUrl;
  profile.value = suggestedProfile = metadata.profileUrl;
  caption.value = metadata.caption;
  imageUrl = metadata.imageUrl;
  address = raw;
  if (draft.destination) {
    destination = draft.destination;
    $('direct').textContent = '保存到「' + destination.name + '」';
    $('direct').hidden = false;
    notice('站点未提供可用图片。请粘贴图片或选择文件后保存到已选位置。', 'warn');
  }
  refresh();
  if (raw) await loadRemote(raw, target);
}

start().catch(() => notice('未能读取网页图片，可以粘贴或选择本地图片。', 'warn'));

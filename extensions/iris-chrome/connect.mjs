import { connect, disconnect, folders } from './bridge.mjs';

const $ = id => document.getElementById(id);
$('version').textContent = 'v' + chrome.runtime.getManifest().version;
let checking = false;

async function refresh(action) {
  if (checking) return;
  checking = true;
  const request = action === 'connect';
  $('state').textContent = request ? '等待允许' : '检查中';
  $('state').classList.remove('online');
  $('message').hidden = true;
  $('guidance').textContent = request ? '请切换到 Iris 桌面端，点击「允许连接」。' : '正在检查连接…';
  for (const id of ['connect', 'refresh', 'disconnect']) $(id).disabled = true;
  let data;
  try {
    if (action === 'disconnect') await disconnect();
    else if (request) data = await connect();
    else if ((await chrome.storage.local.get('irisResume')).irisResume) data = await folders();
  } catch (error) {
    $('message').textContent = error.message;
    $('message').hidden = false;
  } finally {
    $('state').textContent = data ? '已连接' : '未连接';
    $('state').classList.toggle('online', Boolean(data));
    $('title').textContent = data?.libraryName || '';
    $('count').textContent = data ? data.folders.length + ' 个文件夹' + (data.busy ? ' · 桌面端正忙' : '') : '';
    $('guidance').textContent = data ? '回到原网页，拖动图片到右下角面板，放在左侧收藏区或右侧文件夹。'
      : '打开 Iris 素材库，点击下方按钮，再到桌面端允许连接。';
    $('connect').hidden = Boolean(data);
    $('library').hidden = !data;
    $('disconnect').hidden = !(await chrome.storage.local.get('irisResume')).irisResume;
    $('connect').textContent = $('disconnect').hidden ? '连接 Iris' : '重新连接 Iris';
    for (const id of ['connect', 'refresh', 'disconnect']) $(id).disabled = false;
    checking = false;
  }
}

for (const id of ['connect', 'refresh', 'disconnect']) $(id).addEventListener('click', () => refresh(id));
chrome.storage.onChanged.addListener((changes, area) => {
  if (area === 'session' && changes.irisBridge && !checking) refresh();
});
// Chrome may focus an existing options page rather than load it again.
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible') refresh();
});
refresh();

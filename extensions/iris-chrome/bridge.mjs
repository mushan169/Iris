// Use only from trusted extension contexts. The website gets no endpoint or session key.
const UUID = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
const KEY = /^[A-Za-z0-9_-]{43}$/;
const invalid = 'Iris 返回的数据不完整，请检查桌面端版本并重新连接。';
const unpaired = '请在扩展设置中连接本机的 Iris。';
const changed = '当前素材库已变更，请重新连接后再拖放。';
const validPort = port => Number.isInteger(port) && port >= 1024 && port <= 65535;
const isId = value => typeof value === 'string' && UUID.test(value);

async function current(libraryId) {
  const { irisBridge: session } = await chrome.storage.session.get('irisBridge');
  if (!session || !validPort(session.port) || typeof session.token !== 'string' ||
      !KEY.test(session.token) || !isId(session.libraryId)) {
    throw new Error(unpaired);
  }
  if (libraryId !== undefined && libraryId !== session.libraryId) throw new Error(changed);
  return session;
}

async function post(session, action, folderId = null, body = '') {
  const headers = { 'Content-Type': 'text/plain; charset=utf-8' };
  const handshake = action === 'connect';
  if (handshake) {
    headers['X-Iris-Extension'] = chrome.runtime.id;
    headers['X-Iris-Client'] = session.client;
    headers['X-Iris-Interactive'] = session.interactive ? '1' : '0';
  } else {
    headers.Authorization = 'Bearer ' + session.token;
  }
  if (!handshake && action !== 'folders') {
    headers['X-Iris-Library'] = session.libraryId;
    if (folderId != null && folderId !== '') {
      if (!isId(folderId)) throw new Error('目标文件夹无效，请重新选择。');
      headers['X-Iris-Folder'] = folderId;
    }
  }
  let response, result;
  try {
    response = await fetch('http://127.0.0.1:' + session.port + '/v1/' + action, {
      method: 'POST', body, headers, credentials: 'omit', cache: 'no-store', redirect: 'error',
      referrerPolicy: 'no-referrer', signal: AbortSignal.timeout(handshake && session.interactive ? 55000 : 22000),
    });
    result = await response.json();
  } catch (error) {
    if (error.name === 'TimeoutError' || error.name === 'AbortError') {
      throw new Error(handshake ? '连接超时，请重新连接并在 Iris 中允许。' : '连接超时，请先在 Iris 中检查操作结果。');
    }
    if (response) throw new Error(invalid);
    throw new Error('无法连接 Iris，请打开素材库并确认 Chrome 拖放已开启。');
  }
  if (!response.ok) {
    if (response.status === 401 || response.status === 403) {
      const denied = result?.error;
      let message = '请在扩展中点击「连接 Iris」，然后在桌面端允许连接。';
      if (handshake && session.interactive) {
        if (/^已(?:连接|授权)其他扩展/.test(denied)) {
          message = '此库已授权其他扩展，请先在 Iris 的「Chrome 拖放」中撤销旧授权。';
        } else if (denied === 'Iris 未允许此次连接。') {
          message = 'Iris 未允许此次连接。';
        }
      }
      const error = new Error(message);
      error.reconnect = true;
      throw error;
    }
    if (response.status === 504) throw new Error('响应超时，请先在 Iris 中检查操作结果。');
    const message = result?.error;
    throw new Error(typeof message === 'string' && message && !message.includes(session.token || session.client)
      ? message.slice(0, 200) : 'Iris 暂时无法处理此请求，请检查桌面端。');
  }
  return result;
}

function folder(row) {
  if (!isId(row?.id) || typeof row.name !== 'string' || !(row.parentId === null || isId(row.parentId))) {
    throw new Error(invalid);
  }
  return { id: row.id, name: row.name, parentId: row.parentId };
}

function catalog(data, session) {
  if (!isId(data?.libraryId) || !Array.isArray(data.folders) ||
      typeof data.libraryName !== 'string' || typeof data.busy !== 'boolean') throw new Error(invalid);
  if (session.libraryId && data.libraryId !== session.libraryId) throw new Error(changed);
  return {
    libraryId: data.libraryId, libraryName: data.libraryName,
    busy: data.busy, folders: data.folders.map(folder),
  };
}

// The persistent identifier belongs to this installation only. The desktop
// still has to approve it for each library and issue a fresh session token.
export async function connect(interactive = true, port = 41583) {
  if (!validPort(port) || !/^[a-p]{32}$/.test(chrome.runtime.id)) throw new Error(unpaired);
  const local = chrome.storage.local;
  await local.setAccessLevel({ accessLevel: 'TRUSTED_CONTEXTS' });
  let { irisClient: client } = await local.get('irisClient');
  if (!interactive && !(await local.get('irisResume')).irisResume) throw new Error(unpaired);
  if (typeof client !== 'string' || !KEY.test(client)) {
    if (!interactive) throw new Error(unpaired);
    client = btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(32))))
      .replaceAll('+', '-').replaceAll('/', '_').slice(0, 43);
    await local.set({ irisClient: client });
  }
  const data = await post({ port, client, interactive }, 'connect');
  const result = catalog(data, {});
  if (typeof data.token !== 'string' || !KEY.test(data.token)) throw new Error(invalid);
  if (!interactive && !(await local.get('irisResume')).irisResume) throw new Error(unpaired);
  await chrome.storage.session.set({ irisBridge: { port, token: data.token, libraryId: result.libraryId } });
  if (interactive) await local.set({ irisResume: true });
  return result;
}

export async function disconnect() {
  await chrome.storage.local.set({ irisResume: false });
  await chrome.storage.session.remove('irisBridge');
}

let reconnecting;
export async function folders() {
  const { irisBridge } = await chrome.storage.session.get('irisBridge');
  if (irisBridge) {
    const session = await current();
    try {
      return catalog(await post(session, 'folders'), session);
    } catch (error) {
      if (!error.reconnect) throw error;
    }
  }
  // Only a read may re-establish a session. Never retry an import or creation.
  reconnecting ??= connect(false).finally(() => { reconnecting = null; });
  return reconnecting;
}

export async function sendClip(libraryId, folderId, packet) {
  if (!isId(libraryId)) throw new Error(changed);
  if (typeof packet !== 'string' || !packet.startsWith('IRISCLIP/1\n')) throw new Error('请重新拖入图片。');
  const data = await post(await current(libraryId), 'import', folderId, packet);
  if (!['imported', 'reused', 'skipped', 'cancelled', 'pending'].includes(data?.status) ||
      typeof data.message !== 'string') throw new Error(invalid);
  return { status: data.status, message: data.message };
}

export async function createFolder(libraryId, parentId, name) {
  if (!isId(libraryId)) throw new Error(changed);
  if (typeof name !== 'string' || !name.trim()) throw new Error('请填写文件夹名称。');
  return folder(await post(await current(libraryId), 'create', parentId, name.trim()));
}

import { folders, sendClip, createFolder } from './bridge.mjs';
import { inferOrigin, safeLink } from './origin.mjs';
import { contextForImage } from './context.mjs';
import { LIMIT, packet, readImage, remoteOrigin } from './transfer.mjs';

const gestureLife = 120000;
const stale = '收藏目标已过期，请重新拖动图片。';
const sending = new Set();
const loading = new Map();

function allowed(sender) {
  return sender.id === chrome.runtime.id && sender.tab?.id > 0 && sender.frameId === 0 &&
    Boolean(sender.documentId) && /^https?:\/\//.test(sender.url);
}

// Artwork hosts sometimes require the original page's origin as referrer.
export function knownArtwork(page, src) {
  if (!remoteOrigin(src) || !src.startsWith('https:')) return false;
  const site = new URL(page);
  const image = new URL(src);
  if (site.protocol !== 'https:' || site.port) return false;
  if (/^(www\.)?pixiv\.net$/.test(site.hostname)) {
    return image.hostname === 'i.pximg.net' && /^\/(?:c\/[^/]+\/)?(?:img-original|img-master|custom-thumb|img-zip-ugoira)\//.test(image.pathname);
  }
  return /^(?:(?:www|mobile)\.)?(?:x|twitter)\.com$/.test(site.hostname) &&
    image.hostname === 'pbs.twimg.com' && image.pathname.startsWith('/media/');
}

async function capture(target, src, index) {
  try {
    const [frame] = await chrome.scripting.executeScript({ target, func: contextForImage, args: [src, index ?? null] });
    return frame.result;
  } catch { return {}; }
}

async function readSelected(target, page, src) {
  const host = remoteOrigin(src);
  const local = src.startsWith(page + '/') || src.startsWith('blob:' + page + '/') ||
    /^data:image\/(?:jpeg|png|webp|bmp);base64,/i.test(src);
  if (!local && !host) return null;
  const artwork = knownArtwork(page, src);
  // Let the originating document read its own visible resource first.
  try {
    const [frame] = await chrome.scripting.executeScript({
      target, func: readImage, args: [src, LIMIT, artwork],
    });
    if (frame.result?.data || frame.result?.error === 'large') return frame.result;
  } catch { /* A page may navigate, or its content policy may block the read. */ }
  // Only retry the exact verified image resource, never the enclosing link.
  if (host && await chrome.permissions.contains({ origins: [host] })) return readImage(src, LIMIT);
  return null;
}

async function startDrag(request, sender, key) {
  const src = request.src;
  if (typeof src !== 'string' || !src || src.length > (src.startsWith('data:') ? 2 * 1024 * 1024 : 8192)) {
    throw new Error('图片链接过长，请使用右键收藏。');
  }
  const nonce = crypto.randomUUID();
  loading.set(key, nonce);
  try {
    // Do not let script injection or attribution delay the folder targets.
    // Re-check the selected element in its original document on drop.
    const catalog = await folders();
    if (loading.get(key) !== nonce) throw new Error(stale);
    const state = { nonce, created: Date.now(), libraryId: catalog.libraryId,
      documentId: sender.documentId, src, index: request.index,
      pageUrl: safeLink(sender.url), anchor: safeLink(request.anchor) };
    await chrome.storage.session.set({ [key]: state });
    return { ...catalog, nonce };
  } finally {
    if (loading.get(key) === nonce) loading.delete(key);
  }
}

export async function routeDrag(request, sender, openReview) {
  if (!allowed(sender)) throw new Error('仅支持普通网页中的图片。');
  if (request.type === 'iris.begin' && !(await chrome.storage.local.get('irisResume')).irisResume) {
    return { disabled: true };
  }
  const key = 'irisDrag:' + sender.tab.id;
  const target = { tabId: sender.tab.id, documentIds: [sender.documentId] };
  if (request.type === 'iris.begin') return startDrag(request, sender, key);
  const state = (await chrome.storage.session.get(key))[key];
  if (!state || state.nonce !== request.nonce || state.documentId !== sender.documentId ||
      Date.now() - state.created > gestureLife || sending.has(key)) throw new Error(stale);
  if (request.type === 'iris.cancel') {
    await chrome.storage.session.remove(key);
    return {};
  }
  if (request.type !== (state.review ? 'iris.review' : 'iris.drop')) throw new Error(stale);
  sending.add(key);
  try {
    await chrome.storage.session.remove(key);
    const catalog = await folders();
    if (state.libraryId !== catalog.libraryId || catalog.busy) throw new Error('请等待 Iris 空闲，确认素材库后重新拖入。');
    const folderId = state.review ? state.review.destination.folderId : request.folderId;
    const folder = catalog.folders.find(row => row.id === folderId);
    if (folderId !== null && !folder) throw new Error('文件夹已变更，请重新拖动。');
    if (state.review) {
      await openReview(state.review);
      return {};
    }
    const context = await capture(target, state.src, state.index);
    const metadata = inferOrigin({ pageUrl: state.pageUrl, srcUrl: state.src, linkUrl: state.anchor }, context);
    // An ambiguous or vanished image never triggers a privileged download.
    const result = typeof context?.alt === 'string'
      ? await readSelected(target, new URL(sender.url).origin, state.src) : null;
    if (result?.error === 'large') throw new Error('图片超过 32 MiB，请使用普通文件导入。');
    const destination = { libraryId: state.libraryId, folderId: folder?.id || null, name: folder?.name || '全部素材' };
    if (request.createName !== undefined) {
      const name = request.createName;
      if (typeof name !== 'string' || !name.trim() || name.length > 120) throw new Error('请输入有效的文件夹名称。');
      const created = await createFolder(state.libraryId, destination.folderId, name.trim());
      destination.folderId = created.id;
      destination.name = created.name;
    }
    if (!result?.data || !/^(?:iVBORw0KGgo|\/9j\/|UklGR|Qk)/.test(result.data)) {
      // Keep a one-use recovery action. Never open a separate form during a drag.
      const reviewNonce = crypto.randomUUID();
      await chrome.storage.session.set({ [key]: { nonce: reviewNonce, created: Date.now(),
        documentId: sender.documentId, libraryId: state.libraryId,
        review: { metadata, raw: '', destination } } });
      return { status: 'pending', reviewNonce, message: '无法读取这张图片，已保留收藏位置。' };
    }
    return await sendClip(state.libraryId, destination.folderId, packet(metadata, result.data));
  } finally {
    sending.delete(key);
  }
}

export function installDragRoutes(openReview) {
  chrome.runtime.onMessage.addListener((request, sender, reply) => {
    if (!['iris.begin', 'iris.drop', 'iris.cancel', 'iris.review'].includes(request?.type)) return false;
    routeDrag(request, sender, openReview).then(value => reply({ value }), error =>
      reply({ error: error.message || 'Iris 拖放失败，请重新连接。' }));
    return true;
  });
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area === 'session' && changes.irisBridge?.oldValue && !changes.irisBridge.newValue) {
      chrome.storage.session.get(null).then(values => {
        const keys = Object.keys(values).filter(k => k.startsWith('irisDrag:'));
        if (keys.length) return chrome.storage.session.remove(keys);
      });
    }
  });
  chrome.tabs.onRemoved.addListener(id => {
    loading.delete('irisDrag:' + id);
    return chrome.storage.session.remove('irisDrag:' + id);
  });
}

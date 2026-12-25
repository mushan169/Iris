import { inferOrigin } from './origin.mjs';
import { contextForImage } from './context.mjs';
import { installDragRoutes } from './drag.mjs';

const menu = 'iris-collect';
chrome.runtime.onInstalled.addListener(async () => {
  // Remove dynamic, single-site registrations left by Iris 0.2.
  const ids = ['iris-page-drop'];
  if ((await chrome.scripting.getRegisteredContentScripts({ ids })).length) {
    await chrome.scripting.unregisterContentScripts({ ids });
  }
  await chrome.storage.local.remove('irisDragSites');
  chrome.contextMenus.create({
    id: menu, title: '收藏图片到 Iris…', contexts: ['image'],
    documentUrlPatterns: ['https://*/*', 'http://*/*'],
  });
});

async function showReview(tab, clicked) {
  const src = clicked.srcUrl || '';
  const raw = src.length <= (src.startsWith('data:') ? 2 * 1024 * 1024 : 8192) ? src : '';
  let context, target;
  if (raw && tab?.id != null) {
    try {
      const [frame] = await chrome.scripting.executeScript({
        target: { tabId: tab.id, frameIds: [clicked.frameId ?? 0] },
        func: contextForImage, args: [raw],
      });
      context = frame.result;
      if (frame.documentId) target = { tabId: tab.id, documentIds: [frame.documentId] };
    } catch {
      // Cross-origin frames and restricted documents can refuse activeTab access.
    }
  }
  const metadata = inferOrigin(clicked, context);
  return openReview({ metadata, raw, target });
}

async function openReview(entry) {
  const key = 'draft-' + crypto.randomUUID();
  // Only the random key goes in window history. Do not persist the visited URL to disk.
  const draft = { ...entry, created: Date.now() };
  const previous = await chrome.storage.session.get(null);
  const expired = Object.keys(previous).filter(k =>
    k.startsWith('draft-') && draft.created - previous[k].created > 120000);
  if (expired.length) await chrome.storage.session.remove(expired);
  try {
    await chrome.storage.session.set({ [key]: draft });
  } catch {
    await chrome.storage.session.set({ [key]: { ...draft, raw: '' } });
  }
  try {
    await chrome.windows.create({
      url: chrome.runtime.getURL('review.html#' + key),
      type: 'popup', focused: true, width: 438, height: 704,
    });
  } catch (err) {
    await chrome.storage.session.remove(key);
    throw err;
  }
}

chrome.contextMenus.onClicked.addListener((info, tab) => {
  if (info.menuItemId === menu) return showReview(tab, info);
});
installDragRoutes(openReview);

chrome.action.onClicked.addListener(async tab => {
  // Already-open pages may predate the last extension update. Restore the
  // idempotent listener only in the tab on which the user clicked the icon.
  if (tab?.id > 0 && /^https?:\/\//.test(tab.url)) {
    try {
      await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ['overlay.js'] });
    } catch {
      // Restricted pages can reject injection. Settings still need to open.
    }
  }
  // Keep the page alive while the user switches to Iris to allow access.
  await chrome.runtime.openOptionsPage();
});

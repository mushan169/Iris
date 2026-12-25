import { profileFor, safeLink } from './origin.mjs';

export const LIMIT = 32 * 1024 * 1024;
export const MAX_DRAG = 8 * 1024 * 1024;
const marker = 'IRISCLIP/1\n';

function validHint(value, limit) {
  return typeof value === 'string' && value.trim() && !/[\p{C}\u2028\u2029]/u.test(value) &&
    Array.from(value).length <= limit;
}

export function collectFields({ sourceUrl, imageUrl, profileUrl, caption, displayName, fileName }) {
  const source = safeLink(sourceUrl);
  if (!source) throw new Error('请填写有效的作品页或来源网址。');
  const profile = profileFor(profileUrl);
  if (profileUrl.trim() && !profile) throw new Error('请填写 X 或 Pixiv 的画师主页，也可以留空。');
  const text = caption.replace(/\s+/gu, ' ').replace(/[\p{Cc}\p{Cf}\p{Cs}]/gu, '').trim();
  if (Array.from(text).length > 500) throw new Error('图注请控制在 500 字内。');
  const fields = { sourceUrl: source, imageUrl: safeLink(imageUrl), profileUrl: profile, caption: text };
  if (profile && validHint(displayName, 100)) fields.displayName = displayName;
  if (validHint(fileName, 255) && fileName !== '.' && fileName !== '..' && !/[/\\]/.test(fileName)) {
    fields.fileName = fileName;
  }
  return fields;
}

export function packet(fields, data) {
  if (!data || data.length > Math.ceil(LIMIT / 3) * 4) throw new Error('需要一张不超过 32 MiB 的图片。');
  return marker + JSON.stringify({ ...collectFields(fields), data });
}

export function dragPacket(transfer, payload) {
  // Use only text/plain. A URI list would make other programs attempt a remote download.
  transfer.clearData();
  transfer.effectAllowed = 'copy';
  transfer.setData('text/plain', payload);
}

export function remoteOrigin(src) {
  try {
    const url = new URL(src);
    const host = url.hostname;
    if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.port ||
        !host.includes('.') || host.includes(':') || /(?:^|\.)(?:localhost|internal|local|lan|home|arpa)\.?$/.test(host) ||
        /^[\d.]+$/.test(host)) return '';
    return url.origin + '/*';
  } catch {
    return '';
  }
}

// This same bounded reader runs in the original document (normal origin policy)
// or with browser host access for the selected image. Never load linked pages.
export async function readImage(src, limit, siteArtwork = false) {
  try {
    const response = await fetch(src, {
      credentials: 'omit', redirect: 'error', cache: 'force-cache',
      referrerPolicy: siteArtwork ? 'strict-origin' : 'no-referrer', signal: AbortSignal.timeout(12000),
    });
    if (!response.ok || !response.body) return { error: 'blocked' };
    if (Number(response.headers.get('Content-Length')) > limit) {
      await response.body.cancel();
      return { error: 'large' };
    }
    const reader = response.body.getReader();
    const chunks = [];
    let size = 0;
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > limit) {
        await reader.cancel();
        return { error: 'large' };
      }
      chunks.push(value);
    }
    const bytes = new Blob(chunks);
    const contents = await new Promise((resolve, reject) => {
      const file = new FileReader();
      file.onload = () => resolve(file.result);
      file.onerror = () => reject(file.error);
      file.readAsDataURL(bytes);
    });
    return { data: contents.slice(contents.indexOf(',') + 1) };
  } catch {
    return { error: 'blocked' };
  }
}

export function imageBlob(data) {
  if (!data || data.length > Math.ceil(LIMIT / 3) * 4) throw new Error('请使用不超过 32 MiB 的图片。');
  const head = atob(data.slice(0, 24));
  let type;
  if (head.startsWith('\x89PNG\r\n\x1a\n')) type = 'image/png';
  else if (head.startsWith('\xff\xd8\xff')) type = 'image/jpeg';
  else if (head.startsWith('RIFF') && head.slice(8, 12) === 'WEBP') type = 'image/webp';
  else if (head.startsWith('BM')) type = 'image/bmp';
  else throw new Error('目前支持 JPG、PNG、WebP 和 BMP，可复制图片后粘贴。');
  const bytes = atob(data);
  if (bytes.length > LIMIT) throw new Error('图片超过 32 MiB，请选择较小的图片。');
  const buffer = new Uint8Array(bytes.length);
  for (let i = 0; i < bytes.length; i++) buffer[i] = bytes.charCodeAt(i);
  return new Blob([buffer], { type });
}

export function readFile(file) {
  if (!file || !file.size || file.size > LIMIT) throw new Error('请使用不超过 32 MiB 的图片。');
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(',')[1]);
    reader.onerror = () => reject(new Error('图片读取失败，请重试。'));
    reader.readAsDataURL(file);
  });
}

// Public attribution only. Never use the cleaned metadata URL to request image bytes.
const X_HOSTS = new Set([
  "x.com", "www.x.com", "mobile.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com",
]);
const PIXIV_HOSTS = new Set(["www.pixiv.net", "pixiv.net"]);
const X_ROUTES = new Set([
  "about", "account", "compose", "download", "explore", "hashtag", "help", "home", "i",
  "intent", "jobs", "login", "logout", "messages", "notifications", "privacy", "search",
  "settings", "share", "signup", "status", "statuses", "tos", "user", "users", "web",
]);
const ID = /^[1-9]\d{0,19}$/;
// Common gallery image, post and attachment routes use a numeric query ID.
// Never copy arbitrary queries, signed download parameters or search strings.
const CONTENT_IDS = [
  "id", "p", "pid", "post_id", "page_id", "attachment_id", "image_id", "photo_id",
  "work_id", "artwork_id", "illust_id",
];
const PIXIV = "https://www.pixiv.net";
const X = "https://x.com";

function site(url) {
  if (!url || url.port) return "";
  if (X_HOSTS.has(url.hostname)) return X;
  if (PIXIV_HOSTS.has(url.hostname)) return PIXIV;
  return "";
}

function pixivPath(url) {
  return url.pathname.replace(/^\/(?:en|ja|zh|zh-tw|zh-cn|ko|fr|es|ru|th|de|id|it|pt-br)(?=\/)/i, "")
    .replace(/\/$/, "");
}

// Ignore duplicate keys even if their values agree. Never turn an ambiguous
// legacy URL into a usable artist ID by discarding just one of its fields.
function only(params, key, pattern) {
  const values = params.getAll(key);
  return values.length === 1 && pattern.test(values[0]) ? values[0] : "";
}

export function safeLink(input) {
  if (typeof input !== "string" || input.length > 4096) return "";
  const value = input.trim();
  if (!/^https?:\/\/[^/?#]+/i.test(value) || /[\s\\<>"{}|^\p{Cc}\p{Cf}]/u.test(value)) return "";
  let url;
  try {
    url = new URL(value);
  } catch {
    return "";
  }
  if (url.username || url.password || url.port === "0" || /%(?![a-f0-9]{2})/i.test(url.pathname)) return "";
  if (!url.hostname.startsWith("[")) {
    const name = url.hostname.replace(/\.$/, "");
    if (name.length > 253 || name.split(".").some(part => !/^[a-z\d](?:[a-z\d-]{0,61}[a-z\d])?$/i.test(part))) {
      return "";
    }
  }
  const params = new URLSearchParams(url.search);
  url.hash = "";
  url.search = "";
  if (site(url) === PIXIV) {
    const path = pixivPath(url);
    const key = path === "/member.php" && !params.has("illust_id") ? "id"
      : path === "/member_illust.php" ? "illust_id" : "";
    const id = key && only(params, key, ID);
    if (id) url.searchParams.set(key, id);
  } else if (url.hostname === "pbs.twimg.com" && !url.port) {
    const format = only(params, "format", /^(?:jpg|jpeg|png|webp|gif|avif)$/);
    const size = only(params, "name", /^(?:thumb|small|medium|large|orig|tiny|square|\d{1,4}x\d{1,4})$/);
    if (format) url.searchParams.set("format", format);
    if (size) url.searchParams.set("name", size);
  } else if (!site(url)) {
    for (const key of CONTENT_IDS) {
      const id = only(params, key, ID);
      if (id) url.searchParams.set(key, id);
    }
  }
  return url.href.length <= 4096 ? url.href : "";
}

function identify(address, expectedSite) {
  if (!address || !expectedSite) return null;
  const url = new URL(address);
  if (site(url) !== expectedSite) return null;
  if (expectedSite === X) {
    const path = url.pathname.replace(/\/$/, "");
    const id = path.match(/^\/i\/user\/([1-9]\d{0,19})$/);
    if (id) return { profile: X + "/i/user/" + id[1] };
    const post = path.match(/^\/i\/(?:web\/)?status\/([1-9]\d{0,19})(?:\/(?:photo|video)\/[1-4])?$/);
    if (post) return { post: X + "/i/web/status/" + post[1] };
    const account = path.match(/^\/([a-zA-Z0-9_]{1,15})(?:\/media|\/status(?:es)?\/([1-9]\d{0,19})(?:\/(?:photo|video)\/[1-4])?)?$/);
    if (!account || X_ROUTES.has(account[1].toLowerCase())) return null;
    const profile = X + "/" + account[1];
    return account[2] ? { profile, post: profile + "/status/" + account[2] } : { profile };
  }
  const path = pixivPath(url);
  const work = path === "/member_illust.php" ? url.searchParams.get("illust_id")
    : path.match(/^\/artworks\/([1-9]\d{0,19})$/)?.[1];
  if (work) return { post: PIXIV + "/artworks/" + work };
  const user = path === "/member.php" ? url.searchParams.get("id")
    : path.match(/^\/users\/([1-9]\d{0,19})(?:\/artworks|\/illustrations|\/manga|\/novels)?$/)?.[1];
  return user ? { profile: PIXIV + "/users/" + user } : null;
}

export function profileFor(input) {
  const address = safeLink(input);
  if (!address) return "";
  const identity = identify(address, site(new URL(address)));
  return identity && !identity.post ? identity.profile : "";
}

export function inferOrigin(info = {}, context = {}) {
  context ??= {};
  const imageUrl = safeLink(info.srcUrl);
  const page = safeLink(info.frameUrl) || safeLink(info.pageUrl);
  const platform = page && site(new URL(page));
  const here = identify(page, platform);
  const nearby = [context.anchor, info.linkUrl, context.postUrl]
    .map(link => identify(safeLink(link), platform));
  // A linked thumbnail in a gallery or timeline can belong to a different
  // artist than the surrounding page. Never inherit that page's account.
  const work = nearby.find(entry => entry?.post) || here;
  const hint = identify(safeLink(context.profileUrl), platform);
  const profileUrl = work?.profile || (work?.post && !hint?.post ? hint?.profile : "") || "";
  const sourceUrl = work?.post || work?.profile || page || imageUrl;
  const alt = typeof context.alt === "string" ? context.alt : "";
  // Some image titles repeat the full download URL, including its signature.
  const text = alt.replace(/\s+/gu, " ").replace(/\p{C}/gu, "")
    .replace(/https?:\/\/\S+/giu, address => safeLink(address)).trim();
  const caption = Array.from(text).slice(0, 500).join("");
  const result = { sourceUrl, imageUrl, profileUrl, caption };
  if (profileUrl && Array.isArray(context.authorLinks)) {
    const names = new Set();
    for (const { url, text } of context.authorLinks) {
      if (profileFor(url).toLowerCase() !== profileUrl.toLowerCase()) continue;
      const name = text.replace(/\s+/gu, " ").replace(/\p{C}/gu, "").trim();
      if (name && Array.from(name).length <= 100) names.add(name);
    }
    if (names.size === 1) result.displayName = names.values().next().value;
  }
  return result;
}

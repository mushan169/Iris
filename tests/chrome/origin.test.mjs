import assert from "node:assert/strict";
import test from "node:test";
import { inferOrigin, safeLink } from "../../extensions/iris-chrome/origin.mjs";
import { contextForImage } from "../../extensions/iris-chrome/context.mjs";

test("scoped X photo outranks the enclosing post, the other author and the page", () => {
  const info = {
    pageUrl: "https://x.com/host/status/345",
    srcUrl: "https://pbs.twimg.com/media/Iris?token=abc&format=jpg&name=4096x4096#clip",
    linkUrl: "https://mobile.twitter.com/River_1/status/12345678901234567890/photo/3?s=20",
  };
  assert.deepEqual(inferOrigin(info, {
    alt: "  朝霞\r\n  与海  ", postUrl: "https://x.com/host/status/345", profileUrl: "https://x.com/host",
  }), {
    sourceUrl: "https://x.com/River_1/status/12345678901234567890",
    imageUrl: "https://pbs.twimg.com/media/Iris?format=jpg&name=4096x4096",
    profileUrl: "https://x.com/River_1",
    caption: "朝霞 与海",
  });
});

test("timeline posts and legacy aliases work, status ID never becomes the handle", () => {
  const info = { pageUrl: "https://twitter.com/home" };
  const clicked = inferOrigin(info, { postUrl: "https://www.x.com/test/statuses/12/video/1/" });
  assert.equal(clicked.sourceUrl, "https://x.com/test/status/12");
  assert.equal(clicked.profileUrl, "https://x.com/test");
  const anonymous = inferOrigin(info, { anchor: "https://x.com/i/status/12/photo/2" });
  assert.equal(anonymous.sourceUrl, "https://x.com/i/web/status/12");
  assert.equal(anonymous.profileUrl, "");
  assert.equal(inferOrigin({ pageUrl: "https://x.com/i/user/43" }).profileUrl, "https://x.com/i/user/43");
});

test("X nicknames come only from the selected account in a tweet or photo viewer", t => {
  const src = "https://pbs.twimg.com/media/sample";
  const links = [];
  const article = {
    querySelectorAll: selector => selector === '[data-testid="User-Name"] a[href]' ? links : [],
  };
  const user = (handle, innerText, scope = article) => Object.assign(new URL("https://x.com/" + handle), {
    innerText, closest: selector => selector === "article" ? scope : null,
  });
  const photo = new URL("https://x.com/sspqdn/status/87/photo/1");
  const image = { src, alt: "caption", closest: selector =>
    selector === "article" ? article : selector === "a[href]" ? photo : null };
  globalThis.document = { images: [image] };
  globalThis.location = new URL("https://x.com/home");
  t.after(() => { delete globalThis.document; delete globalThis.location; });
  const selected = () => inferOrigin({ pageUrl: location.href, srcUrl: src }, contextForImage(src));
  links.push(user("host", "转发者"), user("sspqdn", "@sspqdn"), user("sspqdn", "内嵌引用", {}));
  assert.equal(selected().displayName, undefined);
  links.push(user("SSPQDN", " ててて\u202E "));
  assert.equal(selected().displayName, "ててて");
  assert.equal(selected().profileUrl, "https://x.com/sspqdn");
  links.push(user("sspqdn", "另一条署名"));
  assert.equal(selected().displayName, undefined);
  links.splice(0, links.length, user("host", "其他作者"), user("sspqdn", "ててて"));
  globalThis.location = photo;
  image.closest = selector => selector === '[role="dialog"]' ? article : null;
  assert.equal(selected().displayName, "ててて");
  globalThis.location = new URL("https://x.com/i/web/status/87");
  assert.equal(selected().displayName, undefined);
});

test("exact X domains and path boundaries are required", () => {
  for (const pageUrl of [
    "https://x.com.evil.example/test/status/2", "https://x.com:8888/test/status/2",
    "https://x.com/test/status/22b", "https://x.com/test/status/123/photo/5",
    "https://x.com/test/status/12/quotes", "https://x.com/test/following", "https://x.com/login",
    "https://x.com/home/status/123", "https://x.com/u%2fv/status/1", "https://x.com/search",
    "https://x.com/test/statuse/22",
  ]) {
    assert.equal(inferOrigin({ pageUrl }).profileUrl, "", pageUrl);
  }
});

test("Pixiv combines a verified profile hint with an independent work ID", () => {
  const info = {
    pageUrl: "https://pixiv.net/en/artworks/56789?utm_source=other",
    srcUrl: "https://i.pximg.net/img-original/img/2026/01/01/00/00/00/56789_p1.png?signature=abc",
  };
  assert.deepEqual(inferOrigin(info, { profileUrl: "https://www.pixiv.net/zh-cn/users/43/illustrations" }), {
    sourceUrl: "https://www.pixiv.net/artworks/56789",
    imageUrl: "https://i.pximg.net/img-original/img/2026/01/01/00/00/00/56789_p1.png",
    profileUrl: "https://www.pixiv.net/users/43",
    caption: "",
  });
  for (const profileUrl of [
    "", "https://x.com/test", "https://pixiv.net/users/43/bookmarks/artworks",
    "https://pixiv.net:4433/users/43", "https://www.pixiv.net.evil.example/users/43",
    "https://pixiv.net/artworks/56789", info.srcUrl,
  ]) {
    assert.equal(inferOrigin(info, { profileUrl }).profileUrl, "", profileUrl);
  }
  assert.equal(inferOrigin({ srcUrl: info.srcUrl }).profileUrl, "");
});

test("linked Pixiv work never inherits the surrounding unrelated account", () => {
  const info = { pageUrl: "https://pixiv.net/users/700", linkUrl: "https://pixiv.net/artworks/123" };
  const result = inferOrigin(info);
  assert.equal(result.sourceUrl, "https://www.pixiv.net/artworks/123");
  assert.equal(result.profileUrl, "");
});

test("legacy Pixiv keeps exactly one public identifier, including translated routes", () => {
  const result = inferOrigin(
    { pageUrl: "https://pixiv.net/en/member_illust.php?mode=medium&illust_id=61&hash=secret" },
    { profileUrl: "https://pixiv.net/member.php?id=73&session=secret" },
  );
  assert.equal(result.sourceUrl, "https://www.pixiv.net/artworks/61");
  assert.equal(result.profileUrl, "https://www.pixiv.net/users/73");
  for (const query of ["id=1&id=2", "id=2&illust_id=3", "id=0", "id=9b", "id=3%0A"]) {
    assert.equal(inferOrigin({ pageUrl: "https://pixiv.net/member.php?" + query }).profileUrl, "");
  }
});

test("generic pages attribute only the page, even when linking to X or Pixiv", () => {
  const info = {
    pageUrl: "https://draw.example/portfolio?session=secret#oauth",
    srcUrl: "https://images.example/path/sky.png?name=large&format=jpg&s=secret",
    linkUrl: "https://x.com/Fake/status/123",
  };
  assert.deepEqual(inferOrigin(info, {
    anchor: "https://www.pixiv.net/artworks/13", profileUrl: "https://www.pixiv.net/users/12",
    authorLinks: [{ url: "https://www.pixiv.net/users/12", text: "untrusted" }],
  }), {
    sourceUrl: "https://draw.example/portfolio", imageUrl: "https://images.example/path/sky.png",
    profileUrl: "", caption: "",
  });
  assert.equal(inferOrigin({ ...info, frameUrl: "https://gallery.example/frame" }).sourceUrl,
    "https://gallery.example/frame");
});

test("ordinary galleries keep numeric content IDs but no duplicate IDs, tracking or signed queries", () => {
  const result = inferOrigin({
    pageUrl: "https://folio.example/view?utm_campaign=summer&id=123&session=123#access_token=secret",
    srcUrl: "https://cdn.example/load?photo_id=456&token=123&signature=secret",
    linkUrl: "https://ads.example/sponsor",
  }, { alt: "晨曦 https://cdn.example/load?photo_id=456&token=secret" });
  assert.deepEqual(result, {
    sourceUrl: "https://folio.example/view?id=123", imageUrl: "https://cdn.example/load?photo_id=456",
    profileUrl: "", caption: "晨曦 https://cdn.example/load?photo_id=456",
  });
  assert.equal(safeLink("http://site.example/?p=17&source=2"), "http://site.example/?p=17");
  for (const query of ["id=2&id=3", "id=secret", "id=123%0A", "id=0", "user_id=12", "p=20a", "token=13"]) {
    assert.equal(safeLink("https://site.example/?" + query), "https://site.example/", query);
  }
  assert.equal(safeLink("https://x.com/home?id=123"), "https://x.com/home");
});

test("the selected figure, image and page provide local caption fallbacks without collecting adjacent text", () => {
  const src = "https://cdn.example/sea.webp";
  const caption = { getClientRects: () => [{}], innerText: "  月光\n  与海  " };
  const figure = {
    querySelector: selector => selector === ":scope > figcaption" ? caption : null,
    querySelectorAll: () => document.images,
  };
  const image = {
    currentSrc: src, alt: "月亮", title: "夜景",
    closest: selector => selector === "figure" ? figure : null,
  };
  globalThis.document = { images: [image], title: "画廊 · 仲夏" };
  globalThis.location = new URL("https://folio.example/gallery");
  const selected = () => inferOrigin({ pageUrl: location.href, srcUrl: src }, contextForImage(src)).caption;
  try {
    assert.equal(selected(), "月光 与海");
    document.images.push({ src: "https://cdn.example/other.webp" });
    assert.equal(selected(), "月亮");
    document.images.pop();
    caption.isContentEditable = true;
    assert.equal(selected(), "月亮");
    caption.isContentEditable = false;
    caption.getClientRects = () => [];
    image.alt = "  ";
    assert.equal(selected(), "夜景");
    image.title = "";
    assert.equal(selected(), "画廊 · 仲夏");
    // A timeline's page title must never be used to label an unrelated work.
    globalThis.location = new URL("https://x.com/home");
    assert.equal(selected(), "");
  } finally {
    delete globalThis.location;
    delete globalThis.document;
  }
});

test("invalid sources, private schemes, credentials and broken links do not survive", () => {
  for (const input of [
    null, undefined, 12, "", "file:///C:/local.png", "blob:https://example.com/id", "data:image/png;base64,AAAA",
    "javascript:alert(1)", "chrome://settings", "https://name:password@site.example/image", "https://a@x.com/name",
    "https:///broken", "https://-invalid.example", "https://example.com:0/path", "http://exa\r\nmple.com",
    "https://example.com/%zz", "https://example.com/" + "a".repeat(4096),
  ]) {
    assert.equal(safeLink(input), "");
  }
  assert.deepEqual(inferOrigin({}, null), { sourceUrl: "", imageUrl: "", profileUrl: "", caption: "" });
});

test("image query allowlist and caption length exclude arbitrary parameters and control characters", () => {
  assert.equal(safeLink("https://pbs.twimg.com/media/id?name=orig&format=jwt&token=123"),
    "https://pbs.twimg.com/media/id?name=orig");
  assert.equal(safeLink("https://pbs.twimg.com/media/id?name=small&name=orig&format=webp&signature=123"),
    "https://pbs.twimg.com/media/id?format=webp");
  const alt = "\u202E✦\u0001" + "🌄".repeat(511);
  assert.equal(inferOrigin({}, { alt }).caption, "✦" + "🌄".repeat(499));
});

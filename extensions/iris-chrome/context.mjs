// Chrome serializes this function for isolated-world execution. Keep it self-contained.
export function contextForImage(src, index) {
  // Dragging identifies the actual element even when several cards repeat the
  // same URL. A right-click without this hint must still be unambiguous.
  const selected = Number.isInteger(index) && index >= 0 ? document.images[index] : null;
  const matches = img => (img.currentSrc || img.src) === src;
  const images = selected && matches(selected) ? [selected] : Array.from(document.images).filter(matches);
  if (images.length !== 1) return {};
  const img = images[0];
  const anchor = img.closest('a[href]')?.href || '';
  const host = location.hostname.toLowerCase();
  // Bound the data sent from the page, leaving room for surrogate pairs.
  const label = value => (value || '').slice(0, 1024).trim();
  const clicked = { anchor, alt: label(img.alt) || label(img.title) };
  // Keep each visible nickname tied to its profile link. The enclosing post
  // may be a quote, and X renders a second link containing just the handle.
  const names = [], maxLinks = 16;
  function recordName(link) {
    // Keep one extra as an overflow marker so a partial set never wins.
    if (names.length > maxLinks || link.origin !== location.origin || link.isContentEditable) return;
    const text = link.innerText?.trim();
    if (!text || text.length > 200 || /[\r\n]|https?:\/\//i.test(text) || /^@\w+$/.test(text)) return;
    names.push({ url: link.origin + link.pathname, text });
  }
  if (/^(?:(?:www|mobile)\.)?(?:x|twitter)\.com$/.test(host)) {
    const article = img.closest('article');
    if (article) {
      const posts = new Set(Array.from(article.querySelectorAll('time'))
        .filter(time => time.closest('article') === article)
        .map(time => time.closest('a[href]')?.href).filter(Boolean));
      if (posts.size === 1) clicked.postUrl = posts.values().next().value;
    }
    // Full-size media can sit beside the tweet in the photo viewer.
    const scope = article || img.closest('[role="dialog"]');
    if (scope) {
      for (const link of scope.querySelectorAll('[data-testid="User-Name"] a[href]')) {
        if (article && link.closest('article') !== article) continue;
        if (/^\/\w{1,15}\/?$/.test(link.pathname)) recordName(link);
      }
    }
  } else if (/^(?:www\.)?pixiv\.net$/.test(host)) {
    const artwork = /^\/(?:[a-z]{2}(?:-[a-z]{2})?\/)?artworks\/\d+\/?$/i.test(location.pathname);
    // Never scan a whole feed for an author. Ambiguous artwork pages need manual review.
    const section = img.closest('li, article, figure');
    const linkedWork = anchor && new URL(anchor, location.href).pathname.match(/\/artworks\/(\d+)\/?$/);
    const otherWork = linkedWork && !location.pathname.replace(/\/$/, '').endsWith('/artworks/' + linkedWork[1]);
    const main = artwork && !otherWork ? img.closest('main, [role="main"]') : null;
    for (const scope of [section, main]) {
      if (!scope) continue;
      const users = new Set();
      for (const a of scope.querySelectorAll('a[href*="/users/"]')) {
        if (a.origin !== location.origin) continue;
        const user = a.pathname.match(/^\/(?:[a-z]{2}(?:-[a-z]{2})?\/)?users\/([1-9]\d*)\/?$/i);
        if (user) {
          users.add(user[1]);
          recordName(a);
        }
      }
      if (users.size === 1) clicked.profileUrl = 'https://www.pixiv.net/users/' + users.values().next().value;
      if (users.size) break;
    }
  } else {
    // A caption on a carousel can describe a different slide. Only read the
    // visible, direct caption of a single-image figure, never surrounding text.
    const figure = img.closest('figure');
    const caption = figure?.querySelector(':scope > figcaption');
    if (caption && !caption.isContentEditable && caption.getClientRects().length &&
        figure.querySelectorAll('img').length === 1) {
      clicked.alt = label(caption.innerText) || clicked.alt;
    }
    if (!clicked.alt) clicked.alt = label(document.title);
  }
  if (names.length && names.length <= maxLinks) clicked.authorLinks = names;
  return clicked;
}

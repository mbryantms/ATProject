// Use positive terms supplied by Django. Preserve original spelling and markup.
function folded(text) {
  return text
    .normalize('NFD')
    .replace(/\p{M}/gu, '')
    .toLowerCase()
    .replace(/\s+/gu, ' ');
}
export function highlightArticle() {
  const url = new URL(location.href);
  const terms = url.searchParams
    .getAll('highlight')
    .slice(0, 40)
    .map((s) => folded(s.slice(0, 256)).trim())
    .filter(Boolean);
  const root = document.querySelector('#markdownBody');
  if (!terms.length || !root) return;
  const matches = [];
  // Group contiguous inline text so emphasis, links, line wraps and drop caps
  // cannot break a phrase. Each hit can span several marks.
  const blocks = new Map();
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const parent = node.parentElement;
    if (
      parent.closest(
        'nav,button,svg,script,style,textarea,pre,code,mark,.references,.footnotes,.sidenote-column,.article-contents,.further-reading,[hidden],[aria-hidden=true]',
      )
    )
      continue;
    const block = parent.closest(
      'p,li,h1,h2,h3,h4,h5,h6,caption,figcaption,td,th,dd,dt',
    );
    if (!block) continue;
    if (!blocks.has(block)) blocks.set(block, []);
    blocks.get(block).push(node);
  }
  for (const nodes of blocks.values()) {
    let text = '';
    const positions = [];
    for (const node of nodes) {
      let offset = 0;
      for (const char of node.data) {
        const normalized = folded(char);
        if (normalized && !(normalized === ' ' && text.endsWith(' '))) {
          text += normalized;
          for (let i = 0; i < normalized.length; i++)
            positions.push({ node, offset, end: offset + char.length });
        } else if (positions.at(-1)?.node === node)
          positions.at(-1).end = offset + char.length;
        offset += char.length;
      }
    }
    const ranges = [];
    for (let i = 0; i < text.length;) {
      const hit = terms.find((t) => text.startsWith(t, i));
      if (!hit) {
        i++;
        continue;
      }
      const parts = [];
      matches.push(parts);
      for (let j = i; j < i + hit.length; j++) {
        const pos = positions[j];
        const last = ranges.at(-1);
        if (last?.node === pos.node && last.parts === parts) last.end = pos.end;
        else ranges.push({ ...pos, parts });
      }
      i += hit.length;
    }
    for (const { node, offset, end, parts } of ranges.reverse()) {
      const range = document.createRange();
      range.setStart(node, offset);
      range.setEnd(node, end);
      const mark = document.createElement('mark');
      mark.className = 'search-highlight';
      range.surroundContents(mark);
      parts.unshift(mark);
    }
  }
  if (!matches.length) return;
  const bar = document.createElement('div');
  bar.className = 'search-highlight-banner';
  bar.innerHTML =
    '<span aria-live="polite"></span><button aria-label="Previous match">↑</button><button aria-label="Next match">↓</button><button aria-label="Clear highlights">×</button>';
  document.body.append(bar);
  const [prev, next, clear] = bar.querySelectorAll('button');
  let anchor;
  try {
    anchor = document.getElementById(decodeURIComponent(location.hash.slice(1)));
  } catch {
    anchor = null;
  }
  let active = -1;
  function go(index, scroll = true) {
    matches[active]?.forEach((mark) => mark.classList.remove('find-current'));
    active = (index + matches.length) % matches.length;
    matches[active].forEach((mark) => mark.classList.add('find-current'));
    bar.firstElementChild.textContent = active + 1 + ' of ' + matches.length;
    if (scroll)
      matches[active][0].scrollIntoView({
        block: 'center',
        behavior: matchMedia('(prefers-reduced-motion: reduce)').matches
          ? 'instant'
          : 'smooth',
      });
  }
  prev.onclick = () => go(active - 1);
  next.onclick = () => go(active + 1);
  clear.onclick = () => {
    matches.flat().forEach((mark) => mark.replaceWith(...mark.childNodes));
    bar.remove();
    const current = new URL(location.href);
    current.searchParams.delete('highlight');
    history.replaceState(history.state, '', current);
  };
  const first = anchor
    ? matches.findIndex(
        (parts) =>
          anchor.contains(parts[0]) ||
          anchor.compareDocumentPosition(parts[0]) & Node.DOCUMENT_POSITION_FOLLOWING,
      )
    : 0;
  go(Math.max(first, 0), !location.hash);
}

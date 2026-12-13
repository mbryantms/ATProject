// Reuse the server-rendered hierarchy, including skipped levels and end matter.
// A closed inline outline still supplies the labels and targets.
document.addEventListener('DOMContentLoaded', () => {
  const body = document.querySelector('.article-view #markdownBody');
  const contents = body?.querySelector('.article-contents');
  if (!contents) return;

  const sections = [];
  const byNode = new Map();
  for (const source of contents.querySelectorAll('[data-toc-link]')) {
    const target = document.getElementById(source.dataset.targetId);
    if (!target || !body.contains(target)) continue;
    const node = source.closest('li');
    const parent = byNode.get(node?.parentElement.closest('li'));
    const number = source.querySelector('.section-index')?.textContent.trim() || '';
    const title = (number ? source.lastElementChild : source).textContent.trim();
    const section = {
      source,
      target,
      title,
      number,
      parent,
      depth: parent ? parent.depth + 1 : 0,
    };
    sections.push(section);
    byNode.set(node, section);
  }
  if (sections.length < 2) return;

  const wide = matchMedia('(min-width: 1440px)');
  const mobile = matchMedia('(max-width: 649px)');
  const nav = document.createElement('nav');
  nav.className = 'reading-progress';
  nav.setAttribute('aria-label', 'Section navigator');
  nav.hidden = true;
  nav.innerHTML = `
    <div class="rp-heading"><span>In this article</span><span class="rp-percent"></span></div>
    <progress max="100" value="0" aria-label="Reading progress"></progress>
    <div class="rp-trail"></div>
    <div class="rp-steps">
      <a rel="prev">← Previous</a>
      <a rel="next">Next →</a>
    </div>
    <button type="button" aria-expanded="false" aria-controls="section-outline">Full outline</button>
    <div id="section-outline" hidden></div>`;
  const trail = nav.querySelector('.rp-trail');
  const toggle = nav.querySelector('button');
  const outline = nav.querySelector('#section-outline');
  const percent = nav.querySelector('.rp-percent');
  const progress = nav.querySelector('progress');
  const prev = nav.querySelector('[rel="prev"]');
  const next = nav.querySelector('[rel="next"]');

  function makeLink(section) {
    const link = document.createElement('a');
    link.href = section.source.hash;
    if (section.number) {
      const index = document.createElement('span');
      index.textContent = section.number;
      link.append(index);
    }
    link.append(section.title);
    return link;
  }
  const entries = sections.map((section) => {
    const entry = makeLink(section);
    entry.style.paddingInlineStart = Math.min(section.depth, 4) * 0.55 + 'em';
    outline.append(entry);
    return entry;
  });
  document.body.append(nav);
  let active = -1;

  function showOutline(open) {
    toggle.setAttribute('aria-expanded', String(open));
    outline.hidden = !open;
    if (open && active >= 0) {
      const current = entries[active];
      outline.scrollTop =
        current.offsetTop - (outline.clientHeight - current.offsetHeight) / 2;
    }
  }
  toggle.addEventListener('click', () => showOutline(outline.hidden));
  nav.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && !outline.hidden) {
      showOutline(false);
      toggle.focus();
    }
  });
  nav.addEventListener('click', (event) => {
    const link = event.target.closest('a[href]');
    if (!link || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)
      return;
    const section = sections.find((item) => item.source.hash === link.hash);
    if (!section) return;
    event.preventDefault();
    showOutline(false);
    // The inline link handles focus, reduced motion, the offset and the URL.
    section.source.click();
  });

  function adjacent(link, section, label) {
    link.hidden = !section;
    if (!section) return;
    link.href = section.source.hash;
    link.title = section.title;
    link.setAttribute('aria-label', label + ' section, ' + section.title);
  }

  function select(index) {
    if (index === active) return;
    entries[active]?.removeAttribute('aria-current');
    active = index;
    entries[index].setAttribute('aria-current', 'location');
    const path = [];
    for (let item = sections[index]; item; item = item.parent)
      path.unshift(makeLink(item));
    path.at(-1).setAttribute('aria-current', 'location');
    trail.replaceChildren(...path);
    adjacent(prev, sections[index - 1], 'Previous');
    adjacent(next, sections[index + 1], 'Next');
  }

  // Do not cover full-width figures or left-margin notes.
  const overlaps = new Set();
  const observe = new IntersectionObserver((changes) => {
    for (const change of changes) {
      if (change.isIntersecting) overlaps.add(change.target);
      else overlaps.delete(change.target);
    }
    schedule();
  });
  body
    .querySelectorAll('.width-full, #sidenote-column-left .sidenote')
    .forEach((item) => observe.observe(item));

  let frame;
  function update() {
    frame = null;
    const bounds = body.getBoundingClientRect();
    const visible =
      (wide.matches || mobile.matches) &&
      contents.getBoundingClientRect().bottom < 0 &&
      bounds.bottom > 100 &&
      !overlaps.size;
    if (!visible) {
      if (!nav.hidden) showOutline(false);
      nav.hidden = true;
      return;
    }
    nav.hidden = false;
    if (!wide.matches && !outline.hidden) showOutline(false);
    const value = Math.round(
      Math.min(
        100,
        Math.max(0, (-bounds.top / Math.max(1, bounds.height - innerHeight)) * 100),
      ),
    );
    if (progress.value !== value || !percent.textContent) {
      progress.value = value;
      percent.textContent = value + '%';
    }
    // Find the last heading above the reading line without scanning a long
    // outline on every frame. Re-measure after reflow and type changes.
    let start = 0,
      end = sections.length;
    const line = Math.max(82, innerHeight * 0.15);
    while (start < end) {
      const mid = (start + end) >>> 1;
      if (sections[mid].target.getBoundingClientRect().top <= line) start = mid + 1;
      else end = mid;
    }
    const atEnd =
      window.scrollY + innerHeight >= document.documentElement.scrollHeight - 2;
    select(atEnd ? sections.length - 1 : Math.max(0, start - 1));
  }
  function schedule() {
    if (!frame) frame = requestAnimationFrame(update);
  }
  window.addEventListener('scroll', schedule, { passive: true });
  window.addEventListener('resize', schedule);
  new ResizeObserver(schedule).observe(body);
  update();
});

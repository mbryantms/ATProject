const menu = document.querySelector('.menu-switch');
const nav = document.getElementById('site-navigation');
const compact = window.matchMedia('(max-width: 849px)');
if (menu && nav) {
  function reset() {
    menu.hidden = !compact.matches;
    menu.setAttribute('aria-expanded', 'false');
    nav.hidden = compact.matches;
  }
  reset();
  compact.addEventListener('change', reset);
  menu.addEventListener('click', () => {
    nav.hidden = !nav.hidden;
    menu.setAttribute('aria-expanded', String(!nav.hidden));
    if (!nav.hidden) nav.querySelector('a')?.focus();
  });
  nav.addEventListener('keydown', (e) => {
    if (compact.matches && e.key === 'Escape') {
      reset();
      menu.focus();
    }
  });
}

const article = document.querySelector('.article-view #markdownBody');
if (article) {
  const tools = document.querySelector('.reading-options');
  tools.hidden = false;
  for (const control of tools.querySelectorAll('button[name]')) {
    const field = control.name;
    const apply = (enabled) => {
      document.documentElement.classList.toggle(field, enabled);
      control.setAttribute('aria-pressed', String(enabled));
    };
    let enabled = false;
    try {
      enabled = localStorage.getItem(field) === '1';
    } catch {
      /* optional */
    }
    apply(enabled);
    control.addEventListener('click', () => {
      enabled = !enabled;
      apply(enabled);
      try {
        localStorage.setItem(field, enabled ? '1' : '0');
      } catch {
        /* optional */
      }
    });
    if (field === 'reader-simple' && !article.querySelector('.dropcap-letter'))
      control.hidden = true;
  }
  const citation = document.querySelector('[data-article-citation]');
  if (citation && navigator.clipboard) {
    const copy = document.createElement('button');
    copy.type = 'button';
    copy.textContent = 'Copy citation';
    copy.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(citation.textContent.trim());
        copy.textContent = 'Copied';
      } catch {
        copy.textContent = 'Select the citation above to copy';
      }
    });
    citation.after(copy);
  }
  const key = 'architextual-section-' + location.pathname;
  const resume = tools.querySelector('[data-resume]');
  const save = tools.querySelector('[data-save]');
  const sections = [...article.querySelectorAll('section[id]')];
  let saved;
  try {
    saved = localStorage.getItem(key);
  } catch {
    save.hidden = true;
  }
  function update() {
    save.setAttribute('aria-pressed', String(Boolean(saved)));
    save.querySelector('span').textContent = saved ? 'Saved' : 'Save';
    save.title = saved
      ? 'Stop saving and clear my section'
      : 'Remember my section on this device';
    resume.hidden = !saved || saved === article.id || !document.getElementById(saved);
    if (!resume.hidden) resume.href = '#' + encodeURIComponent(saved);
  }
  function store(id) {
    try {
      if (id) localStorage.setItem(key, id);
      else localStorage.removeItem(key);
      saved = id;
      update();
    } catch {
      save.hidden = true;
    }
  }
  if (!sections.length) save.hidden = true;
  update();
  save.addEventListener('click', () => store(saved ? null : article.id));
  let timer;
  window.addEventListener(
    'scroll',
    () => {
      if (!saved) return;
      clearTimeout(timer);
      timer = setTimeout(() => {
        if (!saved) return;
        const current = sections
          .filter((s) => s.getBoundingClientRect().top < innerHeight / 3)
          .pop();
        if (current && saved !== current.id) store(current.id);
      }, 180);
    },
    { passive: true },
  );
}

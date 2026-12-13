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
const settings = document.querySelector('.reader-settings');
if (article && settings) {
  const trigger = settings.querySelector('.reader-trigger');
  const tools = settings.querySelector('.reading-options');
  settings.hidden = false;
  function show(open) {
    tools.hidden = !open;
    trigger.setAttribute('aria-expanded', String(open));
  }
  trigger.addEventListener('click', () => show(tools.hidden));
  settings.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && !tools.hidden) {
      show(false);
      trigger.focus();
    }
  });
  function dismiss(event) {
    if (!settings.contains(event.target)) show(false);
  }
  document.addEventListener('click', dismiss);
  document.addEventListener('focusin', dismiss);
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
}

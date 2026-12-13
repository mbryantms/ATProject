// The server renders the same links on first load, live edits and Back.
import { highlightArticle } from './search-highlights.js';

function urlFor(form) {
  const url = new URL(form.action);
  for (const [key, raw] of new FormData(form)) {
    const value = raw.trim();
    if (
      value &&
      !(key === 'scope' && value === 'all') &&
      !(key === 'sort' && value === 'relevance')
    )
      url.searchParams.set(key, value);
  }
  return url;
}

function liveResults(form, view) {
  const quick = view === 'quick';
  const results = form.querySelector('[data-search-page-results]');
  const input = form.elements.q;
  const status = form.querySelector('[role=status]');
  const initial = results.innerHTML;
  let timer, controller;
  let selected = -1;
  function stop() {
    clearTimeout(timer);
    controller?.abort();
    controller = null;
    results.removeAttribute('aria-busy');
    status.textContent = '';
    selected = -1;
    results.querySelector('.find-selected')?.classList.remove('find-selected');
  }
  function select(index) {
    const links = results.querySelectorAll('.find-title');
    if (!links.length || controller) return;
    selected = (index + links.length) % links.length;
    links.forEach((link, i) => link.classList.toggle('find-selected', i === selected));
    links[selected].scrollIntoView({ block: 'nearest' });
    status.textContent =
      selected + 1 + ' of ' + links.length + ', ' + links[selected].textContent;
  }
  function setURL(url, mode) {
    if (quick || !mode) return;
    if (mode === 'push' && location.href !== url.href) {
      history.replaceState({ ...history.state, y: window.scrollY }, '', location.href);
      history.pushState(null, '', url);
    } else history.replaceState(null, '', url);
  }
  function show(url, mode, wait = 0, restore = null) {
    stop();
    const q = url.searchParams.get('q') || '';
    setURL(url, mode);
    if (quick && !q) {
      results.innerHTML = initial;
      return;
    }
    const current = new AbortController();
    controller = current;
    results.setAttribute('aria-busy', 'true');
    if (quick) results.replaceChildren();
    else {
      results
        .querySelectorAll(
          '.find-hit, .find-count, .find-pager, .find-notice, .find-error',
        )
        .forEach((item) => item.remove());
    }
    timer = setTimeout(async () => {
      status.textContent = 'Searching…';
      try {
        const res = await fetch(url, {
          headers: { 'X-Search-View': view },
          signal: current.signal,
        });
        if (!res.ok && res.status !== 400)
          throw new Error(
            [403, 429].includes(res.status)
              ? 'Please wait a minute before trying again.'
              : 'Could not load results.',
          );
        const html = await res.text();
        if (controller !== current) return;
        results.querySelector('dialog[open]')?.close();
        results.innerHTML = html;
        selected = -1;
        if (!quick) {
          document.title = (q ? 'Search for ' + q : 'Search') + ' — Architextual';
          if (restore) {
            restoreFocus(results, restore);
            window.scrollTo({ top: restore.y || 0, behavior: 'instant' });
          } else if (mode === 'push') {
            input.focus({ preventScroll: true });
            form.scrollIntoView({ block: 'start' });
          }
        }
        const count =
          results.querySelector('[data-count]')?.dataset.count ||
          results.querySelectorAll('.find-title').length;
        status.textContent =
          q || count ? count + (quick ? ' suggestions' : ' results') : '';
      } catch (error) {
        if (controller !== current || error.name === 'AbortError') return;
        status.textContent = '';
        const notice = document.createElement('p');
        notice.setAttribute('role', 'alert');
        notice.textContent = error.message + ' ';
        const retry = document.createElement('button');
        retry.type = 'button';
        retry.textContent = 'Retry';
        retry.onclick = () => show(url, null);
        notice.append(retry);
        // Keep editable filters in place through a network error.
        results.querySelector('.find-error')?.remove();
        notice.className = 'find-error';
        results.prepend(notice);
      } finally {
        if (controller === current) {
          controller = null;
          results.removeAttribute('aria-busy');
        }
      }
    }, wait);
  }
  function edit() {
    const url = urlFor(form);
    show(url, 'replace', input.value.trim() ? 200 : 0);
  }
  input.addEventListener('input', (e) => {
    if (!e.isComposing) edit();
    else stop();
  });
  input.addEventListener('compositionend', edit);
  input.addEventListener('keydown', (e) => {
    if (e.isComposing) return;
    if (['ArrowUp', 'ArrowDown'].includes(e.key)) {
      e.preventDefault();
      select(e.key === 'ArrowUp' ? (selected < 0 ? -1 : selected - 1) : selected + 1);
    }
    if (e.key === 'Enter' && selected >= 0) {
      e.preventDefault();
      results.querySelector('.find-selected')?.click();
    }
  });
  if (!quick) {
    // Leave native details and a GET form available without scripting.
    results.addEventListener(
      'toggle',
      (e) => {
        const filters = e.target;
        if (
          !filters.matches('.find-filters[open]') ||
          !window.HTMLDialogElement ||
          window.matchMedia('(min-width: 82rem)').matches
        )
          return;
        const panel = filters.querySelector('.find-drawer');
        const dialog = document.createElement('dialog');
        dialog.className = 'find-sheet';
        dialog.setAttribute('aria-label', 'Search filters');
        const close = document.createElement('button');
        close.type = 'button';
        close.textContent = 'Close filters ×';
        close.onclick = () => dialog.close();
        dialog.addEventListener('close', () => {
          filters.append(panel);
          dialog.remove();
          filters.open = false;
          if (filters.isConnected)
            filters.querySelector('summary').focus({ preventScroll: true });
        });
        // Keep all inputs associated with the original GET form.
        filters.append(dialog);
        dialog.append(close, panel);
        dialog.showModal();
      },
      true,
    );
    form.addEventListener('submit', (e) => {
      e.preventDefault();
      results.querySelector('dialog[open]')?.close();
      show(urlFor(form), 'push');
    });
    form.addEventListener('change', (e) => {
      if (e.target.name === 'sort') show(urlFor(form), 'push');
    });
    results.addEventListener('click', (e) => {
      const link = e.target.closest('a');
      if (!link || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      if (link.hasAttribute('data-find-url')) {
        e.preventDefault();
        results.querySelector('dialog[open]')?.close();
        const url = new URL(link.href);
        input.value = url.searchParams.get('q') || '';
        show(url, 'push');
      } else {
        history.replaceState(
          { ...history.state, y: scrollY, link: link.href },
          '',
          location.href,
        );
      }
    });
    window.addEventListener('popstate', (e) => {
      const url = new URL(location.href);
      input.value = url.searchParams.get('q') || '';
      show(url, null, 0, e.state || {});
    });
    window.addEventListener('pageshow', () => {
      if (history.state?.link) restoreFocus(results, history.state);
    });
  }
  return { stop, edit };
}

function restoreFocus(results, state) {
  const link = Array.from(results.querySelectorAll('a')).find(
    (a) => a.href === state.link,
  );
  if (link) {
    const details = link.closest('details');
    if (details) details.open = true;
    link.focus({ preventScroll: true });
  }
}

function palette(trigger) {
  const dialog = document.createElement('dialog');
  dialog.className = 'find-dialog at-search';
  dialog.setAttribute('aria-label', 'Search Architextual');
  dialog.innerHTML = `
    <form role="search" method="get">
      <div class="find-field">
        <input name="q" type="search" maxlength="256" aria-label="Search articles, sources and topics" autofocus autocomplete="off" enterkeyhint="search" placeholder="Search Architextual…">
        <button type="button" aria-label="Close search">×</button>
      </div>
      <div role="status" class="find-status"></div>
      <div data-search-page-results>
        <div class="find-tips">Search by title, author, DOI or citation key. Use quotes for a phrase.</div>
      </div>
      <div class="find-bottom"><button type="submit">All results →</button><span>↑ ↓ select &nbsp; Enter open &nbsp; Esc close</span></div>
    </form>`;
  document.body.append(dialog);
  const form = dialog.querySelector('form');
  form.action = trigger.href;
  const live = liveResults(form, 'quick');
  let previous;
  function position() {
    const v = window.visualViewport;
    if (!v || !dialog.open) return;
    dialog.style.setProperty('--find-height', v.height + 'px');
    dialog.style.setProperty('--find-top', v.offsetTop + 'px');
  }
  function open() {
    if (dialog.open) {
      dialog.close();
      return;
    }
    previous = document.activeElement;
    dialog.showModal();
    position();
    form.elements.q.focus();
    form.elements.q.select();
    if (form.elements.q.value) live.edit();
  }
  window.visualViewport?.addEventListener('resize', position);
  window.visualViewport?.addEventListener('scroll', position);
  trigger.addEventListener('click', (e) => {
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    open();
  });
  document.addEventListener('keydown', (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      open();
    }
    if (e.key === 'Escape' && dialog.open) {
      e.preventDefault();
      dialog.close();
    }
  });
  dialog.querySelector('[type=button]').onclick = () => dialog.close();
  dialog.onclick = (e) => {
    if (e.target === dialog) dialog.close();
  };
  dialog.addEventListener('close', () => {
    live.stop();
    (previous && previous !== document.body ? previous : trigger).focus({
      preventScroll: true,
    });
  });
  window.addEventListener('pagehide', () => {
    if (dialog.open) dialog.close();
  });
}

document.addEventListener('DOMContentLoaded', () => {
  const trigger = document.querySelector('[data-search-trigger]');
  if (trigger && window.HTMLDialogElement) palette(trigger);
  const form = document.querySelector('[data-search-page] form');
  if (form) liveResults(form, 'results');
  highlightArticle();
});

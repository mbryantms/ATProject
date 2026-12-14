/**
 * In-editor "Markdown helper" command palette.
 *
 * A searchable overlay listing every project markdown feature (fed by
 * engine/markdown/cheatsheet.py, stamped onto the textarea as JSON). Typing
 * filters across syntax + description + section; Enter or click inserts the
 * item's CodeMirror snippet at the cursor using the same `snippet()` machinery
 * as the `{.` autocompletions, so tab-stops work identically.
 *
 * Opened by the "Markdown helper" button in the readonly reference field
 * (`[data-md-helper-open]`) or the Ctrl/Cmd-/ shortcut. CSP-safe: no inline
 * scripts or styles — all classes live in admin-post.css.
 */

import { iconItems, iconTopic, insertIcon, selectedLink } from './link-icons.js';
import { snippet } from '@codemirror/autocomplete';

function flatten(sections) {
  const items = [];
  (sections || []).forEach((section) => {
    (section.items || []).forEach((item) => {
      items.push({
        section: section.title,
        icon: section.icon || '',
        syntax: item.syntax || '',
        insert: item.insert || null,
        desc: item.desc || '',
        haystack: `${section.title} ${item.syntax} ${item.desc}`.toLowerCase(),
      });
    });
  });
  return items;
}

// Render backtick spans in a description as <code>, escaping everything else.
function descToHtml(text) {
  const escaped = text.replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  );
  return escaped.replace(/`([^`]+)`/g, '<code>$1</code>');
}

function escapeText(text) {
  return text.replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  );
}

export function mountCheatsheetPalette(view, sections) {
  const items = flatten(sections);
  if (!items.length) return null;

  // --- Build the overlay once ------------------------------------------------
  const overlay = document.createElement('dialog');
  overlay.className = 'mdh-overlay';

  overlay.setAttribute('aria-modal', 'true');
  overlay.setAttribute('aria-label', 'Markdown helper');

  const panel = document.createElement('div');
  panel.className = 'mdh-panel';

  const header = document.createElement('div');
  header.className = 'mdh-header';
  const input = document.createElement('input');
  input.type = 'text';
  input.className = 'mdh-search';
  input.placeholder =
    'Search markdown syntax — e.g. “footnote”, “admonition”, “@asset”';
  input.setAttribute('aria-label', 'Search markdown syntax');
  input.autocomplete = 'off';
  input.spellcheck = false;
  const hint = document.createElement('div');
  hint.className = 'mdh-hint';
  hint.innerHTML =
    '<kbd>↑</kbd><kbd>↓</kbd> move · <kbd>↵</kbd> insert · <kbd>Esc</kbd> close';
  header.appendChild(input);
  header.appendChild(hint);

  const list = document.createElement('ul');
  list.className = 'mdh-list';
  list.setAttribute('role', 'listbox');

  const title = document.createElement('div');
  title.className = 'desk-heading';
  title.innerHTML =
    '<strong>Markdown help</strong><button type="button">Close</button>';
  title.querySelector('button').onclick = close;
  header.prepend(title);
  const columns = document.createElement('div');
  columns.className = 'mdh-columns';
  const topics = document.createElement('nav');
  topics.setAttribute('aria-label', 'Markdown topics');
  const select = document.createElement('select');
  select.setAttribute('aria-label', 'Markdown topic');
  let topic = '';
  const labels = ['', ...new Set(items.map((item) => item.section))];
  labels.splice(labels.indexOf('Links') + 1, 0, iconTopic);
  for (const label of labels) {
    const b = document.createElement('button');
    b.type = 'button';
    b.value = label;
    b.textContent = label || 'All topics';
    b.onclick = () => chooseTopic(label);
    topics.append(b);
    select.add(new Option(b.textContent, label));
  }
  select.onchange = () => chooseTopic(select.value);
  function chooseTopic(value) {
    topic = value;
    input.placeholder =
      topic === iconTopic
        ? 'Find an icon by name, domain or file extension'
        : 'Search Markdown syntax and link icons';
    select.value = value;
    render(input.value);
    list.scrollTop = 0;
    input.focus({ preventScroll: true });
  }
  list.id = 'mdh-results';
  list.setAttribute('aria-label', 'Matching syntax');
  input.setAttribute('role', 'combobox');
  input.setAttribute('aria-expanded', 'true');
  input.setAttribute('aria-controls', list.id);
  const count = document.createElement('span');
  count.setAttribute('role', 'status');
  title.querySelector('strong').append(count);
  header.append(select);
  columns.append(topics, list);
  panel.append(header, columns);
  overlay.appendChild(panel);
  document.body.appendChild(overlay);

  let filtered = [];
  let active = 0;

  function render(query) {
    const q = query.trim().toLowerCase();
    const terms = q ? q.split(/\s+/) : [];
    const editing = !!selectedLink(view.state);
    const choices = editing
      ? [
          {
            section: iconTopic,
            key: 'auto',
            syntax: 'Automatic',
            desc: 'Match the URL',
            insert: true,
            haystack: 'automatic reset',
          },
          {
            section: iconTopic,
            key: 'off',
            syntax: 'No icon',
            desc: 'Suppress the icon',
            insert: true,
            haystack: 'off hide suppress no icon',
          },
        ]
      : [];
    const candidates = [...items, ...choices, ...iconItems];
    const matches = candidates.filter((it) =>
      terms.every((t) => it.haystack.includes(t)),
    );
    const showIcons = topic === iconTopic || q.length > 0;
    const inTopic = (label) =>
      matches.filter((it) =>
        label ? it.section === label : showIcons || it.section !== iconTopic,
      );
    filtered = inTopic(topic);
    count.textContent = ' · ' + filtered.length;
    Array.from(topics.children).forEach((b, i) => {
      const text = (b.value || 'All topics') + ' (' + inTopic(b.value).length + ')';
      b.textContent = select.options[i].textContent = text;
      b.setAttribute('aria-pressed', String(topic === b.value));
    });
    input.removeAttribute('aria-activedescendant');
    active = 0;
    list.innerHTML = '';

    if (!filtered.length) {
      const empty = document.createElement('li');
      empty.className = 'mdh-empty';
      empty.textContent = 'No matching syntax.';
      list.appendChild(empty);
      return;
    }

    let lastSection = null;
    filtered.forEach((it, idx) => {
      if (it.section !== lastSection) {
        const head = document.createElement('li');
        head.className = 'mdh-section';
        head.textContent = it.key
          ? editing
            ? 'Apply to the current link'
            : 'Insert a link with an icon'
          : it.section;
        head.setAttribute('aria-hidden', 'true');
        list.appendChild(head);
        lastSection = it.section;
      }
      const li = document.createElement('li');
      li.className = 'mdh-item';
      li.setAttribute('role', 'option');
      li.dataset.idx = String(idx);
      li.id = 'mdh-' + idx;
      li.setAttribute('aria-disabled', String(!it.insert));
      if (!it.insert) li.classList.add('mdh-item--info');
      li.innerHTML =
        `<code class="mdh-syntax">${escapeText(it.syntax)}</code>` +
        `<span class="mdh-desc">${descToHtml(it.desc)}</span>` +
        (it.insert
          ? '<span class="mdh-insert-tag">insert</span>'
          : '<span class="mdh-insert-tag mdh-insert-tag--info">reference</span>');
      if (it.key) {
        li.classList.add('mdh-icon');
        const specimen = li.querySelector('.mdh-syntax');
        specimen.classList.add('icon-specimen');
        if (it.insert !== true) {
          specimen.dataset.linkIcon = it.key;
          specimen.dataset.linkIconType = it.key === 'EPUB' ? 'text,sans,quad' : 'svg';
        }
        li.querySelector('.mdh-insert-tag').textContent = editing ? 'apply' : 'insert';
        li.title = it.desc;
      }
      li.addEventListener('mousemove', () => setActive(idx));
      li.addEventListener('click', () => choose(idx));
      list.appendChild(li);
    });
    highlight();
  }

  function itemNodes() {
    return Array.from(list.querySelectorAll('.mdh-item'));
  }

  function highlight() {
    itemNodes().forEach((node) => {
      const on = Number(node.dataset.idx) === active;
      node.classList.toggle('mdh-item--active', on);
      if (on) {
        node.setAttribute('aria-selected', 'true');
        input.setAttribute('aria-activedescendant', node.id);
        node.scrollIntoView({ block: 'nearest' });
      } else {
        node.removeAttribute('aria-selected');
      }
    });
  }

  function setActive(idx) {
    if (idx === active) return;
    active = idx;
    highlight();
  }

  function move(delta) {
    if (!filtered.length) return;
    active = (active + delta + filtered.length) % filtered.length;
    highlight();
  }

  function choose(idx) {
    const it = filtered[idx];
    if (!it?.insert) return;
    if (it.key) insertIcon(view, it.key);
    else if (it.insert) {
      // Collapse to the selection end so we never clobber selected text,
      // then let snippet() lay in the template + tab-stops.
      const at = view.state.selection.main.to;
      snippet(it.insert)(view, null, at, at);
    }
    close();
    view.focus();
  }

  function open() {
    if (overlay.open || document.querySelector('dialog[open]')) return;
    overlay.showModal();
    input.value = '';
    chooseTopic(selectedLink(view.state) ? iconTopic : '');
  }

  function close() {
    if (!overlay.open) return;
    // Native dialog dismissal returns focus to the button or shortcut origin.
    overlay.close();
  }

  function toggle() {
    if (!overlay.open) open();
    else close();
  }

  // --- Wiring ----------------------------------------------------------------
  input.addEventListener('input', () => {
    render(input.value);
    list.scrollTop = 0;
  });

  input.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      move(1);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      move(-1);
    } else if (e.key === 'Enter') {
      e.preventDefault();
      choose(active);
    } else if (e.key === 'Escape') {
      e.preventDefault();
      close();
    }
  });

  overlay.addEventListener('mousedown', (e) => {
    if (e.target === overlay) close();
  });

  document.querySelectorAll('[data-md-helper-open]').forEach((btn) => {
    btn.addEventListener('click', (e) => {
      e.preventDefault();
      open();
    });
  });

  // Global shortcut: Ctrl/Cmd-/. Bound at document level so it works from the
  // editor or anywhere on the change form.
  // Capture before CodeMirror's default toggle-comment shortcut edits the document.
  document.addEventListener(
    'keydown',
    (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === '/' && !e.altKey && !e.repeat) {
        if (!overlay.open && document.querySelector('dialog[open]')) return;
        e.preventDefault();
        e.stopPropagation();
        toggle();
      }
    },
    true,
  );

  const api = { open, close, toggle };
  window.__atpMarkdownHelper = api;
  return api;
}

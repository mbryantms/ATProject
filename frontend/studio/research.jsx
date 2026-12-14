import { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { createPortal, flushSync } from 'react-dom';
import { BookOpen, Check, Copy, ExternalLink, Search, X } from 'lucide-react';
import { Button } from './ui/button';

const field = (name) => document.getElementById('id_' + name);
const caption = (name) =>
  ({
    doi: 'DOI',
    isbn: 'ISBN',
    issn: 'ISSN',
    url: 'URL',
    container_title: 'Publication',
    issued_date: 'Issued',
    accessed_date: 'Accessed',
    source_type: 'Type',
  })[name] || name[0].toUpperCase() + name.slice(1);
function display(value) {
  if (Array.isArray(value))
    return value
      .map(
        (person) =>
          person.literal || [person.given, person.family].filter(Boolean).join(' '),
      )
      .join(' · ');
  if (value?.['date-parts'])
    return value['date-parts'].map((parts) => parts.join('-')).join(' – ');
  return typeof value === 'object' ? JSON.stringify(value) : String(value);
}
async function request(url, signal, body) {
  const opts = { signal, credentials: 'same-origin' };
  if (body) {
    opts.method = 'POST';
    opts.headers = {
      'Content-Type': 'application/json',
      'X-CSRFToken': document.querySelector('[name=csrfmiddlewaretoken]')?.value || '',
    };
    opts.body = JSON.stringify(body);
  }
  const response = await fetch(url, opts);
  if (!response.headers.get('Content-Type')?.includes('application/json'))
    throw new Error('Check your session and try again.');
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Request failed. Try again.');
  return data;
}
function useResults(url) {
  const [result, set] = useState({});
  useEffect(() => {
    if (!url) return;
    const controller = new AbortController();
    const timer = setTimeout(
      () =>
        request(url, controller.signal)
          .then((data) => {
            if (!controller.signal.aborted) set({ url, data });
          })
          .catch(() => {
            if (!controller.signal.aborted) set({ url, error: true });
          }),
      210,
    );
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [url]);
  return result.url === url ? result : {};
}
function Action({ primary = false, ...props }) {
  return (
    <Button
      size="sm"
      type="button"
      variant={primary ? 'default' : 'outline'}
      {...props}
    />
  );
}
function CopyText({ text, children }) {
  const [status, set] = useState('');
  useEffect(() => {
    if (status) {
      const timer = setTimeout(() => set(''), 1800);
      return () => clearTimeout(timer);
    }
  }, [status]);
  return (
    <Action
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text);
          set('Copied');
        } catch {
          set('Select and copy manually');
        }
      }}
    >
      {status === 'Copied' ? <Check /> : <Copy />}
      {status || children}
    </Action>
  );
}
function SourceLabel({ item }) {
  return (
    <span className="rs-label">
      <strong>{item.title}</strong>
      <small>
        {[item.author, item.year, item.venue, item.type].filter(Boolean).join(' · ')}
      </small>
    </span>
  );
}
function sourceLink(item, label = 'Open source') {
  return item?.edit ? (
    <a
      className="rs-link"
      href={item.edit}
      target="_blank"
      rel="noopener"
    >
      {label}
      <ExternalLink size={13} />
    </a>
  ) : null;
}
function Reference({ config, item }) {
  const style = field('citation_style')?.value || '';
  const { data, error } = useResults(
    config.referenceUrl + '?' + new URLSearchParams({ key: item.key, style }),
  );
  return (
    <div
      className="rs-preview"
      aria-live="polite"
    >
      <div className="rs-bar">
        <strong>
          Reference{' '}
          {data && ' · ' + (data.fallback ? 'basic format' : data.style.toUpperCase())}
        </strong>
        {sourceLink(item)}
      </div>
      {error
        ? 'Reference preview unavailable. Check the source before citing.'
        : data?.reference || 'Formatting reference…'}
    </div>
  );
}
function insert(key, position) {
  const view = window.__atpMarkdownEditorView || window.__atpPostEditorView;
  const textarea = document.querySelector('textarea[data-cm-markdown-editor="1"]');
  if (view) {
    const pos = Math.min(
      position ?? view.state.selection.main.head,
      view.state.doc.length,
    );
    view.dispatch({
      changes: { from: pos, insert: key },
      selection: { anchor: pos + key.length },
    });
    view.focus();
  } else if (textarea) {
    const pos = position ?? textarea.selectionStart;
    textarea.setRangeText(key, pos, pos, 'end');
    textarea.dispatchEvent(new Event('input', { bubbles: true }));
    textarea.focus();
  }
}
function Picker({ config, dialog, position }) {
  const [text, setText] = useState('');
  const [index, select] = useState(0);
  const [location, locate] = useState('');
  const [prefix, choose] = useState('');
  const [stage, setStage] = useState(null);
  const [message, tell] = useState('');
  const [busy, wait] = useState(false);
  const active = useRef(null);
  useEffect(() => () => active.current?.abort(), []);
  const { data, error } = useResults(
    config.citeUrl + '?q=' + encodeURIComponent(text.trim()),
  );
  const rows = data?.results || [];
  const item = rows[index];
  const locator = location.trim();
  const invalid = /[[\];%\r\n]/.test(locator);
  const syntax = (key) => '[@' + key + (locator ? ', ' + prefix + locator : '') + ']';
  function finish(key) {
    if (!key || invalid || !dialog.open) return;
    dialog.close();
    insert(syntax(key), position);
  }
  async function review(confirm) {
    const controller = new AbortController();
    active.current = controller;
    wait(true);
    tell('');
    try {
      const response = await request(config.citeCreateUrl, controller.signal, {
        identifier: text.trim(),
        action: confirm ? 'confirm' : 'review',
        ticket: stage?.ticket,
      });
      if (controller.signal.aborted) return;
      if (confirm) finish(response.key);
      else setStage(response);
    } catch (err) {
      if (!controller.signal.aborted) tell(err.message);
    } finally {
      if (!controller.signal.aborted) wait(false);
    }
  }
  function navigation(event) {
    if (event.nativeEvent.isComposing || busy || stage) return;
    if (event.key === 'Enter') {
      event.preventDefault();
      finish(item?.key);
    } else if (['ArrowDown', 'ArrowUp'].includes(event.key) && rows.length) {
      event.preventDefault();
      const next = Math.max(
        0,
        Math.min(rows.length - 1, index + (event.key === 'ArrowDown' ? 1 : -1)),
      );
      select(next);
      dialog
        .querySelectorAll('.mk-cite-row')
        [next].scrollIntoView({ block: 'nearest' });
    }
  }
  return (
    <div className="mk-panel rs">
      <div className="mk-header">
        <strong>Cite a source</strong>
        <Action
          aria-label="Close"
          onClick={() => dialog.close()}
        >
          <X />
        </Action>
      </div>
      <div className="rs-search">
        <Search size={16} />
        <input
          type="search"
          aria-label="Search sources"
          id="mk-cite-search"
          placeholder="Search sources or paste an identifier"
          autoComplete="off"
          value={text}
          disabled={busy}
          onChange={(e) => {
            setText(e.target.value);
            select(0);
            setStage(null);
            tell('');
          }}
          onKeyDown={navigation}
        />
      </div>
      {stage ? (
        <div className="rs-preview">
          <strong>
            {stage.existing
              ? 'Already in Sources'
              : 'Review new source · ' + stage.resolver}
          </strong>
          <SourceLabel item={stage} />
          <code>@{stage.key}</code> {sourceLink(stage)}
          {stage.fields && (
            <dl>
              {Object.entries(stage.fields).map(([name, value]) => (
                <div key={name}>
                  <dt>{caption(name)}</dt>
                  <dd>{display(value)}</dd>
                </div>
              ))}
            </dl>
          )}
          {!stage.existing && (
            <small>
              Creating saves this source immediately, even if you discard the article.
            </small>
          )}
        </div>
      ) : (
        <>
          <div
            className="rs-list"
            id="mk-cite-results"
          >
            {rows.map((row, i) => (
              <button
                type="button"
                className={'mk-cite-row' + (i === index ? ' mk-active' : '')}
                key={row.key}
                aria-pressed={index === i}
                onClick={() => select(i)}
              >
                <SourceLabel item={row} />
                <code>@{row.key}</code>
              </button>
            ))}
            {!rows.length && (
              <div
                className="rs-note"
                role="status"
              >
                {error
                  ? 'Search unavailable. Try again before creating a source.'
                  : data
                    ? 'No matching sources.'
                    : 'Searching…'}
              </div>
            )}
          </div>
          {item && (
            <Reference
              config={config}
              item={item}
            />
          )}
        </>
      )}
      <div className="rs-bottom">
        <div className="rs-actions">
          <select
            disabled={busy}
            aria-label="Locator type"
            value={prefix}
            onChange={(e) => choose(e.target.value)}
          >
            <option value="">Location</option>
            <option value="p. ">Page</option>
            <option value="pp. ">Pages</option>
            <option value="ch. ">Chapter</option>
            <option value="sec. ">Section</option>
            <option value="para. ">Paragraph</option>
            <option value="fig. ">Figure</option>
          </select>
          <input
            disabled={busy}
            id="mk-locator"
            aria-label="Page or location"
            maxLength={100}
            placeholder={prefix ? 'e.g. 24' : 'e.g. p. 24'}
            value={location}
            onChange={(e) => locate(e.target.value)}
            onKeyDown={navigation}
          />
          <code id="mk-syntax">{syntax((stage || item)?.key || 'key')}</code>
        </div>
        {invalid && (
          <small role="alert">
            Remove brackets, percent signs and semicolons from the location.
          </small>
        )}
        {message && <div role="alert">{message}</div>}
        {stage ? (
          <div className="rs-actions">
            <Action
              disabled={busy}
              onClick={() => {
                setStage(null);
                tell('');
              }}
            >
              Back to results
            </Action>
            <Action
              primary
              disabled={busy || invalid}
              onClick={() => (stage.existing ? finish(stage.key) : review(true))}
            >
              {stage.existing
                ? 'Use existing'
                : busy
                  ? 'Creating…'
                  : 'Create and insert'}
            </Action>
          </div>
        ) : (
          <>
            {item && (
              <div className="rs-actions">
                <CopyText text={item.key}>Copy key</CopyText>
                <CopyText text={syntax(item.key)}>Copy citation</CopyText>
                <Action
                  primary
                  disabled={invalid || busy}
                  onClick={() => finish(item.key)}
                >
                  Insert citation
                </Action>
              </div>
            )}
            <div className="rs-bar rs-new">
              <small>
                {text.trim()
                  ? 'Review a DOI, ISBN, URL or title. Identifier lookup contacts the provider.'
                  : 'Paste an identifier or enter a title to add a source.'}
              </small>
              {text.trim() && (
                <Action
                  disabled={!data || busy}
                  onClick={() => review(false)}
                >
                  {busy ? 'Looking up…' : 'Review new source'}
                </Action>
              )}
              {config.addUrl && data?.can_add !== false && (
                <a
                  className="rs-link"
                  href={config.addUrl}
                  target="_blank"
                  rel="noopener"
                >
                  Enter manually <ExternalLink size={13} />
                </a>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}

function read(input) {
  const raw = input.value.trim();
  return ['null', '[]', '{}'].includes(raw) &&
    ['authors', 'translators', 'editors', 'issued_date', 'accessed_date'].includes(
      input.name,
    )
    ? ''
    : raw;
}
function assign(input, value) {
  input.value = value;
  input.dispatchEvent(new Event('research:refresh'));
  input.dispatchEvent(new Event('input', { bubbles: true }));
  input.dispatchEvent(new Event('change', { bubbles: true }));
}
function SourceTools({ config, buttons, form }) {
  const [term, search] = useState('');
  const [review, show] = useState(null);
  const [message, tell] = useState('');
  const [busy, wait] = useState('');
  const active = useRef(null);
  const { data, error } = useResults(
    term.trim() ? config.citeUrl + '?q=' + encodeURIComponent(term.trim()) : null,
  );
  useEffect(() => {
    function invalidate(e) {
      if (active.current && e.target.name === active.current.name) {
        active.current.controller.abort();
        active.current = null;
        show(null);
        wait('');
        tell('');
      }
    }
    form.addEventListener('input', invalidate);
    return () => {
      form.removeEventListener('input', invalidate);
      active.current?.controller.abort();
    };
  }, [form]);
  async function lookup(name) {
    const identifier = field(name).value.trim();
    active.current?.controller.abort();
    const controller = new AbortController();
    active.current = { name, controller };
    show(null);
    tell('');
    wait(name);
    try {
      const response = await request(config.citeCreateUrl, controller.signal, {
        action: 'lookup',
        field: name,
        identifier,
      });
      if (controller.signal.aborted) return;
      const changes = [];
      for (const [key, value] of Object.entries(response.fields)) {
        const input = field(key);
        if (!input || input.disabled) continue;
        const before = read(input);
        const next = typeof value === 'object' ? JSON.stringify(value) : String(value);
        if (
          before === next ||
          (input.options && ![...input.options].some((o) => o.value === next))
        )
          continue;
        changes.push({ key, input, before, next, value, checked: !before });
      }
      show({ ...response, changes });
      document.getElementById('research-tools').scrollIntoView({ block: 'center' });
    } catch (err) {
      if (!controller.signal.aborted) tell(err.message);
    } finally {
      if (!controller.signal.aborted) wait('');
    }
  }
  function apply() {
    const changes = review.changes.filter((c) => c.checked);
    if (
      changes.some(
        (c) =>
          read(c.input) !== c.before ||
          c.input
            .closest('.desk-source-fields')
            ?.querySelector('.errornote:not([hidden])'),
      )
    ) {
      tell('A selected field changed. Repeat the lookup to compare it again.');
      return;
    }
    active.current = null;
    for (const c of changes) assign(c.input, c.next);
    show(null);
    tell(
      changes.length +
        ' fields updated in the form. Review Publication and save when ready.',
    );
  }
  function manual(name) {
    const input = field(name);
    if (!read(input)) {
      assign(input, term.trim());
      search('');
    } else tell('This field already has a value. Edit it directly to replace it.');
    input.focus();
  }
  return (
    <div className="rs rs-tools">
      <div className="rs-search">
        <Search size={16} />
        <input
          aria-label="Find existing source"
          type="search"
          placeholder="Find a source or paste an identifier"
          value={term}
          onChange={(e) => search(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') e.preventDefault();
            if (e.key === 'Escape') search('');
          }}
        />
      </div>
      {term.trim() && (
        <div className="rs-list">
          {data?.results.map((item) => (
            <div
              className="rs-bar"
              key={item.key}
            >
              <SourceLabel item={item} />
              <code>@{item.key}</code>
              {sourceLink(
                item,
                config.key === item.key ? 'This source' : 'Use existing',
              )}
            </div>
          ))}
          {!data?.results.length && (
            <div role="status">
              {error
                ? 'Search unavailable. Try again.'
                : data
                  ? 'No matching sources.'
                  : 'Searching…'}
            </div>
          )}
          {data && !config.key && (
            <div className="rs-actions">
              {['doi', 'isbn', 'url', 'title'].map((name) => (
                <Action
                  key={name}
                  onClick={() => manual(name)}
                >
                  Use as {caption(name)}
                </Action>
              ))}
            </div>
          )}
        </div>
      )}
      {buttons.map(({ name, host }) =>
        createPortal(
          <Action
            disabled={!!busy}
            onClick={() => lookup(name)}
          >
            <BookOpen />
            {busy === name ? 'Looking up…' : 'Look up ' + caption(name)}
          </Action>,
          host,
          name,
        ),
      )}
      {message && (
        <div
          className="rs-note"
          role="status"
        >
          {message}
        </div>
      )}
      {review && (
        <div className="rs-proposal">
          <div className="rs-bar">
            <strong>
              {review.resolver} · {new Date(review.time).toLocaleString()}
            </strong>
            <Action
              onClick={() => {
                show(null);
                tell('');
              }}
            >
              Dismiss
            </Action>
          </div>
          {review.match && review.match.key !== config.key && (
            <div>
              Already in Sources as @{review.match.key}.{' '}
              {sourceLink(review.match, 'Use existing')}
            </div>
          )}
          {review.changes.length ? (
            <>
              <small>
                Only empty fields are selected. Choose any corrections explicitly.
                Nothing is saved until you save the form.
              </small>
              {review.changes.map((change, i) => (
                <label
                  key={change.key}
                  className="rs-change"
                >
                  <input
                    type="checkbox"
                    checked={change.checked}
                    onChange={() =>
                      show({
                        ...review,
                        changes: review.changes.map((c, j) =>
                          i === j ? { ...c, checked: !c.checked } : c,
                        ),
                      })
                    }
                  />
                  <strong>{caption(change.key)}</strong>
                  <span>
                    <small>Current</small>
                    {change.before || 'Empty'}
                  </span>
                  <span>
                    <small>Proposed</small>
                    {display(change.value)}
                  </span>
                </label>
              ))}
              <Action
                primary
                disabled={!review.changes.some((c) => c.checked)}
                onClick={apply}
              >
                Apply selected fields
              </Action>
            </>
          ) : (
            <p>All available values match this record.</p>
          )}
        </div>
      )}
    </div>
  );
}

// Preserve values across type changes. Hide only unused empty publication rows.
function publicationFields(type, form) {
  const rows = [
    ...form.querySelectorAll(
      '.form-row.field-container_title,.form-row.field-volume,.form-row.field-publisher,.form-row.field-page',
    ),
  ];
  if (!rows.length) return;
  const extra = document.createElement('button');
  extra.type = 'button';
  extra.className = 'desk-button';
  rows.at(-1).after(extra);
  let expanded = false;
  function update() {
    const book = type.value === 'book';
    const web = type.value === 'webpage';
    const journal = type.value === 'article-journal';
    const secondary = rows.filter((row) => {
      if (
        row.querySelector('.errors,.errorlist') ||
        [...row.querySelectorAll('input')].some((input) => input.value)
      )
        return false;
      return (
        (web && !row.matches('.field-container_title')) ||
        (book && row.matches('.field-container_title,.field-volume')) ||
        (journal && row.matches('.field-publisher'))
      );
    });
    for (const row of rows) row.hidden = !expanded && secondary.includes(row);
    extra.hidden = !secondary.length;
    extra.textContent = expanded
      ? 'Hide optional fields'
      : 'Show all publication fields';
    extra.setAttribute('aria-expanded', String(expanded));
  }
  extra.onclick = () => {
    expanded = !expanded;
    update();
  };
  type.addEventListener('change', update);
  form.addEventListener('change', (e) => {
    if (rows.some((r) => r.contains(e.target))) update();
  });
  update();
}
export function mountResearch() {
  const dialog = document.getElementById('mk-cite-modal');
  const controls = document.querySelector('.mk-cite-controls');
  if (dialog && controls) {
    const root = createRoot(dialog);
    controls.querySelector('button').addEventListener('click', () => {
      const view = window.__atpMarkdownEditorView || window.__atpPostEditorView;
      const position =
        view?.state.selection.main.head ??
        document.querySelector('textarea[data-cm-markdown-editor="1"]')?.selectionStart;
      flushSync(() =>
        root.render(
          <Picker
            config={controls.dataset}
            dialog={dialog}
            position={position}
          />,
        ),
      );
      dialog.showModal();
      dialog.querySelector('input').focus();
    });
    dialog.addEventListener('close', () => root.render(null));
    dialog.addEventListener('click', (e) => {
      if (e.target === dialog) dialog.close();
    });
  }
  const form = document.getElementById('source_form');
  if (!form) return;
  const guide = document.getElementById('archive-guide');
  if (guide) form.querySelector('#files-group')?.before(guide);
  const tools = document.getElementById('research-tools');
  if (!tools) return;
  const type = field('source_type');
  if (type) publicationFields(type, form);
  const sections = form.querySelector('.su-sections');
  if (sections) sections.prepend(tools);
  const buttons = ['doi', 'isbn', 'url'].flatMap((name) => {
    const input = field(name);
    if (!input) return [];
    const host = document.createElement('div');
    host.className = 'rs rs-lookup';
    input.after(host);
    return [{ name, host }];
  });
  createRoot(tools).render(
    <SourceTools
      config={tools.dataset}
      form={form}
      buttons={buttons}
    />,
  );
}

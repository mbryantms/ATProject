import { useLayoutEffect, useRef, useState } from 'react';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from './ui/select';
import { Related } from './related';
import { ChevronRight, GitCompareArrows } from 'lucide-react';
import { Switch } from './ui/switch';

// The actual form controls remain in the Django POST, including date widgets,
// autocomplete, inline management fields and the Markdown textarea.
export function Native({ node, className }) {
  const host = useRef(null);
  useLayoutEffect(() => {
    if (!node) return;
    const anchor = document.createComment('studio widget');
    node.before(anchor);
    host.current.append(node);
    return () => anchor.replaceWith(node);
  }, [node]);
  return node ? (
    <div
      className={className}
      ref={host}
    />
  ) : null;
}

export function Field({ name, label, hint, compact = false }) {
  const widget = widgets.get(name);
  if (!widget) return null;
  const control = widget.querySelector('[name="' + name + '"]');
  const related = control?.matches('.admin-autocomplete,.studio-autocomplete');
  const choice = control?.tagName === 'SELECT' && !control.multiple && !related;
  const toggle = control?.type === 'checkbox';
  const caption =
    label || widget.querySelector('label,legend')?.textContent.trim().replace(/:$/, '');
  const id = 'studio-' + name;
  const update = (value) => {
    if (toggle) control.checked = value;
    else control.value = value;
    control.dispatchEvent(new Event('change', { bubbles: true }));
  };
  const help = widget.querySelector('.help');
  const attrs = {
    id,
    'data-studio-control': '',
    disabled: control?.disabled,
    'aria-label': caption,
    'aria-invalid': control?.getAttribute('aria-invalid') || undefined,
    'aria-describedby': hint ? id + '-hint' : (!compact && help?.id) || undefined,
  };
  const replace = choice || toggle || related;
  useLayoutEffect(() => {
    if (!replace) return;
    control.hidden = true;
    if (related) control.classList.replace('admin-autocomplete', 'studio-autocomplete');
    return () => {
      if (related)
        control.classList.replace('studio-autocomplete', 'admin-autocomplete');
      control.hidden = false;
    };
  }, [control, replace, related]);
  return (
    <div
      data-widget={name}
      data-compact={compact || !!hint}
      className={toggle ? 'st-toggle' : 'st-field'}
    >
      {caption && (
        <label
          className="st-caption"
          htmlFor={replace ? id : control?.id || widget.querySelector('input')?.id}
        >
          {caption}
        </label>
      )}
      {related && (
        <Related
          control={control}
          attrs={attrs}
          caption={caption}
        />
      )}
      {choice && (
        <Select
          value={control.value || '__empty__'}
          onValueChange={(value) => update(value === '__empty__' ? '' : value)}
        >
          <SelectTrigger {...attrs}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent
            position="popper"
            sideOffset={3}
          >
            {Array.from(control.options, (option) => (
              <SelectItem
                key={option.value}
                value={option.value || '__empty__'}
                disabled={option.disabled}
              >
                {option.text}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      )}
      {toggle && (
        <Switch
          {...attrs}
          checked={control.checked}
          onCheckedChange={update}
        />
      )}
      <Native node={widget} />
      {hint && (
        <p
          id={id + '-hint'}
          className="st-help"
        >
          {hint}
        </p>
      )}
    </div>
  );
}

export const widgets = new Map(
  Array.from(document.querySelectorAll('[data-django-field]'), (node) => [
    node.dataset.djangoField,
    node,
  ]),
);
export const groups = new Map(
  Array.from(
    document.querySelectorAll(':is(#post_form,#page_form) .inline-group'),
    (node) => [node.id.replace(/-group$/, ''), node],
  ),
);
export function Inline({ name, title, hint }) {
  const node = groups.get(name);
  if (!node) return null;
  const count = node.querySelectorAll('.has_original').length;
  const empty =
    !count && name !== 'further_reading' && !node.querySelector('.errorlist');
  if (empty)
    return (
      <div className="st-empty">
        <Native node={node} />
        <span>{title}</span>
        <span>None yet</span>
      </div>
    );
  return (
    <section className="st-section st-inline">
      <h3>
        {title}
        <span className="st-count">{count}</span>
      </h3>
      {hint && <p className="st-help">{hint}</p>}
      <Native node={node} />
    </section>
  );
}

export function Section({ title, children, wide = false }) {
  return (
    <section className="st-section">
      <h3>{title}</h3>
      <div className={wide ? 'st-stack' : 'st-grid'}>{children}</div>
    </section>
  );
}

// The history table has read-only rows. Keep its management fields in place
// and present the records as a timeline with one comparison link per version.
const revisions = groups.get('revisions');
const versions = Array.from(
  revisions?.querySelectorAll('tr.has_original') || [],
  (row) => {
    const text = (name) => row.querySelector('.field-' + name)?.textContent.trim();
    const link = row.querySelector('.field-version_link a');
    return {
      link,
      title: text('version_link'),
      date: text('created_at'),
      author: text('created_by'),
      note: text('editorial_note'),
      size: text('size_display'),
    };
  },
);
export function Versions() {
  if (!revisions) return null;
  return (
    <section className="st-section">
      <h3>
        Versions <span className="st-count">{versions.length}</span>
      </h3>
      <p className="st-help">
        {versions.length
          ? 'Choose a version to compare or restore its Markdown.'
          : 'Your first saved body change will appear here.'}
      </p>
      <Native
        node={revisions}
        className={revisions.querySelector('.errorlist') ? '' : 'st-preserved'}
      />
      {versions.map(({ link, title, date, author, note, size }) => (
        <a
          className="st-version"
          href={link?.getAttribute('href')}
          key={title}
          data-offline={link?.dataset.offline}
        >
          <strong>{title}</strong>
          <span>
            {note && note !== '-' && <b>{note}</b>}
            {date} · {author !== '-' && author + ' · '}
            {size}
          </span>
          <GitCompareArrows size={16} />
        </a>
      ))}
    </section>
  );
}

const assets = groups.get('post_assets') || groups.get('page_assets');
const cards = () =>
  Array.from(assets?.querySelectorAll('.inline-related:not(.empty-form)') || []);
export function Attachments() {
  const [items, setItems] = useState(cards);
  const [active, setActive] = useState(null);
  useLayoutEffect(() => {
    if (!assets) return;
    const form = assets.closest('form');
    const update = (e) => {
      if (!assets.contains(e.target)) return;
      setItems(cards());
      if (e.type === 'formset:added') setActive(e.target);
    };
    const removed = () => setItems(cards());
    const reveal = (e) => {
      const node = e.detail.closest('.inline-related');
      if (node && assets.contains(node)) setActive(node);
    };
    assets.addEventListener('formset:added', update);
    document.addEventListener('formset:removed', removed);
    form.addEventListener('studio:reveal', reveal);
    return () => {
      assets.removeEventListener('formset:added', update);
      document.removeEventListener('formset:removed', removed);
      form.removeEventListener('studio:reveal', reveal);
    };
  }, []);
  const selected = items.includes(active)
    ? active
    : items.find((row) => row.querySelector('.errorlist')) || items[0];
  useLayoutEffect(() => {
    for (const row of items) row.hidden = row !== selected;
    return () => {
      for (const row of items) row.hidden = false;
    };
  }, [items, selected]);
  if (!assets) return null;
  return (
    <section className="st-section st-inline">
      <h3>
        {groups.has('page_assets') ? 'Page' : 'Article'} media{' '}
        <span className="st-count">{items.length}</span>
      </h3>
      <p className="st-help">
        Choose a file to adjust how it appears here. Use Media in Write to copy
        references or insert files.
      </p>
      <div className="st-attachments">
        {items.map((row, index) => {
          const select = row.querySelector('select[name$="-asset"]');
          const image = row.querySelector('.mk-ap-img-thumb');
          const title = select?.value
            ? select.selectedOptions[0]?.text
            : 'New attachment';
          return (
            <button
              type="button"
              key={row.id}
              aria-pressed={row === selected}
              onClick={() => setActive(row)}
            >
              {image && (
                <img
                  alt=""
                  src={image.src}
                />
              )}
              <span>
                {index + 1}. {title}
              </span>
              <ChevronRight size={13} />
            </button>
          );
        })}
      </div>
      <Native node={assets} />
    </section>
  );
}

// Keep Django's JSON fields as the canonical inputs. Complex CSL records and
// server-side errors stay in raw mode so editing never drops unknown metadata.
document.addEventListener('DOMContentLoaded', () => {
  const form = document.querySelector('#source_form');
  if (!form) return;
  const node = (tag, text) => {
    const el = document.createElement(tag);
    if (text) el.textContent = text;
    return el;
  };
  function action(label, click) {
    const button = node('button', label);
    button.type = 'button';
    button.className = 'desk-button';
    button.onclick = click;
    return button;
  }
  function field(label, value) {
    const input = node('input');
    input.type = 'text';
    input.setAttribute('aria-label', label);
    input.placeholder = label;
    input.value = value ?? '';
    return input;
  }
  function names(box, people, update) {
    if (people == null) people = [];
    if (
      !Array.isArray(people) ||
      people.some(
        (person) =>
          !person ||
          typeof person !== 'object' ||
          Array.isArray(person) ||
          Object.keys(person).some(
            (k) =>
              !('literal' in person ? ['literal'] : ['given', 'family']).includes(k) ||
              typeof person[k] !== 'string',
          ),
      )
    )
      return false;
    const rows = node('div');
    const removed = [];
    const undo = action('Undo removal', () => {
      const { row, index } = removed.pop();
      rows.insertBefore(row, rows.children[index] || null);
      undo.hidden = !removed.length;
      sync();
      row.firstChild.focus();
    });
    undo.hidden = true;
    const add = (person = {}) => {
      const row = node('div');
      row.className = 'desk-person';
      const keys = 'literal' in person ? ['literal'] : ['given', 'family'];
      for (const k of keys) {
        const input = field(
          { given: 'Given names', family: 'Family name', literal: 'Organization' }[k],
          person[k],
        );
        input.dataset.key = k;
        row.append(input);
      }
      row.append(
        action('Move up', () => {
          const prev = row.previousElementSibling;
          if (prev) {
            rows.insertBefore(row, prev);
            sync();
            row.firstChild.focus();
          }
        }),
        action('Move down', () => {
          const next = row.nextElementSibling;
          if (next) {
            rows.insertBefore(next, row);
            sync();
            row.firstChild.focus();
          }
        }),
        action('Remove', () => {
          removed.push({ row, index: Array.from(rows.children).indexOf(row) });
          undo.hidden = false;
          row.remove();
          sync();
        }),
      );
      rows.append(row);
      return row;
    };
    function sync() {
      const result = [];
      for (const row of rows.children) {
        const entry = {};
        for (const input of row.querySelectorAll('input')) {
          if (input.value.trim()) entry[input.dataset.key] = input.value.trim();
        }
        if (Object.keys(entry).length) result.push(entry);
      }
      update(result);
    }
    rows.oninput = sync;
    for (const person of people) add(person);
    box.append(
      rows,
      action('+ Person', () => add().firstChild.focus()),
      action('+ Organization', () => add({ literal: '' }).firstChild.focus()),
      undo,
    );
    return true;
  }
  function dateParts(box, value, update) {
    const parts = value?.['date-parts'];
    if (
      value !== null &&
      (!Array.isArray(parts) ||
        Object.keys(value).length !== 1 ||
        parts.length !== 1 ||
        !Array.isArray(parts[0]) ||
        !parts[0].length ||
        parts[0].length > 3 ||
        !parts[0].every(Number.isInteger))
    )
      return false;
    const fields = ['Year', 'Month', 'Day'].map((name, i) =>
      field(name, parts?.[0][i]),
    );
    const row = node('div');
    row.className = 'desk-person';
    const error = node('span');
    error.className = 'errornote';
    error.hidden = true;
    for (const input of fields) input.inputMode = 'numeric';
    row.append(...fields);
    box.append(
      row,
      node('p', 'Year alone is fine. Add a month and day when known.'),
      error,
    );
    row.oninput = () => {
      const values = fields.map((f) => f.value.trim());
      while (values.length && !values.at(-1)) values.pop();
      const [year, month, day] = values.map(Number);
      const valid =
        !values.length ||
        (values.every((x) => /^\d+$/.test(x)) &&
          year > 0 &&
          year <= 9999 &&
          (!month ? values.length === 1 : month <= 12) &&
          (values.length < 3 ||
            (day > 0 && day <= new Date(Date.UTC(year, month, 0)).getUTCDate())));
      error.hidden = valid;
      error.textContent = valid ? '' : 'Enter a valid date, starting with the year.';
      if (valid) update(values.length ? { 'date-parts': [values.map(Number)] } : null);
    };
    return true;
  }
  for (const key of [
    'authors',
    'editors',
    'translators',
    'issued_date',
    'accessed_date',
  ]) {
    const raw = form.querySelector('#id_' + key);
    if (!raw || raw.closest('.errors')) continue;
    const box = node('div');
    box.className = 'desk-csl';
    function render() {
      box.replaceChildren();
      const update = (value) => {
        raw.value = JSON.stringify(value);
        raw.dispatchEvent(new Event('input', { bubbles: true }));
      };
      const builder = key.endsWith('_date') ? dateParts : names;
      try {
        return builder(box, JSON.parse(raw.value || 'null'), update);
      } catch {
        return false;
      }
    }
    if (!render()) continue;
    const toggle = action('Edit CSL JSON', () => {
      if (!raw.hidden && !render()) {
        raw.focus();
        toggle.textContent = 'Custom CSL · keep editing JSON';
        return;
      }
      if (box.querySelector('.errornote:not([hidden])')) return;
      raw.hidden = !raw.hidden;
      box.hidden = !raw.hidden;
      toggle.textContent = raw.hidden ? 'Edit CSL JSON' : 'Use fields';
      if (!raw.hidden) raw.focus();
    });
    const group = node('div');
    group.className = 'desk-source-fields';
    raw.before(group);
    group.append(box, toggle, raw);
    raw.hidden = true;
    raw.addEventListener('research:refresh', () => {
      raw.hidden = render();
      box.hidden = !raw.hidden;
      toggle.textContent = raw.hidden
        ? 'Edit CSL JSON'
        : 'Custom CSL · keep editing JSON';
    });
    const label = form.querySelector('label[for="' + raw.id + '"]');
    if (label)
      label.onclick = () => {
        if (raw.hidden) box.querySelector('input,button')?.focus();
      };
  }
  form.addEventListener('submit', (event) => {
    const error = form.querySelector('.desk-csl .errornote:not([hidden])');
    if (!error) return;
    event.preventDefault();
    for (let node = error.parentElement; node; node = node.parentElement)
      if (node.tagName === 'DETAILS') node.open = true;
    form.dispatchEvent(new CustomEvent('studio:reveal', { detail: error }));
    error.scrollIntoView({ block: 'center' });
    error.parentElement.querySelector('input').focus();
  });
});

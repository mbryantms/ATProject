// The complete reference is readable without scripting, including in Studio's preview.
for (const catalog of document.querySelectorAll('#markdownBody [data-icon-catalog]')) {
  const controls = catalog.querySelector('.icon-controls');
  const search = controls?.querySelector('input');
  const filter = controls?.querySelector('select');
  const status = controls?.querySelector('output');
  if (!search || !filter || !status) continue;
  const entries = Array.from(catalog.querySelectorAll('.icon-entry > code'), (code) => {
    const row = code.parentElement;
    const text = row.textContent.toLowerCase();
    const name = code.textContent;
    const attribute = '{link-icon="' + name + '"}';
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = name;
    button.title = 'Copy ' + attribute;
    button.setAttribute('aria-label', 'Copy Markdown for ' + name);
    button.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(attribute);
        status.textContent = 'Copied ' + attribute;
      } catch {
        window.prompt('Copy this Markdown attribute', attribute);
      }
    });
    code.replaceWith(button);
    return { row, text };
  });
  function update() {
    const terms = search.value.trim().toLowerCase().split(/\s+/);
    let count = 0;
    for (const { row, text } of entries) {
      row.hidden =
        (filter.value && filter.value !== row.dataset.kind) ||
        !terms.every((term) => text.includes(term));
      if (!row.hidden) count++;
    }
    status.textContent = count
      ? count + ' of ' + entries.length + ' icons'
      : 'No matches. Try a domain or extension.';
  }
  search.addEventListener('input', update);
  filter.addEventListener('change', update);
  controls.hidden = false;
  update();
}

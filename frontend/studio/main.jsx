import './index';
import { mountResearch } from './research';
import { enhanceChoices } from './choices';
import { mountShell } from './shell';
import { mountRecord } from './records';
import { mountLists } from './lists';

document.body.classList.add('studio-shell');
mountShell();
// An existing file can have a separate Clear checkbox. Name the actual
// chooser from its Django legend even when there are multiple controls.
for (const file of document.querySelectorAll('fieldset input[type=file]')) {
  const legend = file.closest('fieldset').querySelector(':scope > legend');
  if (file.id && legend && !file.labels?.length) {
    legend.id ||= file.id + '_legend';
    file.setAttribute('aria-labelledby', legend.id);
  }
}
for (const link of document.querySelectorAll(
  ':is(#post_form,#source_form,#asset_form) .deletelink',
)) {
  link.textContent = 'Move to trash';
}
// Django builds dual lists for asset tags, groups and permissions on load.
function enhanceSelectors() {
  for (const icon of document.querySelectorAll(
    '.selector .search-label-icon[aria-label]',
  )) {
    const input = icon.closest('label')?.control;
    if (!input) continue;
    input.setAttribute('aria-label', icon.getAttribute('aria-label'));
    icon.removeAttribute('aria-label');
    icon.setAttribute('aria-hidden', 'true');
  }
  for (const footer of document.querySelectorAll('.selector div.list-footer-display')) {
    footer.setAttribute('role', 'button');
    footer.tabIndex = 0;
    footer.addEventListener('keydown', (event) => {
      if (event.key !== 'Enter' && event.key !== ' ') return;
      event.preventDefault();
      footer.click();
      footer.closest('.selector-chosen').querySelector('input')?.focus();
    });
  }
}
if (document.readyState === 'complete') enhanceSelectors();
else
  window.addEventListener('load', () => requestAnimationFrame(enhanceSelectors), {
    once: true,
  });

// Preserve table semantics and formset IDs. A compact display uses the same
// headers as visible field labels, including when Django adds a new row.
function labelRows(root) {
  for (const row of root.querySelectorAll('.tabular tbody tr.form-row')) {
    const columns = row.closest('table').querySelectorAll('thead th');
    for (const cell of row.cells) {
      const header = columns[cell.cellIndex];
      if (!header || cell.matches('.original,.hidden')) continue;
      const title =
        header.textContent.trim() ||
        (cell.classList.contains('delete') ? 'Remove' : '');
      cell.dataset.column = title;
      const control = cell.querySelector('input:not([type=hidden]),select,textarea');
      if (
        control &&
        title &&
        !control.labels?.length &&
        !control.hasAttribute('aria-label')
      )
        control.setAttribute('aria-label', title);
    }
  }
}
labelRows(document);
document.addEventListener('formset:added', (event) =>
  labelRows(event.target.closest('.inline-group') || document),
);
mountLists();
for (const form of document.querySelectorAll(
  '#cleanup-form,#upload-form,.desk-compare,form:has([name="action"][value="bulk_edit_assets"])',
))
  enhanceChoices(form);
const form = document.querySelector(
  'body.change-form #content-main > form[id$="_form"]',
);
if (
  form &&
  !document.body.classList.contains('popup') &&
  !['post_form', 'page_form'].includes(form.id) &&
  new URLSearchParams(location.search).get('studio') !== '0'
)
  mountRecord(form);
mountResearch();

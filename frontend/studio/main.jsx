import './index';
import { mountResearch } from './research';
import { enhanceChoices } from './choices';
import { mountShell } from './shell';
import { mountRecord } from './records';
import { mountLists } from './lists';

document.body.classList.add('studio-shell');
mountShell();
// Preserve table semantics and formset IDs. A compact display uses the same
// headers as visible field labels, including when Django adds a new row.
function labelRows(root) {
  for (const row of root.querySelectorAll('.tabular tbody tr.form-row')) {
    const columns = row.closest('table').querySelectorAll('thead th');
    for (const cell of row.cells) {
      const header = columns[cell.cellIndex];
      if (!header || cell.matches('.original,.hidden')) continue;
      const title = header.textContent.trim();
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

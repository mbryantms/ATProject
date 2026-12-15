import { useLayoutEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { flushSync } from 'react-dom';
import { Save, Ellipsis, Info } from 'lucide-react';
import { Button } from './ui/button';
import { Tabs, TabsList, TabsTrigger, TabsContent } from './ui/tabs';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from './ui/dropdown-menu';
import { Native } from './controls';
import { enhanceChoices } from './choices';

// Named sections may be absent for read-only roles. Keep unrecognized sections
// accessible in their original order, including fields from third-party admins.
const plans = {
  source: [
    [
      'Source',
      'Verify the source before saving. Use an identifier to review missing details.',
      'Identity',
      'Identifiers',
      'Authors & Editors',
    ],
    [
      'Publication',
      'Enter the publication date as precisely as the source supports.',
      'Publication Details',
      'Dates',
      'Content',
    ],
    ['Files', '', 'files-group'],
    [
      'Usage',
      'Review where this source appears and when its link was last checked.',
      'Citations',
      'URL Health',
      'mk-source-tools',
    ],
    [
      'Data',
      'Review imported metadata and the generated citation record.',
      'Zotero',
      'System',
    ],
  ],
  asset: [
    ['Media', '', 'Asset', 'Accessibility & description', 'Image settings'],
    [
      'Organize',
      'Group this file and record its creator, source and license.',
      'Organization',
      'Attribution & licensing',
    ],
    [
      'Usage',
      'Copy an embed or check where an edit will appear.',
      'Markdown reference',
      'Usage & Analytics',
      'post_usages-group',
      'page_usages-group',
    ],
    [
      'Processing',
      'Review generated files, metadata and duplicate warnings.',
      'Processing & renditions',
      'renditions-group',
      'Duplicates',
      'File metadata',
      'metadata-group',
    ],
    [
      'Access',
      'Media URLs are public. Use Sources for private research files.',
      'Embedding',
      'System',
    ],
  ],
  sitesettings: [
    [
      'General',
      'These defaults affect the entire site. Review scheduling before enabling it.',
      'Behavior',
      'SEO & Social',
    ],
    [
      'Reading',
      'Choose default citation and typography settings. Individual articles can override them.',
      'Bibliography',
      'Typography',
    ],
    [
      'Integrations',
      'Check the library ID and type before importing. Leave the key blank to keep it. Review conflicting edits in Zotero review.',
      'Zotero Integration',
    ],
  ],
  tag: [
    [
      'Topic',
      'Use the parent to place a topic in the hierarchy.',
      'Basic Information',
      'Hierarchy',
      'Content',
    ],
    [
      'Display',
      'Set how readers find and recognize this topic.',
      'Visual Styling',
      'State & Ranking',
    ],
    [
      'Aliases',
      'Group alternate names with the same topic.',
      'aliases-group',
      'Metadata',
    ],
  ],
  user: [
    [
      'Account',
      'Manage the sign-in name, password and contact information.',
      'General',
      'Personal info',
    ],
    [
      'Access',
      'Review staff status, group membership and individual permissions together.',
      'Permissions',
    ],
    [
      'Activity',
      'Check when the account was created and last used.',
      'Important dates',
    ],
  ],
  periodictask: [
    ['Task', 'Check the registered task and its enabled state.', 'General'],
    ['Schedule', 'Choose one schedule and check its time zone.', 'Schedule'],
    [
      'Execution',
      'Review parameters before enabling a recurring job.',
      'Arguments',
      'Execution Options',
    ],
  ],
  assetmetadata: [
    ['File', '', 'Asset', 'Camera & Photo Metadata', 'Location (GPS)'],
    [
      'Properties',
      '',
      'Audio Metadata',
      'Document Metadata',
      'Color Information',
      'Image Quality',
    ],
    ['Record', '', 'Extended Metadata', 'Timestamps'],
  ],
};
const help = {
  series: 'Group articles that readers should follow in sequence.',
  category: 'Choose a clear name and a stable address for this collection.',
  tagalias: 'Map an alternate spelling to the existing tag.',
  group: 'Members inherit the permissions you select here.',
  assetcollection:
    'Group files for staff use. Collections have no public page. Direct asset URLs still work.',
  assetfolder: 'Choose a parent folder to organize related media.',
  taskresult: 'Review the task parameters and result when investigating a failed job.',
};
function arrange(name, nodes) {
  const remaining = new Set(nodes);
  const parts = [];
  for (const [title, hint, ...keys] of plans[name] || []) {
    const entries = keys.flatMap((k) =>
      nodes.filter((node) => node.key === k && remaining.delete(node)),
    );
    if (entries.length) parts.push({ title, hint, entries });
  }
  if (!parts.length && remaining.size <= 3) {
    return [{ title: 'Details', hint: help[name], entries: [...remaining] }];
  }
  for (const entry of remaining) {
    const title = entry.key === 'General' ? 'Details' : entry.title;
    const match = parts.find((p) => p.title === title);
    if (match) match.entries.push(entry);
    else parts.push({ title, hint: parts.length ? '' : help[name], entries: [entry] });
  }
  return parts;
}
function Record({ form, parts, buttons }) {
  const initial = parts.findIndex((p) =>
    p.entries.some((e) => e.node.querySelector('.errors,.errorlist')),
  );
  const [tab, setTab] = useState(String(Math.max(initial, 0)));
  const [dirty, mark] = useState(false);
  useLayoutEffect(() => {
    const reveal = (target) => {
      const panel = target.closest('[data-slot=tabs-content]');
      if (panel) flushSync(() => setTab(panel.dataset.index));
      for (let node = target; node; node = node.parentElement)
        if (node.tagName === 'DETAILS') node.open = true;
    };
    const onReveal = (e) => reveal(e.detail);
    let changed = false;
    let submission;
    const edit = (e) => {
      if (e.target.closest?.('.selector,[role=dialog]')) return;
      if (
        e.target.name ||
        e.target.closest?.('.desk-csl,.inline-group') ||
        e.type.startsWith('formset:')
      ) {
        submission = null;
        changed = true;
        mark(true);
      }
    };
    // Highlighting an option fires change but doesn't edit membership.
    // Moving items (including Choose all and popup additions) rebuilds
    // Django's chosen list without firing change. Include filtered-out values.
    const watchChosen = () => {
      for (const field of form.querySelectorAll('.selector-chosen select')) {
        const members = () =>
          JSON.stringify(
            (window.SelectBox?.cache[field.id] ?? Array.from(field.options))
              .map((item) => item.value)
              .sort(),
          );
        const initial = members();
        const observer = new MutationObserver(() => {
          if (members() === initial) return;
          submission = null;
          changed = true;
          mark(true);
          observer.disconnect();
        });
        observer.observe(field, { childList: true });
        observers.push(observer);
      }
    };
    const observers = [];
    if (document.readyState === 'complete') watchChosen();
    else window.addEventListener('load', watchChosen, { once: true });
    const guard = (event) => {
      if (!changed || (submission && !submission.defaultPrevented)) return;
      event.preventDefault();
      event.returnValue = true;
    };
    const submitting = (event) => {
      submission = event;
    };
    const formsetEdit = (event) => {
      const prefix = event.detail?.formsetName;
      if (prefix && form.elements.namedItem(prefix + '-TOTAL_FORMS')) edit(event);
    };
    window.addEventListener('beforeunload', guard);
    form.addEventListener('submit', submitting);
    document.addEventListener('formset:added', formsetEdit);
    document.addEventListener('formset:removed', formsetEdit);
    // Django's related-object popups can signal a selection through jQuery only.
    const jq = window.django?.jQuery(form);
    // Select2 and Django also emit change during startup for initial values.
    const initialSelections = new Map(
      Array.from(form.querySelectorAll('select'), (field) => [
        field,
        JSON.stringify(Array.from(field.selectedOptions, (o) => o.value)),
      ]),
    );
    jq?.on('change.studioDirty', 'select', (event) => {
      const field = event.target;
      if (field.closest('.empty-form,.selector')) return;
      if (
        JSON.stringify(Array.from(field.selectedOptions, (o) => o.value)) !==
        initialSelections.get(field)
      )
        edit(event);
    });
    form.addEventListener('studio:reveal', onReveal);
    form.addEventListener('change', edit);
    form.addEventListener('input', edit);
    const first = form.querySelector('.errorlist,.errors');
    if (
      !first &&
      document.querySelector('#django-admin-form-add-constants')?.dataset.modelName
    )
      requestAnimationFrame(() => {
        const focus = document.activeElement;
        if (focus === document.body || focus.closest('.su-record-top')) {
          const panel = form.querySelector('[data-index]:not([hidden])');
          panel
            ?.querySelector(
              'input:not([disabled],[type=hidden],[hidden]),textarea:not([hidden]),[role=combobox]',
            )
            ?.focus({ preventScroll: true });
        }
      });
    if (first)
      requestAnimationFrame(() => {
        reveal(first);
        first.scrollIntoView({ block: 'center' });
        const row = first.closest('.form-row,td,.inline-related');
        row
          ?.querySelector(
            '[aria-invalid=true]:not([hidden]),input:not([type=hidden],[hidden]),textarea:not([hidden]),[role=combobox]',
          )
          ?.focus({ preventScroll: true });
      });
    return () => {
      window.removeEventListener('load', watchChosen);
      for (const observer of observers) observer.disconnect();
      window.removeEventListener('beforeunload', guard);
      form.removeEventListener('submit', submitting);
      document.removeEventListener('formset:added', formsetEdit);
      document.removeEventListener('formset:removed', formsetEdit);
      jq?.off('.studioDirty');
      form.removeEventListener('studio:reveal', onReveal);
      form.removeEventListener('change', edit);
      form.removeEventListener('input', edit);
    };
  }, [form]);
  const primary =
    buttons.find((b) => b.name === '_save') ||
    buttons.find((b) => b.classList.contains('closelink'));
  const more = buttons.filter((b) => b !== primary);
  return (
    <Tabs
      value={tab}
      onValueChange={setTab}
    >
      <div className="su-record-top">
        {parts.length > 1 && (
          <TabsList
            variant="line"
            aria-label="Record sections"
          >
            {parts.map((part, i) => (
              <TabsTrigger
                key={i}
                value={String(i)}
              >
                {part.title}
              </TabsTrigger>
            ))}
          </TabsList>
        )}
        <div className="su-record-actions">
          {dirty && <span role="status">Unsaved edits</span>}
          {primary && (
            <Button
              type="button"
              onClick={() => primary.click()}
            >
              {primary.name === '_save' && <Save />}
              {primary.value || primary.textContent}
            </Button>
          )}
          {more.length > 0 && (
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  type="button"
                  variant="outline"
                  aria-label="More actions"
                >
                  <Ellipsis />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                {more.map((b, i) => (
                  <DropdownMenuItem
                    key={i}
                    onSelect={() => b.click()}
                  >
                    {b.value || b.textContent}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
          )}
        </div>
      </div>
      {parts.map(({ entries, hint }, i) => (
        <TabsContent
          key={i}
          value={String(i)}
          forceMount
          hidden={tab !== String(i)}
          data-index={i}
        >
          {hint && (
            <div className="su-hint">
              <Info />
              {hint}
            </div>
          )}
          <div className="su-sections">
            {entries.map(({ node, key }, j) => (
              <Native
                key={j}
                node={node}
                className={
                  node.classList.contains('inline-group') || key === 'mk-source-tools'
                    ? 'su-wide'
                    : 'su-section'
                }
              />
            ))}
          </div>
        </TabsContent>
      ))}
    </Tabs>
  );
}
export function mountRecord(form) {
  const nodes = [
    ...form.querySelectorAll(
      ':scope > div > fieldset.module,:scope > div > .inline-group,:scope > div > .mk-source-tools',
    ),
  ];
  if (!nodes.length) return;
  const parts = arrange(
    form.id.slice(0, -5),
    nodes.map((node) => {
      const title = node.querySelector('h2')?.textContent.trim() || 'General';
      return {
        node,
        title,
        key: node.id || (node.matches('.mk-source-tools') ? 'mk-source-tools' : title),
      };
    }),
  );
  const submit = form.querySelector(':scope > div > .submit-row:not(.mk-source-tools)');
  const buttons = Array.from(
    submit?.querySelectorAll('input[type=submit],a,button') || [],
  );
  const tools = document.querySelector('#content > .titles-and-tools > .object-tools');
  if (tools) buttons.push(...tools.querySelectorAll('a'));
  const host = document.createElement('div');
  host.className = 'su-tabs su-record';
  nodes[0].before(host);
  const root = createRoot(host);
  flushSync(() =>
    root.render(
      <Record
        form={form}
        parts={parts}
        buttons={buttons}
      />,
    ),
  );
  if (!host.querySelector('.su-record-top')) return;
  tools?.classList.add('su-preserved');
  document.body.classList.add('su-editing');
  submit?.classList.add('su-preserved');
  for (const node of nodes) {
    const details = node.querySelector(
      ':scope > details,:scope > fieldset > details,:scope > .tabular > fieldset > details',
    );
    if (details)
      details.open =
        (node.id !== 'metadata-group' &&
          !['File metadata', 'Duplicates'].includes(
            node.querySelector('h2')?.textContent.trim(),
          )) ||
        !!node.querySelector('.errors,.errorlist');
    if (node.id === 'metadata-group') {
      // Preserve Django's row and validation machinery. Collapse just its technical sections.
      for (const group of node.querySelectorAll(
        '.inline-related > fieldset:not(:has(details))',
      )) {
        const title = group.querySelector('h4');
        if (!title) continue;
        const disclosure = document.createElement('details');
        const summary = document.createElement('summary');
        group.prepend(disclosure);
        disclosure.append(summary);
        summary.append(title);
        for (const child of Array.from(group.children))
          if (child !== disclosure) disclosure.append(child);
        disclosure.open = !!group.querySelector('.errors,.errorlist');
      }
    }
    if (node.matches('fieldset')) enhanceChoices(node);
  }
}

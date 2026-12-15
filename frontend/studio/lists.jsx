import { useState } from 'react';
import { createRoot } from 'react-dom/client';
import { ListFilter, ChevronDown, Check } from 'lucide-react';
import { Button } from './ui/button';
import { Popover, PopoverTrigger, PopoverContent } from './ui/popover';
import {
  Command,
  CommandInput,
  CommandList,
  CommandItem,
  CommandEmpty,
} from './ui/command';
import { enhanceChoices } from './choices';

function Filter({ title, links }) {
  const [open, setOpen] = useState(false);
  const selected = links.find((a) => a.parentElement.classList.contains('selected'));
  const label = selected && selected !== links[0] ? selected.textContent : null;
  return (
    <Popover
      open={open}
      onOpenChange={setOpen}
    >
      <PopoverTrigger asChild>
        <Button
          className="su-filter"
          data-active={!!label}
          variant="outline"
        >
          <span>
            {title}
            {label && ' · ' + label}
          </span>
          <ChevronDown />
        </Button>
      </PopoverTrigger>
      <PopoverContent
        className="su-palette su-filter-options"
        align="start"
        collisionPadding={10}
      >
        <Command label={title}>
          <CommandInput placeholder={'Filter ' + title.toLowerCase() + '…'} />
          <CommandList>
            <CommandEmpty>No matching choices</CommandEmpty>
            {links.map((a, i) => (
              <CommandItem
                key={i}
                value={i + ' ' + a.textContent}
                onSelect={() => {
                  setOpen(false);
                  a.click();
                }}
              >
                {a.textContent}
                {a === selected && <Check />}
              </CommandItem>
            ))}
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  );
}
function Filters({ items }) {
  const [expanded, setExpanded] = useState(false);
  const active = items.filter((item) =>
    item.links.slice(1).some((a) => a.parentElement.classList.contains('selected')),
  );
  const priority = items.filter((item) =>
    ['status', 'visibility', 'source type', 'asset type'].includes(
      item.title.toLowerCase(),
    ),
  );
  const visible = new Set([
    ...active,
    ...(priority.length ? priority : items.slice(0, 2)),
  ]);
  const shown =
    expanded || items.length <= 4 ? items : items.filter((item) => visible.has(item));
  return (
    <>
      {items.length > 4 ? (
        <Button
          variant="outline"
          aria-expanded={expanded}
          onClick={() => setExpanded(!expanded)}
        >
          <ListFilter />
          Filters{active.length ? ' · ' + active.length : ''}
          <ChevronDown />
        </Button>
      ) : (
        <ListFilter aria-label="Filters" />
      )}
      {shown.map((item) => (
        <Filter
          key={item.title}
          {...item}
        />
      ))}
    </>
  );
}
export function mountLists() {
  const list = document.getElementById('changelist');
  if (!list) return;
  // Use Django's column labels even after sorting and on translated pages.
  const table = list.querySelector('#result_list');
  if (table?.tHead && !table.querySelector('.errorlist, .errornote')) {
    const headers = Array.from(table.tHead.rows[0].cells, (cell) =>
      cell.querySelector('.text')?.textContent.trim(),
    );
    for (const row of table.tBodies[0].rows) {
      for (const cell of row.cells) {
        if (headers[cell.cellIndex]) cell.dataset.column = headers[cell.cellIndex];
      }
    }
    table.classList.add(
      table.querySelector('.column-report_asset') ? 'su-media-report' : 'su-records',
    );
  }
  const search = list.querySelector('#searchbar');
  if (search)
    search.placeholder =
      'Search ' +
      (
        document.querySelector('.breadcrumbs li:last-child')?.textContent.trim() ||
        'records'
      ).toLowerCase() +
      '…';
  for (const actions of list.querySelectorAll('.actions')) enhanceChoices(actions);
  const filters = list.querySelector('#changelist-filter');
  if (!filters) return;
  const groups = [...filters.querySelectorAll(':scope > details[data-filter-title]')];
  if (
    !groups.length ||
    groups.some(
      (g) => g.querySelector('input,select,button,form') || !g.querySelector('li a'),
    )
  )
    return;
  const host = document.createElement('div');
  host.className = 'su-filters';
  const items = groups.map((g) => ({
    title: g.dataset.filterTitle
      .replace(/^is /i, '')
      .replace(/^./, (c) => c.toUpperCase()),
    links: [...g.querySelectorAll('li a')],
  }));
  const panel = list.querySelector('#changelist-form').parentElement;
  panel.insertBefore(
    host,
    panel.querySelector('#toolbar')?.nextSibling || panel.firstChild,
  );
  const extra = filters.querySelector('#changelist-filter-extra-actions');
  if (extra) host.after(extra);
  createRoot(host).render(<Filters items={items} />);
  filters.hidden = true;
  list.classList.add('su-list');
}

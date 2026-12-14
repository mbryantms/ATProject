import { useEffect, useState } from 'react';
import { Check, ChevronDown, Ellipsis, Plus } from 'lucide-react';
import { Button } from './ui/button';
import { Popover, PopoverContent, PopoverTrigger } from './ui/popover';
import { Command, CommandInput, CommandList, CommandItem } from './ui/command';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuTrigger,
  DropdownMenuItem,
} from './ui/dropdown-menu';

// Django supplies permission-filtered URLs and still handles the related-object
// popup callbacks. Keep one authoritative <select> for serialization and recovery.
export function Related({ control, caption, attrs }) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [result, setResult] = useState({});
  const [page, setPage] = useState(1);
  const [message, setMessage] = useState('');
  const selected = Array.from(control.selectedOptions).filter((o) => o.value);
  const ids = new Set(selected.map((o) => o.value));
  const links = Array.from(
    control.parentElement.querySelectorAll('a.related-widget-wrapper-link'),
  );
  const add = links.find((a) => a.classList.contains('add-related'));
  const options = links.filter((a) => a !== add);
  const label = selected.map((o) => o.text).join(', ');
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      setMessage('Searching…');
      const data = control.dataset;
      const params = new URLSearchParams({
        app_label: data.appLabel,
        model_name: data.modelName,
        field_name: data.fieldName,
        term: query,
        page,
      });
      try {
        const response = await fetch(
          control.getAttribute('data-ajax--url') + '?' + params,
          { signal: controller.signal, credentials: 'same-origin' },
        );
        if (!response.ok) throw new Error();
        const json = await response.json();
        if (controller.signal.aborted) return;
        setResult((last) => ({
          items: [...(page === 1 ? [] : last.items), ...json.results],
          more: json.pagination?.more,
        }));
        setMessage(json.results.length ? '' : 'No matches');
      } catch {
        if (!controller.signal.aborted)
          setMessage('Could not load choices. Try again.');
      }
    }, 150);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [control, open, query, page]);
  function pick(item) {
    let option = Array.from(control.options).find((o) => o.value === String(item.id));
    if (!option) {
      option = new Option(item.text, item.id);
      control.add(option);
    }
    if (control.multiple) option.selected = !option.selected;
    else {
      control.value = String(item.id);
      setOpen(false);
    }
    control.dispatchEvent(new Event('change', { bubbles: true }));
  }
  const items = new Map();
  if (!query)
    for (const option of selected)
      items.set(option.value, { id: option.value, text: option.text });
  for (const item of result.items || []) items.set(String(item.id), item);
  return (
    <div className="st-related">
      <Popover
        open={open}
        onOpenChange={(value) => {
          setOpen(value);
          setQuery('');
          setPage(1);
          setResult({});
        }}
      >
        <PopoverTrigger asChild>
          <button
            type="button"
            role="combobox"
            className="st-picker"
            {...attrs}
            aria-expanded={open}
          >
            <span title={label}>{label || 'Select ' + caption.toLowerCase()}</span>
            <ChevronDown />
          </button>
        </PopoverTrigger>
        <PopoverContent
          align="start"
          className="st-results"
          aria-label={caption}
        >
          <Command
            shouldFilter={false}
            label={caption}
          >
            <CommandInput
              placeholder={'Search ' + caption.toLowerCase()}
              value={query}
              onValueChange={(q) => {
                setResult({});
                setQuery(q);
                setPage(1);
              }}
            />
            <CommandList>
              {!control.multiple && !control.required && label && (
                <CommandItem
                  value="clear"
                  onSelect={() => pick({ id: '', text: 'None' })}
                >
                  Clear selection
                </CommandItem>
              )}
              {Array.from(items.values(), (item) => (
                <CommandItem
                  key={item.id}
                  value={'id-' + item.id}
                  onSelect={() => pick(item)}
                >
                  {item.text}
                  {ids.has(String(item.id)) && <Check />}
                </CommandItem>
              ))}
              {message && <div role="status">{message}</div>}
              {result.more && !message && (
                <CommandItem
                  value="more"
                  onSelect={() => setPage((n) => n + 1)}
                >
                  Load more
                </CommandItem>
              )}
            </CommandList>
          </Command>
        </PopoverContent>
      </Popover>
      {add && (
        <Button
          type="button"
          variant="outline"
          size="icon-sm"
          title={add.title}
          aria-label={add.title}
          onClick={() => add.click()}
        >
          <Plus />
        </Button>
      )}
      {options.length > 0 && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              type="button"
              variant="outline"
              size="icon-sm"
              disabled={!label}
              aria-label={caption + ' actions'}
            >
              <Ellipsis />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            {options.map((link) => (
              <DropdownMenuItem
                key={link.id}
                onSelect={() => link.click()}
              >
                {link.title}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
    </div>
  );
}

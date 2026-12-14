import { useState, useLayoutEffect } from 'react';
import { createRoot } from 'react-dom/client';
import {
  Select,
  SelectTrigger,
  SelectValue,
  SelectContent,
  SelectItem,
} from './ui/select';
import { Switch } from './ui/switch';
import { Related } from './related';

// Keep the submitted control and its Django listeners, including popup callbacks.
function Choice({ field, caption }) {
  const [, refresh] = useState(0);
  const toggle = field.type === 'checkbox';
  const related = field.matches('.admin-autocomplete,.studio-autocomplete');
  const id = field.id ? 'studio-' + field.id.replace(/^id_/, '') : undefined;
  const attrs = {
    id,
    'aria-label': caption,
    'aria-describedby': field.getAttribute('aria-describedby') || undefined,
    'aria-invalid': field.getAttribute('aria-invalid') || undefined,
    disabled: field.disabled,
  };
  useLayoutEffect(() => {
    const label = field.labels?.[0];
    const old = label?.htmlFor;
    if (id && old) label.htmlFor = id;
    const update = () => refresh((n) => n + 1);
    field.hidden = true;
    if (related) field.classList.replace('admin-autocomplete', 'studio-autocomplete');
    field.addEventListener('change', update);
    const jq = window.django?.jQuery(field);
    jq?.on('change.studioChoice', update);
    const observer = new MutationObserver(update);
    observer.observe(field, {
      childList: true,
      attributes: true,
      attributeFilter: ['disabled', 'selected'],
    });
    return () => {
      observer.disconnect();
      field.removeEventListener('change', update);
      jq?.off('.studioChoice');
      if (old) label.htmlFor = old;
      field.hidden = false;
      if (related) field.classList.replace('studio-autocomplete', 'admin-autocomplete');
    };
  }, [field]);
  function change(value) {
    if (toggle) field.checked = value;
    else field.value = field.options[Number(value)].value;
    field.dispatchEvent(new Event('change', { bubbles: true }));
  }
  if (related)
    return (
      <Related
        control={field}
        caption={caption}
        attrs={attrs}
      />
    );
  if (toggle)
    return (
      <Switch
        {...attrs}
        checked={field.checked}
        onCheckedChange={change}
      />
    );
  return (
    <Select
      value={field.selectedIndex < 0 ? '' : String(field.selectedIndex)}
      onValueChange={(value) => {
        if (value) change(value);
      }}
    >
      <SelectTrigger {...attrs}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent
        position="popper"
        sideOffset={4}
      >
        {Array.from(field.options, (o, i) => (
          <SelectItem
            key={i}
            value={String(i)}
            disabled={o.disabled || o.parentElement.disabled}
          >
            {field.name === 'action' && !o.value ? 'Select action' : o.text}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
export function enhanceChoices(container) {
  for (const field of container.querySelectorAll('select,input[type=checkbox]')) {
    if (
      field.hidden ||
      (field.closest('label') && field.name !== 'action') ||
      !field.name ||
      field.closest('.inline-group,.hidden,.selector,.su-choice,.readonly') ||
      (field.multiple && !field.matches('.admin-autocomplete')) ||
      field.matches('.select2-hidden-accessible,[data-select2-id],.action-select') ||
      field.querySelector('optgroup') ||
      field.options?.length > 150
    )
      continue;
    const host = document.createElement('div');
    host.className = 'su-choice';
    const caption = (
      field.labels?.[0]?.firstChild?.textContent?.trim() || field.name
    ).replace(/:$/, '');
    if (
      field.matches('.admin-autocomplete') &&
      field.closest('.related-widget-wrapper')
    )
      field.closest('.related-widget-wrapper').before(host);
    else if (field.name === 'action') field.parentElement.before(host);
    else field.before(host);
    createRoot(host).render(
      <Choice
        field={field}
        caption={caption}
      />,
    );
  }
}

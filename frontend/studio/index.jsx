import { Component, useLayoutEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { flushSync } from 'react-dom';
import {
  Ellipsis,
  Eye,
  Save,
  ChevronRight,
  FileText,
  PenLine,
  Library,
  SlidersHorizontal,
  History as Clock,
  PanelRight,
} from 'lucide-react';
import { Tabs, TabsList, TabsTrigger, TabsContent } from './ui/tabs';
import {
  DropdownMenu,
  DropdownMenuTrigger,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
} from './ui/dropdown-menu';
import { Button } from './ui/button';
import {
  Write,
  Details,
  Research,
  Presentation,
  History,
  Inspector,
} from './workspaces';
import { PagePanel, PageReview } from './page';
import { groups, widgets } from './controls';

const root = document.getElementById('studio-root');
const form = root?.closest('form');
const page = form?.id === 'page_form';
const body = page ? 'content' : 'content_markdown';
const actions = form?.querySelector('.desk-actions');
const button = (name) => actions.querySelector('[name="' + name + '"]');
const field = (name) => form.elements.namedItem(name);
const isCopy = actions?.dataset.protected === 'yes';
const original = actions?.dataset.original;
const tabs = page
  ? [
      ['write', 'Write', PenLine],
      ['details', 'Details', FileText],
      ['features', 'Featured', Library],
      ['presentation', 'Media', SlidersHorizontal],
    ]
  : [
      ['write', 'Write', PenLine],
      ['details', 'Details', FileText],
      ['research', 'Research', Library],
      ['presentation', 'Presentation', SlidersHorizontal],
      ['history', 'History', Clock],
    ];
const workspace = () => new URLSearchParams(location.search).get('workspace');
const current = () => tabs.find(([id]) => id === workspace())?.[0] || 'write';
const editor = () => window.__atpMarkdownEditorView;
const extraLinks = Array.from(
  document.querySelectorAll('.object-tools a,.desk-actions .deletelink'),
);
const saveAction = () => button('_continue') || button('_save');
const publicAction = () => button('_apply_post');
function publication() {
  if (page) {
    const active = field('is_active').checked;
    const destination = { 'home-intro': 'the homepage', about: '/about/' }[
      field('slug').value
    ];
    return {
      save: isCopy
        ? 'Save working copy'
        : active && destination
          ? 'Publish page'
          : 'Save page',
      apply: active
        ? destination
          ? 'Publish changes'
          : 'Apply changes'
        : 'Take offline',
      outcome:
        (isCopy ? 'Saving a copy leaves the current page unchanged. ' : '') +
        (active
          ? destination
            ? 'Shown on ' + destination + '.'
            : 'Unconnected page. Choose a placement in Details before activating.'
          : 'The page will be hidden from readers.'),
    };
  }
  const state = field('status').value;
  const audience = {
    public: 'Listed publicly.',
    private: 'Only staff can read it.',
    unlisted: 'Anyone with the link can read it.',
  }[field('visibility').value];
  const save = isCopy
    ? 'Save working copy'
    : {
        draft: 'Save draft',
        scheduled: 'Save schedule',
        published: field('published_at_0').value ? 'Publish' : 'Publish now',
        archived: 'Archive post',
      }[state];
  const apply = {
    draft: 'Take offline',
    scheduled: 'Reschedule',
    published: 'Publish changes',
    archived: 'Archive post',
  }[state];
  const outcome = {
    draft:
      original === 'published'
        ? 'Applying this draft takes the post offline.'
        : 'Drafts are visible only to staff.',
    scheduled:
      (original === 'published'
        ? 'Applying this schedule takes the post offline. '
        : '') +
      (actions.dataset.scheduled === 'yes'
        ? 'Check the publication time. ' + audience
        : 'Automatic publishing is off in Site settings.'),
    published:
      (field('published_at_0').value
        ? 'Publication follows the selected dates. '
        : 'Blank publication time means publish now. ') + audience,
    archived: 'Archived articles are removed from public view.',
  }[state];
  return {
    save,
    apply,
    outcome:
      actions.dataset.trashed === 'yes'
        ? 'This article is in the trash. Restore it before publishing.'
        : (isCopy ? 'Saving a copy leaves the current post unchanged. ' : '') + outcome,
  };
}
function toolbarSubmit(name) {
  const submitter = button(name);
  if (submitter) form.requestSubmit(submitter);
}
function Actions({ save, apply, dirty, go }) {
  return (
    <div className="st-actions">
      <div
        className="st-state"
        role="status"
      >
        <span>
          {isCopy
            ? form.querySelector('.desk-copy')
              ? 'Working copy'
              : 'Published'
            : page
              ? field('is_active').checked
                ? 'Active'
                : 'Inactive'
              : field('status').selectedOptions[0].text}
        </span>
        {dirty
          ? 'Unsaved edits'
          : form.querySelector('.desk-recover-prompt')
            ? 'Recovery available'
            : form.querySelector('.errorlist')
              ? 'Needs review'
              : ''}
      </div>
      <Button
        type="button"
        className="st-review"
        size="sm"
        variant="ghost"
        onClick={() => go(null, page ? 'is_active' : 'status')}
      >
        <PanelRight />
        Review
      </Button>
      <Button
        type="button"
        size="sm"
        variant="outline"
        aria-label="Preview"
        onClick={() => form.querySelector('.markdown-preview-btn').click()}
      >
        <Eye />
        <span>Preview</span>
      </Button>
      <Button
        type="button"
        size="sm"
        onClick={() => form.requestSubmit(saveAction())}
      >
        <Save />
        {save}
      </Button>
      {publicAction() && (
        <Button
          type="button"
          size="sm"
          variant="outline"
          className="st-apply"
          onClick={() => toolbarSubmit('_apply_post')}
        >
          {apply}
        </Button>
      )}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            type="button"
            size="icon-sm"
            variant="outline"
            aria-label="More actions"
          >
            <Ellipsis />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          {publicAction() && (
            <DropdownMenuItem onSelect={() => toolbarSubmit('_apply_post')}>
              {apply}
              <ChevronRight />
            </DropdownMenuItem>
          )}
          {button('_save') && (
            <DropdownMenuItem onSelect={() => toolbarSubmit('_save')}>
              {isCopy ? 'Save copy' : save} and close
            </DropdownMenuItem>
          )}
          {button('_addanother') && (
            <DropdownMenuItem onSelect={() => toolbarSubmit('_addanother')}>
              {isCopy ? 'Save copy' : save} and add another
            </DropdownMenuItem>
          )}
          <DropdownMenuSeparator />
          {tabs.some(([id]) => id === 'history') && field('_editorial_note') && (
            <DropdownMenuItem onSelect={() => go('history', '_editorial_note')}>
              Add revision note
            </DropdownMenuItem>
          )}
          {extraLinks.map((link) => (
            <DropdownMenuItem
              key={link.className}
              onSelect={() => link.click()}
            >
              {link.textContent}
            </DropdownMenuItem>
          ))}
          <DropdownMenuSeparator />
          <DropdownMenuItem asChild>
            <a href={root.dataset.classic}>Classic editor</a>
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
const wordCount = () => field(body).value.match(/\S+/g)?.length || 0;
function App() {
  const [tab, setTab] = useState(current);
  const [fallback, setFallback] = useState(
    Boolean(workspace() && current() !== workspace()),
  );
  const [dirty, setDirty] = useState(
    Boolean(form.querySelector('.desk-stage[data-preview]')),
  );
  const [, refresh] = useState(0);
  const [words, setWords] = useState(wordCount);
  const state = publication();
  function select(id) {
    if (!id) return;
    const valid = tabs.some(([key]) => key === id);
    setFallback(!valid);
    if (!valid) id = 'write';
    setTab(id);
    const url = new URL(location.href);
    if (url.protocol !== 'file:') {
      url.searchParams.set('workspace', id);
      window.history.replaceState(window.history.state, '', url);
    }
    requestAnimationFrame(() => editor()?.requestMeasure());
  }
  function reveal(target) {
    if (!target) return;
    const panel = target.closest('[data-workspace]');
    if (panel) flushSync(() => select(panel.dataset.workspace));
    for (let node = target; node; node = node.parentElement) {
      if (node.tagName === 'DETAILS') node.open = true;
    }
  }
  function switchTab(id) {
    select(id);
    const top = root.querySelector('.st-top');
    if (top.getBoundingClientRect().top <= 0) root.scrollIntoView({ block: 'start' });
  }
  function go(id, name) {
    select(id);
    requestAnimationFrame(() => {
      const control = field(name);
      if (!control) return;
      reveal(control);
      const focus =
        control
          .closest('[data-widget]')
          ?.querySelector('[data-studio-control],.select2-selection') || control;
      focus.scrollIntoView({ block: 'center' });
      focus.focus({ preventScroll: true });
    });
  }
  function write(selector) {
    select('write');
    requestAnimationFrame(() => form.querySelector(selector)?.click());
  }
  useLayoutEffect(() => {
    let ready = false,
      changed = Boolean(form.querySelector('.desk-stage[data-preview]')),
      timer;
    const show = () => {
      ready = true;
    };
    function edited(event) {
      if (!ready) return;
      const target = event.target;
      if (
        event.type !== 'formset:removed' &&
        !target.name &&
        !target.closest('.inline-group')
      )
        return;
      if (target.matches?.('.studio-autocomplete') && event.originalEvent) return;
      changed = true;
      setDirty(true);
      if (target === field(body)) {
        clearTimeout(timer);
        timer = setTimeout(() => setWords(wordCount()), 180);
      } else refresh((n) => n + 1);
      form.dispatchEvent(new Event('desk:edited'));
    }
    function guard(event) {
      if (changed) {
        event.preventDefault();
        event.returnValue = true;
      }
    }
    function submit(event) {
      if (Number(field(body).dataset.uploading) > 0) {
        event.preventDefault();
        window.alert('Wait for media uploads to finish.');
        return;
      }
      if (
        event.submitter?.name === '_apply_post' &&
        !window.confirm(
          page
            ? publication().apply + ' now?'
            : publication().apply +
                ' now? Status will be ' +
                field('status').value +
                ' and visibility will be ' +
                field('visibility').value +
                '.',
        )
      ) {
        event.preventDefault();
        return;
      }
      if (!event.defaultPrevented) changed = false;
    }
    const onReveal = (event) => reveal(event.detail);
    const types = ['input', 'change', 'formset:added'];
    document.addEventListener('formset:removed', edited);
    types.forEach((type) => form.addEventListener(type, edited));
    window.django
      ?.jQuery(form)
      .on(
        'change.studio',
        'select.admin-autocomplete,select.studio-autocomplete',
        edited,
      );
    form.addEventListener('studio:reveal', onReveal);
    window.addEventListener('beforeunload', guard);
    window.addEventListener('load', show);
    const observeRecovery = new MutationObserver(() => refresh((n) => n + 1));
    observeRecovery.observe(form.querySelector('.desk-recovery'), { childList: true });
    form.addEventListener('submit', submit);
    if (document.readyState === 'complete') show();
    const firstError = root.querySelector('.errorlist,.errors');
    if (!original && !firstError)
      window.addEventListener(
        'load',
        () => {
          if (current() === 'write') field('title').focus({ preventScroll: true });
        },
        { once: true },
      );
    if (firstError)
      requestAnimationFrame(() => {
        reveal(firstError);
        const box = firstError.closest('[data-widget],td,.form-row') || firstError;
        if (box.dataset.widget === body && editor()) {
          editor().focus();
          editor().dom.scrollIntoView({ block: 'center' });
          return;
        }
        box.scrollIntoView({ block: 'center' });
        box
          .querySelector(
            '[data-studio-control],input:not([type=hidden]),textarea,select',
          )
          ?.focus({ preventScroll: true });
      });
    return () => {
      clearTimeout(timer);
      observeRecovery.disconnect();
      document.removeEventListener('formset:removed', edited);
      types.forEach((type) => form.removeEventListener(type, edited));
      window.django?.jQuery(form).off('.studio');
      form.removeEventListener('studio:reveal', onReveal);
      window.removeEventListener('beforeunload', guard);
      window.removeEventListener('load', show);
      form.removeEventListener('submit', submit);
    };
  }, []);
  return (
    <Tabs
      value={tab}
      onValueChange={switchTab}
      className="st-app"
    >
      <div className="st-top">
        <Actions
          {...state}
          dirty={dirty}
          go={go}
        />
        <TabsList
          aria-label="Article workspaces"
          variant="line"
        >
          {tabs.map(([id, label, Icon]) => (
            <TabsTrigger
              key={id}
              value={id}
            >
              <Icon />
              {label}
            </TabsTrigger>
          ))}
        </TabsList>
      </div>
      {fallback && (
        <p role="status">That workspace is unavailable. Opened Write instead.</p>
      )}
      <div className="st-layout">
        <div className="st-main">
          {tabs.map(([id]) => (
            <TabsContent
              key={id}
              value={id}
              data-workspace={id}
              forceMount
              hidden={tab !== id}
            >
              {id === 'write' && (
                <Write
                  page={page}
                  words={words}
                  go={go}
                />
              )}
              {page && <PagePanel id={id} />}
              {!page && id === 'details' && <Details />}
              {id === 'research' && <Research write={write} />}
              {!page && id === 'presentation' && <Presentation write={write} />}
              {id === 'history' && <History />}
            </TabsContent>
          ))}
        </div>
        {page ? (
          <PageReview outcome={state.outcome} />
        ) : (
          <Inspector
            outcome={state.outcome}
            go={go}
          />
        )}
      </div>
    </Tabs>
  );
}

// An unexpected widget or missing capability must never silently hide a field.
class Boundary extends Component {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  componentDidCatch() {
    document.body.classList.remove('studio-ready');
  }
  render() {
    return this.state.failed ? null : this.props.children;
  }
}
if (root && actions && saveAction() && widgets.has(body)) {
  widgets.get('title').querySelector('input').placeholder = page
    ? 'Page title'
    : 'Article title';
  if (!page)
    widgets.get('subtitle').querySelector('input').placeholder = 'Add a subtitle';
  const app = createRoot(root);
  flushSync(() =>
    app.render(
      <Boundary>
        <App />
      </Boundary>,
    ),
  );
  if (root.querySelector('.st-app')) {
    for (const dialog of form.querySelectorAll(
      '#mk-cite-modal,#markdown-preview-modal',
    ))
      document.body.append(dialog);
    const extra = [...groups.values(), ...widgets.values()].filter(
      (node) =>
        !root.contains(node) &&
        !['preview_controls', 'cite_picker_controls'].includes(
          node.dataset.djangoField,
        ),
    );
    if (extra.length) {
      const group = document.createElement('section');
      group.className = 'st-section';
      group.append(...extra);
      root
        .querySelector(page ? '[data-workspace=details]' : '[data-workspace=history]')
        .append(group);
    }
    document.body.classList.add('studio-ready');
  }
}

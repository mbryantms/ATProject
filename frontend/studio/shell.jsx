import { useState, useEffect } from 'react';
import { createRoot } from 'react-dom/client';
import {
  Search,
  Plus,
  ChevronDown,
  ArrowUpRight,
  UserRound,
  LayoutGrid,
  ListClock,
  Settings2,
} from 'lucide-react';
import {
  Command,
  CommandInput,
  CommandList,
  CommandGroup,
  CommandItem,
  CommandEmpty,
} from './ui/command';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from './ui/dropdown-menu';
import { Popover, PopoverTrigger, PopoverContent } from './ui/popover';
import { Tabs, TabsList, TabsTrigger, TabsContent } from './ui/tabs';
import { Button } from './ui/button';
import { Native } from './controls';

function Navigation({ groups, account }) {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const keys = (e) => {
      if (
        (e.metaKey || e.ctrlKey) &&
        e.key.toLowerCase() === 'k' &&
        !document.querySelector('dialog[open], [role=dialog]') &&
        !e.target.closest('input,textarea,[contenteditable=true]')
      ) {
        e.preventDefault();
        setOpen(true);
      }
    };
    document.addEventListener('keydown', keys);
    return () => document.removeEventListener('keydown', keys);
  }, []);
  const additions = groups.flatMap((g) => g.links.filter((a) => a.closest('td')));
  const name = account.querySelector('strong')?.textContent;
  return (
    <>
      <Popover
        open={open}
        onOpenChange={setOpen}
      >
        <PopoverTrigger asChild>
          <Button
            variant="outline"
            aria-label="Find a tool"
          >
            <Search />
            <span>Find a tool</span>
            <kbd>{navigator.platform.includes('Mac') ? '⌘' : 'Ctrl'} K</kbd>
          </Button>
        </PopoverTrigger>
        <PopoverContent
          className="su-palette"
          align="start"
          collisionPadding={12}
        >
          <Command label="Admin tools">
            <CommandInput placeholder="Find a tool or create a record…" />
            <CommandList>
              <CommandEmpty>No matching tools</CommandEmpty>
              {groups.map(({ title, links }) => (
                <CommandGroup
                  key={title}
                  heading={title}
                >
                  {links.map((a, i) => {
                    const add = a.closest('td');
                    const label = add ? a.title : a.textContent;
                    return (
                      <CommandItem
                        value={title + ' ' + label}
                        key={i}
                        onSelect={() => a.click()}
                      >
                        {add ? <Plus /> : <ArrowUpRight />}
                        {label}
                      </CommandItem>
                    );
                  })}
                </CommandGroup>
              ))}
            </CommandList>
          </Command>
        </PopoverContent>
      </Popover>
      {additions.length > 0 && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button aria-label="Create new">
              <Plus />
              <span>New</span>
              <ChevronDown />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            {additions.map((a, i) => (
              <DropdownMenuItem
                key={i}
                onSelect={() => a.click()}
              >
                {a.title}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      )}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            variant="ghost"
            aria-label="Account"
          >
            <UserRound />
            <span>{name}</span>
            <ChevronDown />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          {Array.from(account.querySelectorAll('a,#logout-form button'), (a, i) => (
            <DropdownMenuItem
              key={i}
              onSelect={() => a.click()}
            >
              {a.textContent}
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
    </>
  );
}

function Directory({ parts }) {
  const [tab, select] = useState(parts[0].title);
  return (
    <Tabs
      value={tab}
      onValueChange={select}
    >
      <TabsList
        variant="line"
        aria-label="Workspace views"
      >
        {parts.map(({ title, Icon }) => (
          <TabsTrigger
            key={title}
            value={title}
          >
            <Icon />
            {title}
          </TabsTrigger>
        ))}
      </TabsList>
      {parts.map(({ title, nodes }) => (
        <TabsContent
          key={title}
          value={title}
          forceMount
          hidden={tab !== title}
        >
          {nodes.map((node, i) => (
            <Native
              node={node}
              key={i}
            />
          ))}
        </TabsContent>
      ))}
    </Tabs>
  );
}
export function mountShell() {
  const host = document.querySelector('#studio-navigation');
  const account = document.querySelector('#user-tools');
  const template = document.querySelector('#studio-links');
  if (host && template && account) {
    // Keep the original links in the document so offline and popup handlers also work.
    const source = document.createElement('div');
    source.hidden = true;
    source.append(template.content);
    template.replaceWith(source);
    const groups = Array.from(source.querySelectorAll('table'), (table) => ({
      title: table.caption.textContent,
      links: [...table.querySelectorAll('a')],
    }));
    const theme = account.querySelector('.theme-toggle');
    createRoot(host).render(
      <Navigation
        groups={groups}
        account={account}
      />,
    );
    if (theme) host.after(theme);
    account.hidden = true;
  }
  const directory = document.querySelector('.desk-directory');
  if (!directory) return;
  const recent = document.querySelector('#content-related');
  const parts = [
    {
      title: 'Writing',
      Icon: ListClock,
      nodes: [...document.querySelectorAll('.desk-queue')],
    },
    { title: 'All tools', Icon: LayoutGrid, nodes: [directory] },
    { title: 'Activity', Icon: Settings2, nodes: recent ? [recent] : [] },
  ].filter((p) => p.nodes.length);
  if (parts.length < 2) return;
  const root = document.createElement('div');
  root.className = 'su-tabs su-home';
  directory.before(root);
  createRoot(root).render(<Directory parts={parts} />);
}

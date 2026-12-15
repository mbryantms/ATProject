# Markdown editor — CodeMirror 6 reference

The `content_markdown` field on Post and the `content` field on Page use
CodeMirror 6. This
doc describes what the editor does today, what keybindings are wired, and
what is deliberately not yet built.

Throughout, `Mod` means **Cmd on macOS** and **Ctrl on Linux / Windows**.

## Where it applies

- Django admin → Posts → add/edit → the **Content markdown** textarea.
- Django admin → Pages → add/edit → the **Content** textarea.
- Description, abstract, and meta fields stay plain textareas.
- The underlying textarea stays in the DOM, marked with
  `data-cm-markdown-editor="1"` and hidden. Form submission and Django
  validation still read from it; the editor mirrors its value back on every
  edit and once more immediately before submission.
- Pages also expose page-local asset aliases/overrides, curated Further
  Reading, generated TOC display, and intro-paragraph small caps. Citations use
  the site-wide style and do not have page-level annotations.

## Visual features

- **Line numbers** down the left gutter.
- **Fold gutter** next to the line numbers — triangles appear wherever the
  markdown parser identifies a foldable region (headings, fenced code blocks,
  block HTML, etc.).
- **Active-line highlight** on both the line itself and its gutter number.
- **Bracket matching** — when the cursor is adjacent to `()`, `[]`, or `{}`,
  the paired bracket is highlighted.
- **Selection-match highlights** — select a word and every other occurrence
  in the document gets a subtle highlight.
- **Soft line wrap** — no horizontal scrolling; long lines wrap visually
  without inserting newlines into the source.
- **Theme** reads from the Django admin CSS variables (`--body-bg`,
  `--body-fg`, `--border-color`, `--darkened-bg`, `--selected-row`,
  `--selected-bg`), so it follows the admin's light / dark mode automatically.
- **Max height** capped at `70vh`; the editor scrolls internally past that.

## Markdown-aware behavior

The editor loads `@codemirror/lang-markdown`, which gives you:

- Syntax highlighting for ATX headings (`# … ######`), setext headings,
  emphasis (`*italic*`, `_italic_`), strong (`**bold**`), inline code,
  fenced code blocks (with language name highlighted), indented code blocks,
  blockquotes, ordered / unordered lists, links, images, thematic breaks
  (`---`, `***`, `___`), HTML blocks, and YAML frontmatter.
- **List continuation** — pressing Enter inside a list item inserts the next
  list marker automatically; pressing Enter on an empty item ends the list.
- **Fold regions** — headings, fenced code blocks, and block HTML are foldable.
- **Syntax-aware navigation** — `Mod-i` selects the parent markdown node
  (useful for selecting a whole blockquote, list, or code block), and
  `Alt-ArrowLeft / Right` steps through syntax nodes.

The custom ATProject syntax (`@asset:key`, `[@smith2020]`,
`::: {.admonition-tip}`, footnotes, marked dates) renders as plain text in
the editor — highlighting these is a stretch item (see "Not built yet"
below). It still renders correctly on save because the server-side Pandoc
pipeline handles it.

## Keybinding reference

### Editing

| Keys                                        | Action                                       |
| ------------------------------------------- | -------------------------------------------- |
| `Enter`                                     | New line with indent                         |
| `Mod-Enter`                                 | Insert blank line below                      |
| `Backspace` / `Delete`                      | Delete char left / right                     |
| `Mod-Backspace` / `Mod-Delete`              | Delete word left / right                     |
| `Mod-]`                                     | Indent selection                             |
| `Mod-[`                                     | Dedent selection                             |
| `Tab`                                       | Indent selection (or insert tab at cursor)   |
| `Shift-Tab`                                 | Dedent selection                             |
| `Mod-Alt-\`                                 | Re-indent whole selection                    |
| `Shift-Mod-k`                               | Delete current line                          |
| `Alt-ArrowUp` / `Alt-ArrowDown`             | Move current line up / down                  |
| `Shift-Alt-ArrowUp` / `Shift-Alt-ArrowDown` | Duplicate current line up / down             |
| `Mod-/`                                     | Toggle line comment (respects language mode) |
| `Alt-Shift-a`                               | Toggle block comment                         |

### Cursor movement

| Keys                               | Action                                 |
| ---------------------------------- | -------------------------------------- |
| `ArrowLeft` / `ArrowRight`         | Character                              |
| `Mod-ArrowLeft` / `Mod-ArrowRight` | By word (macOS: `Alt-ArrowLeft/Right`) |
| `Alt-ArrowLeft` / `Alt-ArrowRight` | By syntax node                         |
| `ArrowUp` / `ArrowDown`            | Line                                   |
| `PageUp` / `PageDown`              | Page                                   |
| `Home` / `End`                     | Line start / end                       |
| `Mod-Home` / `Mod-End`             | Document start / end                   |

### Selection

| Keys                                     | Action                                             |
| ---------------------------------------- | -------------------------------------------------- |
| `Shift-<any cursor key>`                 | Extend selection by that movement                  |
| `Mod-a`                                  | Select all                                         |
| `Alt-l` (Linux / Win) / `Ctrl-l` (macOS) | Select current line                                |
| `Mod-i`                                  | Select parent syntax node (expand outward)         |
| `Shift-Mod-\`                            | Jump to matching bracket                           |
| `Escape`                                 | Collapse multiple cursors / clear extra selections |

### Multi-cursor & column selection

| Keys                                    | Action                                                    |
| --------------------------------------- | --------------------------------------------------------- |
| `Mod-Alt-ArrowUp` / `Mod-Alt-ArrowDown` | Add cursor above / below                                  |
| `Mod-d`                                 | Add next occurrence of current selection to cursors       |
| `Mod-Shift-l`                           | Select all occurrences of current selection               |
| `Alt-drag`                              | Column / rectangular selection (crosshair cursor appears) |

### Undo / redo

| Keys                                          | Action                                       |
| --------------------------------------------- | -------------------------------------------- |
| `Mod-z`                                       | Undo                                         |
| `Mod-y` (Linux / Win) / `Mod-Shift-z` (macOS) | Redo                                         |
| `Mod-u`                                       | Undo selection change (text state unchanged) |
| `Alt-u` (Linux / Win) / `Mod-Shift-u` (macOS) | Redo selection change                        |

### Search & replace

| Keys           | Action                         |
| -------------- | ------------------------------ |
| `Mod-f`        | Open search panel              |
| `F3` / `Mod-g` | Find next (Shift for previous) |
| `Escape`       | Close search panel             |
| `Mod-Alt-g`    | Go to line number              |

The search panel has toggles for case-sensitive, regex, whole-word, and
replace. It's a real panel inside the editor — not the browser's Ctrl-F.

### Folding

| Keys                                | Action                   |
| ----------------------------------- | ------------------------ |
| `Ctrl-Shift-[` (macOS: `Cmd-Alt-[`) | Fold at cursor           |
| `Ctrl-Shift-]` (macOS: `Cmd-Alt-]`) | Unfold at cursor         |
| `Ctrl-Alt-[`                        | Fold everything foldable |
| `Ctrl-Alt-]`                        | Unfold everything        |

You can also click the triangle in the fold gutter.

### Autocomplete popup

Completion sources are live: citation keys (inside `[@…]` or after a bare `@`,
backed by `admin:engine_post_autocomplete_citations`) and asset aliases / keys
(inside a markdown link/image target, backed by
`admin:engine_post_autocomplete_assets`). Both query staff-only endpoints. The
popup keys:

| Keys                    | Action                    |
| ----------------------- | ------------------------- |
| `Ctrl-Space`            | Manually open the popup   |
| `ArrowUp` / `ArrowDown` | Move selection            |
| `PageUp` / `PageDown`   | Page selection            |
| `Enter`                 | Accept current suggestion |
| `Escape`                | Close popup               |

Auto-close brackets also get a polite deletion:

| Keys                                          | Action                        |
| --------------------------------------------- | ----------------------------- |
| `Backspace` (inside empty auto-inserted pair) | Delete both sides of the pair |

## Form integration

- The editor writes its current value back to the hidden `<textarea>` on
  **every document change** and again in the `submit` event handler.
- Django's existing save flow therefore sees the same value whether you save
  via **Save**, **Save and continue**, or the "🔍 Preview rendered markdown"
  button from Phase 2 (which `fetch`s the endpoint with the textarea value).
- The Phase 2 save-time linter (orphan assets, unresolved citations, broken
  internal links, unmatched `:::` fences) runs after save and surfaces
  warnings at the top of the change form — independent of the editor.

## Double-bind guard

The mount script sets `data-cm-bound="1"` on the textarea after
initialization. If the admin ever re-renders the form inline (e.g. via a
future HTMX swap), the editor refuses to double-attach to the same textarea.

## Implemented editor features

The editor ships with more than a plain mount. Active features:

- **Citation-key autocomplete** and **asset alias / key autocomplete** — see
  "Autocomplete popup" above (`static/js/admin-post-editor/completions.js`).
- **Token decorations** — colored highlighting for `@asset:*`, `[@cite]`,
  `::: {.admonition-*}`, and marked-date spans, so bespoke syntax is visually
  distinct from prose (`admin-post-editor/decorations.js`).
- **Inline lint gutter** — the same checks as the save-time linter (orphan
  assets, unknown citations, broken internal links, unclosed `:::` fences)
  surface as wavy underlines + gutter icons while you type, via
  `@codemirror/lint` (`admin-post-editor/lint-source.js`, backed by
  `admin:engine_post_lint_content`).
- **Snippets** for `:::` fenced divs and `{.class}` hints
  (`admin-post-editor/snippets.js`).
- **Preview modal** and **citation picker** (shared by Post and Page admin),
  coordinating with the editor via `window.__atpMarkdownEditorView`.

## Writing and publication

Open **Workspace** to resume a shared working copy or find a recent post. Use
the tabs to move between writing, research, presentation and history.
**Review** jumps to publication settings on narrow screens. New posts start with the signed-in author selected.
Check this byline before publishing.

- **Drafts, scheduled posts, archived posts and inactive pages** use normal Django saves.
  A scheduled post can go live at the scheduled time if automation is enabled.
  Completion describes the state of the writing. Status and audience control
  publication. Dates use New York time. Published with no date uses the current time.
  Choose Scheduled and a future date for later release. Review the Posts schedule
  filter for blocked or overdue articles. Correct the reported problem first.
  **Retry due schedules after checks** can publish eligible articles immediately.
  New pages start inactive. Use `home-intro` for the homepage or `about` for
  the About page. Other slugs have no public route.
- **Published posts and active pages** have one shared working copy for staff with change
  permission. **Save working copy** keeps the current article available. Other
  editors can resume it. **Publish changes** applies the form, including tags
  and inline edits, through normal validation and the existing render pipeline.
  Choosing Draft or Archived and applying takes the article offline.
  For pages, clear Active and choose Take offline. Inactive pages use direct saves.
- **Private recovery** saves form values on the server after a short pause and
  every 15 seconds during continuous edits. Wait for the saved time under the
  editor before leaving. File bytes are excluded. Reopen the same item and
  choose Resume editing or Discard recovery. There is one recovery per editor
  per item and one each for a new post and a new page. Other tabs cannot
  overwrite a newer snapshot. Choose **Compare recovery** to inspect individual
  differences. Automatic recovery pauses while you review that selection.
  Saving clears only the snapshot you reviewed, if it is still current.
- **Publication checks** in Publication lists incomplete fields and Markdown
  findings. Choose a row to jump there. Django validates the submitted form.
- **Preview** renders the current text, byline, ratings, outline, references
  and math. Follow an outline or citation link within the document. Shared media
  and curated reading use saved associations. Native MathML can differ from
  the live MathJax rendering. Site scripts and external navigation are disabled.
- **Revision note** records an internal explanation with the next Markdown
  change. Under History open a version and select a baseline to review
  the two versions side by side. Notes are visible to authorized editors.
- **Discard copy** is in History for posts and Publication for pages. It removes the shared edit.
  Confirm the discard explicitly. **Last discarded working copy** retains only
  the latest discarded form. Choose **Review discarded copy** before saving it.
  **Compare discarded copy** works even if the underlying article changed.
  Replacing a stale shared copy retains the previous shared form as the latest
  discard. Keep optional JSON backups private.
  Revision restore replaces Markdown only. On a published or scheduled post it opens a
  working copy and leaves the live version intact. A stale tab cannot replace
  a newer copy. Preserve your text before reloading a conflict. Review any
  independent changes to shared sources, attachments and linked records.
- **Compare edits** opens when a stale tab tries to save. To start manually,
  use **Compare with saved version**, **Compare discarded copy** or **Compare recovery**.
  1. Check the column headings. Comparing the shared copy starts from the saved
     version. A private or discarded comparison starts from the latest working
     copy when it is current, otherwise from the saved record.
  2. Check the fields to bring forward. Unchecked values stay as shown in the
     first column. A selection of tags or categories replaces the entire set.
     Each attachment, further reading entry or featured topic includes its own
     settings. Recreate missing relationships manually. Files are never copied.
  3. Choose **Review in editor**. Check both the Markdown and the publication
     settings. Saving a working copy keeps the public version intact. A stale
     shared copy must be saved again before publishing. Drafts and inactive
     pages use the usual direct save. Leave without saving to cancel.
  4. If another edit arrives, compare again. Independently edited shared media
     and source records keep their current library values.
- **Evidence and corrections** are public when published. Explain limitations
  and the effect of any correction. Research review checks references, media,
  alt text, Markdown fences and a nonempty evidence note on publication.
- **Cite a source** accepts a key, DOI, ISBN, URL, title, person, organization,
  publication or year. Select a row or use the arrow keys. Check the reference
  in the article style, add a location, then choose Insert citation or press
  Enter. The single-reference preview uses plain text. Article-wide numbering
  and disambiguation appear in Preview. Copy key and Copy citation are separate.
- **Review new source** checks for an existing record. A DOI, ISBN or URL
  requests external metadata. Check the returned values before choosing Create
  and insert. Confirmation saves immediately and expires after 15 minutes.
  Enter manually opens Sources if your staff role allows it. Annotations become
  available after the saved article has been indexed. Further reading is separate.
- **Media** opens the library. Search, filter or choose the current post or
  page. Insert adds a reference at the cursor. Check two or more images to
  insert a gallery. Uploads, source creation and shared metadata edits take effect
  immediately. Attachments for a live owner stay with its working copy until applied.
  Review order, local aliases and overrides in Preview before publishing.
  Research review uses the final set of attachments, including removals.
  Dropped and pasted files go to public media. Use Sources for private files.
- **Markdown help** opens with Ctrl or Command and slash. Search by syntax or
  description and choose a topic. Insertable entries support snippet stops.
  Reference entries describe automatic formatting and do not insert text.

### Local verification

Use a disposable PostgreSQL database with local file storage. Apply migrations
through `0054_editorial_operations`. Install the locked JavaScript dependencies
at the project root and in `engine/bibliography`, then run `npm run build`.
With Playwright available to Node and its Chromium browser installed, run

```sh
DEBUG=True ADMIN_BROWSER_CHECKS=1 python manage.py test --noinput
```

The browser test starts a loopback server and creates a temporary editor,
post, source and session. Run just that check by appending
`engine.tests.test_admin_browser`. Set `NODE_PATH` if Playwright lives outside
the project and `CHROMIUM` only when using a local browser executable.
The CI workflow runs the browser check separately after building the assets.

## Troubleshooting

- **Nothing changed on the Post or Page change form.** The bundle lives at
  `static/js/dist/admin-post-editor.js`. If you just ran `npm install` or
  edited `admin-post-editor-entry.js`, rebuild with
  `npm run build:js:admin-post-editor` (or run `npm run dev` for a watcher)
  and then `uv run python manage.py collectstatic --noinput` so Whitenoise
  serves it. Hard-refresh the admin page.
- **Editor appears but the textarea below is still visible.** The mount
  script hides the textarea via `style.display = 'none'`. If you see both,
  the bundle didn't load — check the browser console for a 404 on
  `admin-post-editor.js`.
- **Tab is inserting a tab instead of indenting.** It is indenting. The file
  is indented with 4 spaces (`EditorState.tabSize.of(4)` +
  `indentWithTab`). If the character looks like a tab, your display font is
  rendering the 4 spaces as one wide glyph.

## Build & wiring pointers

- Editor source: [static/js/admin-post-editor-entry.js](static/js/admin-post-editor-entry.js)
- Bundle (git-ignored, built locally and in Docker): `static/js/dist/admin-post-editor.js`
- Admin hookups: [engine/admin/post.py](engine/admin/post.py) `PostAdmin.Media.js`
  and [engine/admin/page.py](engine/admin/page.py) `PageAdmin.Media.js`
- npm scripts: `build:js:admin-post-editor`, `watch:js:admin-post-editor`
- npm deps: `@codemirror/{state,view,commands,language,lang-markdown,autocomplete,search,lint}` + `@lezer/highlight`

## Admin workspace

- **Find a tool** opens a searchable list of destinations and creation actions
  available to this account. Use Ctrl or Command and K outside a text field.
  The **New** menu provides direct access to creation forms.
- **Writing** shows recent work. **All tools** groups the authorized models
  by workflow. **Activity** shows the current editor’s recent actions.
- **Filters** reveals less common list filters. Selected filters stay visible
  when collapsed. Use the search inside a filter to narrow its choices.
  Select rows, choose a bulk action and press **Run** to submit it.
- **Sources** separates source identity, publication data, files, usage and
  imported data. Look up a DOI, ISBN or URL before saving. Check proposed
  values and apply selected fields to the form. Existing values require an
  explicit selection. Save commits the form. Save and check URL also contacts
  the website. Bulk metadata and link checks run in the background.
  Use Separate work only for genuinely different records sharing an identifier.
  Citation keys are fixed after creation. Reorder people with Move up or down
  and undo removals before saving. Use CSL JSON for complex names and ranges.
  Enter only the known parts of dates. Show all publication fields reveals
  unused fields for other formats without clearing existing values.
- **Research review** filters the Sources list by missing metadata, overdue
  URL checks, link trouble, sharing awaiting a public citation or legacy files.
  The Files tab displays saved access. Enable sharing only with permission.
  A live public post citation is required for reader access. Wayback consent
  is separate. A legacy file may still have a public copy elsewhere.
  A replacement with different bytes resets reader sharing. Save, reopen,
  verify the new document and rights, then explicitly approve it again.
- **Media** separates description, organization, usage, processing and access.
  Ordinary files can be accessed directly by URL. Disabling an embed cannot
  retract a URL. Use the private research archive for restricted files.
  Only ready, public assets without additional restrictions qualify for embeds.
  An existing key or original cannot be replaced in place. Upload the new file
  separately, review usage and update the intended references.
  Use Cleanup to preview eligible trash. The manual retention window begins at
  deletion. Post, page and collection attachments and collection covers are
  excluded. Deleting an asset also removes its renditions. The CLI and
  background job use the same eligibility checks. The default scheduler
  does not run that job.
- **Site settings** separates general defaults, reading and integrations.
  Account access and task schedules have their own tabs. Use the three-dot
  menu beside Save for other actions granted by Django.

### Posts and pages

The workspace is the default for writable posts and pages. **More actions →
Classic editor** returns to the original form. Save first when switching
editors. Use `?studio=0` for a classic change form. The workspace keeps
the same form and CodeMirror session across tabs, including selection and undo.
Pages use Write, Details, Featured and Media. Posts have five tabs.

- **Write** contains the title, subtitle, byline and body. Open Markdown help
  for the full reference, or use Ctrl or Command and slash. Media includes
  insert and copy actions, uploads and existing attachments.
- **Details** contains the listing summary, abstract, authors, address,
  categories, series, tags and search settings.
- **Research** contains the evidence note, research review, citations and
  further reading. Use Sources for private files.
- **Presentation** contains typography, placement, article media overrides
  and display settings. Choose an attachment to edit its local overrides.
  Pin order applies to Studio. Featured controls listing markers and eligible
  feed entries. Certainty and importance are author judgments. The unused
  comment and self-rating settings are retained outside the editing form.
- **History** contains the revision note, public correction, comparison
  links, audit data, metrics and trash controls.

On narrow screens **Review** jumps to publication settings. For a published
post, Save working copy preserves the public article. Apply through Publish
changes or the corresponding action under More. The currently selected
status determines the outcome.

Use `npm ci` and `npm run build` to compile the editor. Source lives in
`frontend/studio`. The UI components in `ui/` are adapted from shadcn/ui
(new-york-v4 registry, MIT license included). The admin-only bundle uses
React, Radix, Lucide and Tailwind without the global CSS reset. Django owns
validation, permissions, inline formsets and storage. Read-only post and page forms and related-object popups retain Django’s standard field layout.

## Review desk and personal queues

Use **Workspace → Writing** for the review desk. Counts respect existing
model permissions. **My writing** includes articles you coauthor. **Research
missing evidence** finds posts marked for research review with no evidence note.
**Broken source links** uses the last recorded URL checks. Run **Check URLs**
in Sources to refresh those results. **Check internal links** scans Markdown
for missing article targets on demand. It skips code examples and recognizes
old slugs. A known target can still be private or unpublished.

To pin a view, filter or search an engine list and open **Save queue**.
The name is private to your account. Reuse it only within the same list.
Sorts are saved by column name. Review and resave older positional sorts.
The queue shows current matches whenever opened. Removing it leaves the
underlying records untouched.

### Source identity and sharing

- Open **Sources → Possible duplicates**. A shared DOI, ISBN, URL or title
  warrants a closer look. Two chapters can legitimately share an ISBN.
  Choose two records, select the one to keep and check the impact. Review
  conflicting metadata first. The surviving source keeps populated fields.
  The merge fills empty bibliographic fields, combines notes and transfers
  links and files. The retired record remains in trash for reference.
- To rename, select one source and run **Rename citation key**. Review the
  affected posts, pages and keys. Earlier keys remain valid during rendering
  and direct readers to publicly cited sources. The operation preserves
  original Markdown, working copies, code examples and edition history.
- Merges disable file sharing and external archive consent on the merged
  record. Recheck rights before opting in again. Resolve pending Zotero
  reviews and saved form references before merging. Two distinct Zotero
  records must be reconciled in the library first.
- **Working-copy editor** filters Posts and Pages by the person who last saved
  the shared draft. Choose **My working copies** for handoffs and save the
  filtered list as a queue. **My writing** still follows the byline.
- **Archive** distinguishes private files from files approved for readers.
  Reader access also requires a live public citation. Revoke sharing from
  the list or open a source to change its file settings. Check older storage
  separately. Disabling the Django download route cannot withdraw copies
  already shared elsewhere.
- **File rights to review** opens files without a recorded check. A missing
  check does not tell you whether sharing was previously authorized.
  1. Open the source and verify the exact document in Files. Check the license,
     permission record and any older public location. Use **Legacy files** to
     locate older storage. A move does not revoke the previous URL.
  2. If you cannot establish permission, revoke existing sharing first. Review
     the updated file again. Sharing off blocks reader access through the site.
  3. Open **Record review**, enter an internal note with the basis for your
     decision and select **Record without changing access**. This logs the
     reviewer, time and note. Changes to the file or sharing decision require
     a new review. Granting access remains a separate action in Files.
  4. The Sources list summarizes access for authorized reviewers. A badge for
     reader access means at least one approved file has a live citation. Check
     each file individually if a source has several.
- **Zotero review** shows recent import counts. Once a baseline is available,
  a local edit and a different incoming change to the same field hold the
  item for review. Check only incoming values you want to use. Saving the
  review acknowledges this remote version. On the first comparison, a differing
  incoming value for a populated local field also requires review. Blank
  incoming fields leave existing data alone on that first comparison.
  In **Site settings → Integrations**, leave the key blank to keep it.
  Replace it by entering a new value or select removal to disconnect.
  The saved key is never printed in the form. The sync imports into Django
  and does not write back to Zotero. To change libraries, use **Review library switch** in Integrations.
  You need change access to both settings and sources. Finish open imports
  and resolve proposals first. Enter the new type and numeric ID, check the
  local counts and confirm. Switching clears the credential and sync position.
  Add a key for that target. The next run starts at the beginning. Sources
  from other libraries retain their files and citation keys and stop syncing.
  Check for duplicate works before citing. Matching remote keys across
  libraries never identify the same work by themselves.
- After **Save decisions**, a PDF-enabled import resumes its first attachment
  check if the archive was empty and the source still belongs to the same
  library. It keeps your metadata choices. **Pending PDF checks** covers
  queued work. **No matching PDF** means Zotero returned no PDF attachment.
  Metadata-only imports and conflicts created before the upgrade do not request
  a download. Select the source and run the targeted sync if needed.
- **PDF failures** are separate from metadata results. The import looks for
  the first available PDF when an item has no archived file. Follow **Review
  sources with PDF failures**, select the sources and run **Sync Zotero metadata
  and retry missing first PDFs**. Check the files before approving any sharing.

### Media, organization and recovery

- Select assets and run **Review usage and rights**. It checks accessible
  posts, pages and collections for attachments, aliases, Markdown references
  and covers. Inspect examples and unpublished work before removing anything.
  Missing credit and license checks flag empty fields. Verify the terms
  yourself. Use **Only fill missing metadata** in bulk edit to preserve
  existing alt text, credits and licenses. Choose individual descriptions
  for images with different meanings.
- **Cleanup** permanently removes eligible items from trash. Preview first.
  Posts, pages, earlier editions, recovery snapshots, working copies,
  collection covers and memberships can all keep an item in use. Even
  Markdown examples may keep an item. Check the references before editing
  any of them. Removing an original also removes its rendition records.
  Storage deletion is a separate option. Review the count and settings
  again if the selection changes or 30 minutes pass. Confirmed background
  jobs recheck eligibility before deleting. Check worker logs if a file
  remains after its database record is gone.
- Dropping a file in the editor or media drawer shows transfer progress.
  Wait for processing to finish. If a connection drops, check the library
  before retrying failed uploads from the drawer.
- Open **View hierarchy** in Tags or Categories to follow a branch. Edit
  its parent to move it. Changing the slug in admin creates a redirect.
  To combine topics, select two of the same type and run **Merge two topics**.
  Check the destination carefully. The other topic is removed after transfer.
- **Asset collections** group ordinary media for staff. They have no public
  collection page. Moving a file into a collection does not restrict its URL.
- **Oldest pending work** on the dashboard flags a continuously pending render
  after 10 minutes or an eligible overdue publication after 5 minutes. A render
  can be waiting or running. Check its queue and worker status before retrying.
  Current failures and blocked schedules have separate queues. Worker status
  and Render recovery show the oldest items even before those thresholds.
  These are in-app notices, with no external notifications.
- Use **Worker status** for live activity. **Render recovery** lists current
  failures and allows a retry after checking the cause. New edits supersede
  earlier failures. Retry media through the filtered rendition list and
  rerun a library import through Zotero review. These actions use known
  jobs and current records. There is no general replay of arbitrary tasks.
- **Worker status** requires **Can view live worker status** (`engine.view_operations`). Check the
  scheduler, backend and observation time before relying on database rows.
  Unknown activity does not mean idle. Reserved tasks do not measure the
  broker backlog. Task results are diagnostic. Database schedules are
  read-only when that scheduler is inactive. Running a task manually
  requires a superuser and explicit confirmation.
- See [Studio lists](ADMIN_LISTS.md) for trash, restoration and saved filters.

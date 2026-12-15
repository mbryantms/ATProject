# Studio list review

The main list should help staff identify a record, decide whether it needs attention, and open it or take the next action. A normal setting such as an inactive page, a private collection, or a repeating task should read as a fact. Reserve red for a specific failure such as a broken URL.

## Find or recover a record

1. Open **Sources**, **Posts**, or **Assets**. The default list contains current records, including drafts and archived items where applicable. Search and saved filters work within this list.
2. To recover a record, open **Filters → Location → Trash**. Clear unrelated filters if the record is missing. The trash list shows when each record was deleted. Its bulk menu offers restoration to users with change access.
3. Select the record, choose **Restore selected from trash**, then **Run**. Check the selected records and impact before choosing **Confirm restore**. A changed selection or expired review requires a fresh preview.
4. Return to **Location → Current**. Previously published and scheduled posts return as drafts. Check dates and audience before publishing. Assets return archived. Check usage and rights before enabling embeds. A recovered source can resolve citations again, but each file needs new sharing approval. Merged sources stay retired.

Use **Move selected to trash** for a batch or the trash action on a record. Both require delete access and confirmation. The read-only trash view keeps the record and its history. Do not infer deletion dates for older undated records. Media cleanup is a separate permanent operation.

The existing `is_deleted__exact=1` and `is_deleted__exact=0` links still work. Autocomplete and selection popups exclude trash. A saved filter that used to mix current and deleted records now defaults to current records. New queues store sort names and direction. Older positional sorts reset to the default. Review the summary, set your preferred order and save again. Queue names are private to an editor and cannot overwrite a different list.

## Writing and research

| List    | What staff need and where to look                                                                                                                                                                                                                                                       |
| ------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Sources | Full title, first author, year, type, citing posts, URL status and copyable citation key. Zotero conflicts appear alongside the affected title. Date added stays in Filters. Open a source to see the citing articles, further reading and file access.                                 |
| Posts   | Title, author, publication status, audience, publication time and last edit. Show working copies, current render problems, featured placement and pin order only when relevant. Writing progress and contents preferences remain filters. Engagement totals no longer occupy every row. |
| Pages   | Slug, optional title, active state, working copy when present and last edit. Edit featured topics and contents settings inside the page.                                                                                                                                                |
| Series  | Title, slug, post count and last update. Keep the creation date on the detail form.                                                                                                                                                                                                     |

**Citing posts** counts different saved posts outside the trash, including drafts, private posts and archived posts. Multiple citations within one post count once. Further reading, unsaved edits and working copies do not increase this count. It does not indicate permission to share a research file. Check the file's reader access separately.

**Last edited** on Posts and Pages includes the latest saved working copy. Publication dates and the published text are unchanged when an editor saves a working copy.

## Organization and media

| List              | What staff need and where to look                                                                                                                                                                       |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Tags              | Name, namespace, parent, status, rank, current post count and aliases. One linked count replaces the competing cached usage count.                                                                      |
| Tag aliases       | Alias, destination tag and slug. Date added remains a filter.                                                                                                                                           |
| Categories        | Name, slug, parent, current post count and last update. Follow the count to inspect posts.                                                                                                              |
| Assets            | Title, bounded preview, type, dimensions or duration and known size. Scan for missing alt text, credit or license. Check status, folder, attachment count and copy the reference. Filter by collection. |
| Asset folders     | Folder hierarchy, owner, current asset count and creation date.                                                                                                                                         |
| Asset collections | Collection name and visibility together, owner, current asset count and last update. A single visibility label replaces the duplicate public checkbox.                                                  |
| Asset tags        | Name with color indicator, slug and current asset count. The separate color sample repeated the tag indicator.                                                                                          |
| Asset metadata    | Keep the compact summary, capture and update dates, and direct asset link. Trashed originals are identified.                                                                                            |
| Asset renditions  | Keep dimensions, format, quality, preset, size, processing status and original asset link. Trashed originals are identified.                                                                            |

**Attachments** counts saved post and page attachments. A reference typed directly in Markdown can use an asset with zero attachments. Run the usage report before removing media. Missing metadata describes shared asset fields. It does not determine whether a particular figure has an override or whether a license is valid.

## Records, site access and operations

| List                | What staff need and where to look                                                                                                                     |
| ------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| Internal links      | Separate From and To links, occurrence count and last update. Open the count for the relationship record. Removed the repeated “Internal Link” badge. |
| Post revisions      | Keep article, version, editor, timestamp, revision note and size for comparison.                                                                      |
| Post similarities   | Keep both titles, score and computation time. Open the record for individual score components.                                                        |
| Post slug histories | Keep old slug, destination post and creation date to investigate redirects.                                                                           |
| Site settings       | Site name and address, scheduling state and last Zotero sync. The edit-button preference belongs in settings.                                         |
| Users               | Username, full name, email, role, account status and last login. Inspect the user record for individual permissions.                                  |
| Groups              | Name and permission count. Open the group to check which permissions it grants.                                                                       |
| Task results        | Lead with the task name and status. Retain completion time, duration, worker and shortened task ID for diagnostics.                                   |
| Group results       | Keep group ID and completion date.                                                                                                                    |
| Periodic tasks      | State, schedule, once or repeating, start and last run. The scheduler already includes the interval.                                                  |
| Clocked schedules   | Keep the scheduled timestamp.                                                                                                                         |
| Crontab schedules   | Keep the expression and its readable translation together.                                                                                            |
| Interval schedules  | Keep the interval and unit together.                                                                                                                  |
| Solar schedules     | Keep the event and location together.                                                                                                                 |

## Review after real use

- If editors routinely sort by statistics, add a separate performance view with a defined reporting period and verified counters.
- If several editors regularly hand off work, consider a filter by working-copy editor. Keep the credited author separate.
- If staff routinely manage sharing rights from Sources, consider a permission-aware file summary. A single “Public” flag would hide the distinction between approval and live reader access.

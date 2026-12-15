"""
Zotero integration for the bibliography system.

Uses pyzotero to import and incrementally sync sources from a Zotero library.
Zotero items are mapped to the universal Source model — no separate Zotero-specific model.

Zotero item hierarchy:
- **Top-level items**: actual sources (articles, books, etc.) — these become Sources.
- **Child items**: attachments (PDFs, snapshots) and notes — these are NOT separate Sources.
  PDFs are optionally downloaded and stored as SourceFile rows on the parent Source.

We use zot.top() to fetch only top-level items, not zot.items() which returns everything.
"""

import logging
import re
from contextlib import contextmanager

from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)


def api_item_key(identifier):
    """Keep the full CSL ID for matching, use its item key for Zotero API paths."""
    match = re.fullmatch(r"[0-9]+/([A-Z0-9]{8})", identifier)
    if match:
        return match[1]
    if re.fullmatch(r"[A-Za-z0-9]+", identifier):
        return identifier
    raise ValueError("Unrecognized Zotero item identifier")


def get_zotero_client(settings=None):
    """Create a pyzotero client from SiteSettings configuration."""
    from pyzotero import zotero

    from engine.models import SiteSettings

    settings = settings or SiteSettings.objects.get_or_create(pk=1)[0]
    if not settings.zotero_library_id or not settings.zotero_api_key:
        raise ValueError(
            "Zotero is not configured. Set library ID and API key in Site Settings."
        )

    return zotero.Zotero(
        settings.zotero_library_id,
        settings.zotero_library_type or "user",
        settings.zotero_api_key,
    )


@contextmanager
def track_sync(scope):
    from engine.models import SiteSettings, SyncRun

    with transaction.atomic():
        # Serialize the start of a job with a confirmed library switch.
        SiteSettings.objects.select_for_update().get_or_create(pk=1)
        run = SyncRun.objects.create(scope=scope)
    counts = {}
    try:
        yield counts
    except Exception:
        counts["errors"] = counts.get("errors", 0) + 1
        raise
    finally:
        run.counts = {k: v for k, v in counts.items() if isinstance(v, int)}
        run.finished = timezone.now()
        run.save(update_fields=["counts", "finished"])


def sync_zotero_library(
    full=False, dry_run=False, download_attachments=True, expected_library=None
):
    if dry_run:
        return _sync_library(full, True, download_attachments)
    with track_sync("Full library" if full else "Incremental") as totals:
        if expected_library is not None:
            from engine.models import SiteSettings

            if SiteSettings.objects.get(pk=1).library_scope != expected_library:
                totals["errors"] = 1
                return {
                    "errors": 1,
                    "error_details": ["Library changed. Review and queue again."],
                }
        stats = _sync_library(full, False, download_attachments)
        totals.update(stats)
        return stats


def _sync_library(
    full: bool = False,
    dry_run: bool = False,
    download_attachments: bool = True,
) -> dict:
    """
    Sync sources from a Zotero library.

    Only imports top-level items (actual sources). Child items like PDF
    attachments and notes are handled separately — PDFs are downloaded
    and stored as SourceFile rows (provenance "zotero") on the parent Source.

    Args:
        full: If True, re-import all items. If False, only fetch items
              modified since the last sync version.
        dry_run: If True, don't save changes.
        download_attachments: If True, download PDF attachments from Zotero.

    Returns:
        Stats dict with created, updated, skipped, errors, attachments counts.
    """
    from engine.models import SiteSettings, Source

    # Read one authoritative identity and cursor for this job. Cached
    # site chrome can outlive a settings transaction.
    settings = SiteSettings.objects.get_or_create(pk=1)[0]
    zot = get_zotero_client(settings)

    stats = {
        "created": 0,
        "updated": 0,
        "skipped": 0,
        "errors": 0,
        "attachments_downloaded": 0,
        "error_details": [],
    }

    # Determine what to fetch
    kwargs = {"format": "csljson"}
    if not full and settings.zotero_last_sync_version > 0:
        kwargs["since"] = settings.zotero_last_sync_version
        logger.info(
            "Incremental sync: fetching items since version %d",
            settings.zotero_last_sync_version,
        )
    else:
        logger.info("Full sync: fetching all items")

    # Fetch ONLY top-level items in CSL-JSON format.
    # zot.top() excludes child items (attachments, notes) so each Zotero
    # entry becomes exactly one Source.
    #
    # NOTE: pyzotero's everything() breaks with format='csljson' because
    # csljson returns {"items": [...]}, and everything() iterates dict keys.
    # We paginate manually instead.
    try:
        items = []
        # Capture the library watermark before pagination and attachment requests.
        # Later edits will then be picked up by the next incremental run.
        new_version = zot.last_modified_version() if not dry_run else None
        result = zot.top(**kwargs)
        if isinstance(result, dict):
            items.extend(result.get("items", []))
        else:
            items.extend(result)

        while zot.links.get("next"):
            result = zot.follow()
            if isinstance(result, dict):
                items.extend(result.get("items", []))
            else:
                items.extend(result)
    except Exception as e:
        logger.exception("Failed to fetch items from Zotero")
        stats["errors"] += 1
        stats["error_details"].append(f"Fetch failed: {e}")
        return stats

    logger.info("Fetched %d top-level items from Zotero", len(items))

    # Get existing keys for collision avoidance
    from engine.models import CitationAlias

    existing_keys = set(Source.all_objects.values_list("citation_key", flat=True))
    existing_keys.update(CitationAlias.objects.values_list("key", flat=True))
    stats["conflicts"] = 0

    for item in items:
        try:
            source = _process_zotero_item(
                item,
                existing_keys,
                stats,
                dry_run,
                settings.library_scope,
                download_attachments,
            )

            # Download PDF attachments for this source
            if source and download_attachments and not dry_run:
                _download_attachments(zot, source, stats)

        except Exception as e:
            stats["errors"] += 1
            item_id = item.get("id", "unknown") if isinstance(item, dict) else "unknown"
            stats["error_details"].append(f"Item {item_id}: {e}")
            logger.exception("Error processing Zotero item %s", item_id)

    # Update sync version
    if not dry_run and stats["errors"] == 0:
        try:
            from django.core.cache import cache

            SiteSettings.objects.filter(
                pk=1,
                zotero_library_id=settings.zotero_library_id,
                zotero_library_type=settings.zotero_library_type,
                zotero_last_sync_version__lte=new_version,
            ).update(
                zotero_last_sync_version=new_version,
                zotero_last_sync_at=timezone.now(),
            )
            cache.delete("site_settings")
        except Exception:
            stats["errors"] += 1
            logger.exception("Failed to update sync version")

    return stats


def _process_zotero_item(
    csl_item: dict,
    existing_keys: set,
    stats: dict,
    dry_run: bool,
    library: str,
    check_pdf: bool = True,
):
    """
    Process a single Zotero CSL-JSON item into a Source record.

    Returns the Source instance (for attachment downloading), or None.
    """
    from engine.bibliography.citation_keys import (
        generate_citation_key,
        resolve_collision,
    )
    from engine.models import Source

    item_id = csl_item.get("id") or ""

    # Check if we already have this Zotero item
    zotero_key = str(item_id)
    if not zotero_key:
        raise ValueError("Missing Zotero identity")
    matches = Source.all_objects.filter(zotero_key=zotero_key, zotero_library=library)
    try:
        existing = matches.get()
    except Source.DoesNotExist:
        existing = None

    if existing:
        # Update existing source (but never overwrite citation_key)
        if dry_run:
            stats["updated"] += 1
            return None

        return import_existing(existing, csl_item, stats, check_pdf=check_pdf)
    else:
        # Create new source
        if dry_run:
            stats["created"] += 1
            return None

        source = Source(zotero_library=library)
        _update_source_from_csl(source, csl_item)
        source.zotero_key = zotero_key
        source.zotero_raw = csl_item

        # Generate citation key
        base_key = generate_citation_key(
            authors=source.authors or [],
            issued_date=source.issued_date,
            title=source.title or "",
        )
        source.citation_key = resolve_collision(base_key, existing_keys)
        existing_keys.add(source.citation_key)

        source.save()
        stats["created"] += 1
        return source


def incoming_changes(source, incoming):
    """Compare the last reviewed remote copy with the next remote snapshot."""
    from engine.models import Source

    base = Source()
    proposed = Source()
    _update_source_from_csl(base, source.zotero_raw or {})
    _update_source_from_csl(proposed, incoming)
    fields = (
        "title",
        "source_type",
        "authors",
        "editors",
        "translators",
        "container_title",
        "publisher",
        "publisher_place",
        "volume",
        "issue",
        "page",
        "edition",
        "issued_date",
        "accessed_date",
        "doi",
        "isbn",
        "issn",
        "url",
        "abstract",
        "language",
    )
    for field in fields:
        local = getattr(source, field)
        previous = getattr(base, field)
        remote = getattr(proposed, field)
        if remote == local or (source.zotero_raw and remote == previous):
            continue
        if not source.zotero_raw and not remote:
            continue
        yield {
            "name": field,
            "local": local,
            "remote": remote,
            "previous": previous,
            "conflict": local != previous if source.zotero_raw else bool(local),
        }


@transaction.atomic
def import_existing(source, incoming, stats, *, check_pdf=True):
    from engine.models import Source, ZoteroProposal

    current = (
        Source.objects.select_for_update()
        .filter(
            pk=source.pk,
            zotero_key=source.zotero_key,
            zotero_library=source.zotero_library,
        )
        .first()
    )
    if not current:
        stats["skipped"] = stats.get("skipped", 0) + 1
        return None
    changes = list(incoming_changes(current, incoming))
    if any(c["conflict"] for c in changes):
        ZoteroProposal.objects.update_or_create(
            source=current,
            defaults={
                "incoming": incoming,
                "check_pdf": check_pdf and not current.files.exists(),
            },
        )
        stats["conflicts"] = stats.get("conflicts", 0) + 1
        return None
    for change in changes:
        setattr(current, change["name"], change["remote"])
    current.zotero_raw = incoming
    current.full_clean()
    current.save()
    ZoteroProposal.objects.filter(source=current).delete()
    stats["updated"] = stats.get("updated", 0) + 1
    return current


def _download_attachments(zot, source, stats: dict) -> None:
    """
    Download PDF attachments from Zotero for a source.

    Checks child items of the Zotero item for PDF attachments. If found,
    downloads the first PDF and stores it as a SourceFile row (provenance
    "zotero"). Skips if the source already has any archived files.
    SourceFile.save() handles SHA-256 hashing and cross-source dedup —
    identical bytes reuse the stored object instead of uploading a copy.
    """
    from engine.models import SourceFile, SourceFileProvenance

    def count(key):
        stats[key] = stats.get(key, 0) + 1

    def set_issue(reason):
        # Keep the retry queue independent of run history. Never assign an
        # earlier library item's error to a different or now-archived work.
        query = type(source).objects.filter(
            pk=source.pk,
            zotero_key=source.zotero_key,
            zotero_library=source.zotero_library,
        )
        if reason:
            query = query.filter(files__isnull=True)
        query.exclude(zotero_pdf_issue=reason).update(zotero_pdf_issue=reason)

    def failed(stage):
        set_issue(stage)
        count("errors")
        count("attachments_failed")
        count(f"attachments_{stage}_failed")
        stats.setdefault("error_details", []).append(
            f"{source.citation_key}: PDF {stage} failed. Retry selected sources."
        )
        logger.warning("Zotero PDF %s failed for source %s", stage, source.pk)

    if source.files.exists() or not source.zotero_key:
        set_issue("")
        count("attachments_skipped")
        return

    try:
        children = zot.children(api_item_key(source.zotero_key))
    except Exception:
        failed("lookup")
        return

    for child in children:
        data = child.get("data", {})
        content_type = data.get("contentType", "")
        item_type = data.get("itemType", "")

        # Only download PDF attachments (not snapshots, notes, links)
        if item_type != "attachment" or content_type != "application/pdf":
            continue

        child_key = child.get("key", "")
        if not child_key:
            failed("transfer")
            return

        try:
            # pyzotero's file() returns the raw file content as bytes
            pdf_content = zot.file(child_key)
            if not pdf_content:
                failed("transfer")
                return

            # Build a filename
            filename = data.get("filename", f"{source.citation_key}.pdf")
            if not filename.lower().endswith(".pdf"):
                filename += ".pdf"

            source_file = SourceFile(
                source=source,
                provenance=SourceFileProvenance.ZOTERO,
                original_filename=filename,
                # Assigned (not .save()d) so the upload happens at model save,
                # after hashing — a dedup hit skips the upload entirely.
                file=ContentFile(pdf_content, name=filename),
            )
            with transaction.atomic():
                # Another sync may have finished this transfer while we fetched.
                current = (
                    type(source)
                    .objects.select_for_update()
                    .filter(
                        pk=source.pk,
                        zotero_key=source.zotero_key,
                        zotero_library=source.zotero_library,
                    )
                    .first()
                )
                if not current or current.files.exists():
                    count("attachments_skipped")
                    return
                source_file.save()
                set_issue("")

            count("attachments_downloaded")
            logger.info(
                "Downloaded PDF for %s (%s, %d bytes)",
                source.citation_key,
                filename,
                len(pdf_content),
            )

        except Exception:
            failed("transfer")
        return  # Only try the first PDF, so retries never substitute another file.

    set_issue("unavailable")
    count("attachments_unavailable")


def _update_source_from_csl(source, csl_item: dict) -> None:
    """Map CSL-JSON fields onto a Source instance."""
    source.title = csl_item.get("title", "") or ""
    source.source_type = csl_item.get("type", "document")
    source.authors = csl_item.get("author", [])
    source.editors = csl_item.get("editor", [])
    source.translators = csl_item.get("translator", [])
    source.container_title = csl_item.get("container-title", "")
    source.publisher = csl_item.get("publisher", "")
    source.publisher_place = csl_item.get("publisher-place", "")
    source.volume = csl_item.get("volume", "")
    source.issue = csl_item.get("issue", "")
    source.page = csl_item.get("page", "")
    source.edition = csl_item.get("edition", "")
    source.issued_date = csl_item.get("issued")
    source.accessed_date = csl_item.get("accessed")
    source.doi = csl_item.get("DOI", "")
    source.isbn = csl_item.get("ISBN", "")
    source.issn = csl_item.get("ISSN", "")
    source.url = csl_item.get("URL", "")
    source.abstract = csl_item.get("abstract", "")
    source.language = csl_item.get("language", "en")
    source.note = csl_item.get("note", "")
    source.csl_json = csl_item

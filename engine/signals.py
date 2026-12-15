"""
Signal handlers for the engine app.

Handles automatic updates for internal links when posts are saved or deleted,
and cache invalidation for citation formatting.
"""

import logging

from django.conf import settings
from django.db.models.signals import (
    m2m_changed,
    post_delete,
    post_save,
    pre_delete,
    pre_save,
)
from django.dispatch import receiver

from engine.links.extractor import update_post_links
from engine.models import (
    Asset,
    InternalLink,
    PageAsset,
    Post,
    PostAsset,
    PostCitation,
    Source,
    SourceFile,
    Tag,
)

logger = logging.getLogger(__name__)


@receiver(post_save, sender=Post)
def update_internal_links_on_save(sender, instance, created, **kwargs):
    """
    Update InternalLink records when a post is saved.

    This signal handler:
    - Only processes published posts
    - Extracts internal links from markdown content
    - Creates/updates/deletes InternalLink records as needed

    Args:
        sender: The Post model class
        instance: The Post instance being saved
        created: Boolean indicating if this is a new post
        **kwargs: Additional keyword arguments
    """
    # Only process published posts
    # This avoids creating links for drafts that might change significantly
    if instance.status != Post.Status.PUBLISHED:
        logger.debug(
            f"Skipping link extraction for post '{instance.slug}' "
            f"(status: {instance.status})"
        )
        return

    # Skip if post is deleted
    if instance.is_deleted:
        logger.debug(f"Skipping link extraction for deleted post '{instance.slug}'")
        return

    # Extract and update links
    try:
        stats = update_post_links(instance)
        logger.info(
            f"Updated links for post '{instance.slug}': "
            f"{stats['links_created']} created, "
            f"{stats['links_updated']} updated, "
            f"{stats['links_deleted']} deleted"
        )

        if stats["links_failed"] > 0:
            logger.warning(
                f"Failed to resolve {stats['links_failed']} links in post '{instance.slug}': "
                f"{', '.join(stats['failed_slugs'])}"
            )
    except Exception as e:
        logger.error(
            f"Error updating links for post '{instance.slug}': {str(e)}", exc_info=True
        )


@receiver(pre_delete, sender=Post)
def cleanup_internal_links_on_delete(sender, instance, **kwargs):
    """
    Clean up InternalLink records when a post is deleted.

    This handles both soft and hard deletes.
    For soft deletes, the InternalLink records are also soft-deleted.
    For hard deletes, the records are removed via CASCADE.

    Args:
        sender: The Post model class
        instance: The Post instance being deleted
        **kwargs: Additional keyword arguments
    """
    # Check if this is a soft delete or hard delete
    # Soft delete: is_deleted flag will be set, but instance still exists in DB
    # Hard delete: instance will be removed from DB

    if instance.is_deleted:
        # This is already soft-deleted, now doing hard delete
        logger.info(
            f"Hard deleting post '{instance.slug}' "
            f"- InternalLink records will be CASCADE deleted"
        )
    else:
        # This is a soft delete
        # The InternalLink.source_post and target_post foreign keys will handle this
        # via CASCADE, but we should log it
        logger.info(
            f"Soft deleting post '{instance.slug}' "
            f"- related InternalLink records will be handled by CASCADE"
        )


@receiver(pre_save, sender=Source)
def flag_source_url_for_archival(sender, instance, **kwargs):
    old = (
        Source.all_objects.filter(pk=instance.pk)
        .values("url", "archive_consent")
        .first()
        if instance.pk
        else None
    )
    if old and old["url"] != instance.url:
        instance.archive_consent = False
        instance.url_archive = ""
        instance.url_status = "unchecked"
        instance.url_last_checked = None
        instance.url_check_count = 0
    instance._url_needs_archival = instance.archive_consent and (
        not old or not old["archive_consent"]
    )


def schedule_archive(pk):
    from django.db import transaction

    def enqueue():
        from engine.bibliography.tasks import archive_source_url

        source = Source.objects.filter(pk=pk).first()
        if source and source.may_archive:
            archive_source_url.delay(pk)

    if settings.WAYBACK_AUTO_SUBMIT:
        transaction.on_commit(enqueue, robust=True)


@receiver(post_save, sender=PostCitation)
def archive_new_citation(sender, instance, created, **kwargs):
    if created:
        schedule_archive(instance.source_id)


@receiver(post_save, sender=Source)
def archive_source_url_on_save(sender, instance, **kwargs):
    if getattr(instance, "_url_needs_archival", False):
        schedule_archive(instance.pk)


@receiver(post_save, sender=Source)
def update_source_search_vector(sender, instance, **kwargs):
    """
    Keep Source.search_vector fresh after every save.

    Uses queryset .update() (no signals, no save() side effects). Weighting
    mirrors posts: identity fields A, provenance B, descriptive text C.
    """
    from engine.models.source import source_search_vector

    Source.all_objects.filter(pk=instance.pk).update(
        search_vector=source_search_vector()
    )


@receiver(post_save, sender=SourceFile)
def handle_source_file_save(sender, instance, created, **kwargs):
    """
    On archive-file changes: refresh the parent Source's search vector and
    enqueue text extraction for new/replaced files (flag set by
    SourceFile.save()). Extraction is enqueued on commit so the worker
    can't race an uncommitted row.
    """
    from django.db import transaction

    from engine.models.source import source_search_vector

    Source.all_objects.filter(pk=instance.source_id).update(
        search_vector=source_search_vector()
    )

    if not getattr(instance, "_needs_extraction", False):
        return
    instance._needs_extraction = False

    def _enqueue(pk=instance.pk):
        from engine.bibliography.tasks import extract_source_file_text

        try:
            extract_source_file_text.delay(pk)
        except Exception as exc:  # broker unreachable, etc.
            logger.warning(
                "Could not enqueue text extraction for source file %s: %s", pk, exc
            )

    transaction.on_commit(_enqueue)


@receiver(post_delete, sender=SourceFile)
def refresh_source_vector_on_file_delete(sender, instance, **kwargs):
    """Drop deleted file text from the parent Source's search vector."""
    from engine.models.source import source_search_vector

    Source.all_objects.filter(pk=instance.source_id).update(
        search_vector=source_search_vector()
    )


@receiver(post_save, sender=SourceFile)
@receiver(post_delete, sender=SourceFile)
def rerender_citing_posts_on_file_change(sender, instance, **kwargs):
    """
    Re-render posts citing this file's source.

    The [PDF]/[DOC]-style file links are baked into each citing post's cached
    bibliography HTML at render time, so uploading, replacing, deleting, or
    un-publicizing an archive file must queue a derived-content re-render —
    otherwise the change never reaches readers (the same gap the annotation
    flow closes via the post admin's save_related hook). Enqueued on commit
    so the worker can't race the uncommitted file row.
    """
    from engine.render_queue import refresh_source

    refresh_source(instance.source_id)


@receiver(post_save, sender=Source)
def source_edited(sender, instance, created, **kwargs):
    if not created:
        from engine.render_queue import refresh_source

        refresh_source(instance.pk)


@receiver(post_save, sender=PostCitation)
def annotation_edited(sender, instance, created, update_fields=None, **kwargs):
    if not created and (update_fields is None or "annotation" in update_fields):
        from engine.render_queue import request_render

        request_render(instance.post_id, clear=True)


@receiver(m2m_changed, sender=Post.co_authors.through)
def byline_changed(sender, instance, action, reverse, pk_set, **kwargs):
    from engine.render_queue import request_render

    if reverse and action == "pre_clear":
        instance._byline_ids = list(
            Post.objects.filter(co_authors=instance).values_list("pk", flat=True)
        )
    if action in {"post_add", "post_remove", "post_clear"}:
        for pk in (
            (pk_set or getattr(instance, "_byline_ids", ()))
            if reverse
            else [instance.pk]
        ):
            request_render(pk)


@receiver(post_save, sender="engine.PostFurtherReading")
@receiver(post_delete, sender="engine.PostFurtherReading")
@receiver(post_save, sender=PostAsset)
@receiver(post_delete, sender=PostAsset)
def attachment_changed(sender, instance, **kwargs):
    from engine.render_queue import request_render

    request_render(instance.post_id, clear=True)


@receiver(post_save, sender=Asset)
def asset_edited(sender, instance, created, update_fields=None, **kwargs):
    if not created and (
        not update_fields
        or set(update_fields)
        & {
            "alt_text",
            "caption",
            "file",
            "status",
            "title",
            "key",
            "is_public",
            "permissions",
            "is_deleted",
        }
    ):
        from engine.tasks import _rerender_posts_referencing_asset

        _rerender_posts_referencing_asset(instance)


# NOTE: Previous handlers update_backlinks_when_slug_changes and
# rebuild_links_on_publish were removed — they re-queried the database inside
# post_save (after the row was already written), so the "old vs new" comparison
# always saw identical values and never triggered.  Link building for published
# posts is already handled by update_internal_links_on_save above.


def _enqueue_similarity(post_id: int) -> None:
    if not post_id:
        return
    from engine.tasks import recompute_similarity_for_post

    try:
        recompute_similarity_for_post.delay(post_id)
    except Exception as exc:  # broker unreachable, etc.
        logger.warning(
            "Could not enqueue similarity recompute for post %s: %s", post_id, exc
        )


@receiver(post_save, sender=Post)
def recompute_similarity_on_post_save(sender, instance, **kwargs):
    """
    Registered AFTER update_internal_links_on_save so InternalLink state
    is fresh when the recompute task runs.
    """
    if instance.is_deleted or instance.status != Post.Status.PUBLISHED:
        return
    _enqueue_similarity(instance.pk)


@receiver(m2m_changed, sender=Post.tags.through)
@receiver(m2m_changed, sender=Post.categories.through)
def recompute_similarity_on_taxonomy_change(sender, instance, action, **kwargs):
    if action not in {"post_add", "post_remove", "post_clear"}:
        return
    if not isinstance(instance, Post):
        return
    _enqueue_similarity(instance.pk)


@receiver(post_save, sender=InternalLink)
@receiver(post_delete, sender=InternalLink)
def recompute_similarity_on_link_change(sender, instance, **kwargs):
    _enqueue_similarity(instance.source_post_id)
    _enqueue_similarity(instance.target_post_id)


@receiver(post_save, sender=PostCitation)
@receiver(post_delete, sender=PostCitation)
def recompute_similarity_on_citation_change(sender, instance, **kwargs):
    _enqueue_similarity(instance.post_id)


# ---------------------------------------------------------------------------
# Denormalized usage-count reconciliation
# ---------------------------------------------------------------------------
# ``Asset.usage_count`` and ``Tag.usage_count`` are caches. Keep them fresh on
# the relationship changes that affect them, so the values stay correct without
# operators running the manual "recompute usage counts" admin actions (which
# remain as a backstop). Updates use ``.update()`` to avoid triggering model
# ``save()`` side effects (e.g. Asset file handling).


@receiver(post_save, sender=PostAsset)
@receiver(post_delete, sender=PostAsset)
@receiver(post_save, sender=PageAsset)
@receiver(post_delete, sender=PageAsset)
def sync_asset_usage_count(sender, instance, **kwargs):
    """Recompute Asset usage across posts and pages."""
    asset_id = instance.asset_id
    if not asset_id:
        return
    Asset.all_objects.filter(pk=asset_id).update(
        usage_count=(
            PostAsset.objects.filter(asset_id=asset_id).count()
            + PageAsset.objects.filter(asset_id=asset_id).count()
        )
    )


@receiver(m2m_changed, sender=Post.tags.through)
def sync_tag_usage_counts(sender, instance, action, reverse, pk_set, **kwargs):
    """Recompute usage_count for tags whose post membership just changed."""
    if action not in {"post_add", "post_remove", "post_clear"}:
        return
    if action == "post_clear":
        # pk_set is None on clear; clears are rare, so recompute all tags.
        tag_ids = list(Tag.objects.values_list("pk", flat=True))
    elif reverse:
        # instance is a Tag; only it changed.
        tag_ids = [instance.pk]
    else:
        # instance is a Post; pk_set holds the changed tag ids.
        tag_ids = list(pk_set or [])
    for tag_id in tag_ids:
        Tag.objects.filter(pk=tag_id).update(
            usage_count=Post.objects.filter(tags=tag_id).count()
        )

"""
Celery tasks for asynchronous asset processing.

These tasks handle:
- Metadata extraction (EXIF, audio tags, document info)
- Image rendition generation
- Video processing (future)

To use Celery, you need to:
1. Install celery: pip install celery redis
2. Configure celery in settings.py
3. Run celery worker: celery -A ATProject worker -l info
"""

import logging
import time

from celery import shared_task

# Celery autodiscovers engine.tasks, but bibliography is a subpackage,
# not an installed Django app. Register its jobs in fresh workers too.
from engine.bibliography import tasks as bibliography_tasks  # noqa: F401

logger = logging.getLogger(__name__)


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=5,
    retry_kwargs={"max_retries": 3},
)
def slow_add(self, x: int, y: int) -> int:
    time.sleep(2)
    return x + y


@shared_task
def extract_metadata_async(asset_id):
    """
    Extract comprehensive metadata from an asset asynchronously.

    This task extracts:
    - EXIF data from images (camera settings, GPS, etc.)
    - Audio metadata (artist, album, genre, etc.)
    - Document metadata (author, subject, page count, etc.)
    - Color information from images

    Args:
        asset_id: Primary key of the Asset instance

    Returns:
        Dict with extraction results
    """
    from .metadata_extractor import extract_all_metadata
    from .models import Asset

    try:
        asset = Asset.objects.get(pk=asset_id)
    except Asset.DoesNotExist:
        return {"success": False, "error": f"Asset {asset_id} not found"}

    try:
        metadata = extract_all_metadata(asset)

        if metadata:
            return {
                "success": True,
                "asset_key": asset.key,
                "fields_extracted": _count_filled_fields(metadata),
            }
        else:
            return {
                "success": True,
                "asset_key": asset.key,
                "fields_extracted": 0,
                "message": "No metadata extracted (may be unsupported file type)",
            }

    except Exception as e:
        return {
            "success": False,
            "asset_key": asset.key,
            "error": str(e),
        }


@shared_task(
    # AVIF encoding at 5 widths + 2 social crops is CPU-heavy; the global
    # 5-min default can clip on multi-megapixel originals.
    soft_time_limit=900,
    time_limit=960,
)
def generate_renditions_async(asset_id, widths=None, formats=None):
    """
    Generate responsive image renditions asynchronously.

    Args:
        asset_id: Primary key of the Asset instance
        widths: List of widths to generate (default: [400, 800, 1200, 1600])
        formats: List of formats (default: ['auto'])

    Returns:
        Dict with generation results
    """
    from .models import Asset
    from .utils import generate_asset_renditions

    try:
        asset = Asset.objects.get(pk=asset_id)
    except Asset.DoesNotExist:
        return {"success": False, "error": f"Asset {asset_id} not found"}

    if asset.asset_type != "image":
        return {
            "success": False,
            "asset_key": asset.key,
            "error": "Asset is not an image",
        }

    try:
        renditions = generate_asset_renditions(asset, widths=widths, formats=formats)

        # Renditions are baked into cached post HTML as srcset at render
        # time, so completing new ones must re-render referencing posts —
        # otherwise published pages keep serving the original file until
        # some unrelated save. (Same pattern as source-archive changes.)
        if renditions:
            _rerender_posts_referencing_asset(asset)

        return {
            "success": True,
            "asset_key": asset.key,
            "renditions_generated": len(renditions),
        }

    except Exception as e:
        return {
            "success": False,
            "asset_key": asset.key,
            "error": str(e),
        }


def _rerender_posts_referencing_asset(asset):
    """Queue derived-content re-renders for posts embedding this asset.

    Covers attachment rows (which also cover ``@alias`` references, since
    aliases require attachment) and global ``@asset:key`` references from
    unattached posts.
    """
    from engine.media_refresh import refresh_assets

    refresh_assets([asset.pk])


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=5,
    retry_kwargs={"max_retries": 3},
)
def extract_video_poster_async(self, asset_id):
    """
    Extract a poster frame for a video asset and populate LQIP/colour
    metadata from it.

    Fast-ish (single ffmpeg frame grab + PIL re-encode) so it's safe to
    queue alongside the slower transcoding task.
    """
    from .models import Asset
    from .video_pipeline import extract_poster

    try:
        asset = Asset.objects.get(pk=asset_id)
    except Asset.DoesNotExist:
        return {"success": False, "error": f"Asset {asset_id} not found"}

    if asset.asset_type != "video":
        return {
            "success": False,
            "asset_key": asset.key,
            "error": "Asset is not a video",
        }

    try:
        rendition = extract_poster(asset)
    except Exception as exc:
        return {
            "success": False,
            "asset_key": asset.key,
            "error": str(exc),
        }

    return {
        "success": rendition is not None,
        "asset_key": asset.key,
        "rendition_id": str(rendition.id) if rendition else None,
    }


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=30,
    retry_kwargs={"max_retries": 2},
    soft_time_limit=1800,
    time_limit=1900,
)
def generate_video_renditions_async(self, asset_id, resolutions=None):
    """
    Transcode a video asset into MP4 + WebM renditions at the requested
    resolutions. Long-running: VP9 1080p on a multi-minute clip can take
    tens of minutes, hence the wide ``time_limit``.
    """
    from .models import Asset
    from .video_pipeline import generate_video_renditions

    try:
        asset = Asset.objects.get(pk=asset_id)
    except Asset.DoesNotExist:
        return {"success": False, "error": f"Asset {asset_id} not found"}

    if asset.asset_type != "video":
        return {
            "success": False,
            "asset_key": asset.key,
            "error": "Asset is not a video",
        }

    kwargs = {}
    if resolutions:
        kwargs["resolutions"] = tuple(int(r) for r in resolutions)

    try:
        renditions = generate_video_renditions(asset, **kwargs)
    except Exception as exc:
        return {
            "success": False,
            "asset_key": asset.key,
            "error": str(exc),
        }

    return {
        "success": True,
        "asset_key": asset.key,
        "renditions_generated": len(renditions),
    }


@shared_task(soft_time_limit=1800, time_limit=1860)
def bulk_extract_metadata(asset_ids):
    """
    Extract metadata for multiple assets in bulk.

    This is useful for admin actions or migrations.

    Args:
        asset_ids: List of asset primary keys

    Returns:
        Dict with bulk extraction results
    """
    from .metadata_extractor import extract_all_metadata
    from .models import Asset

    results = {
        "total": len(asset_ids),
        "successful": 0,
        "failed": 0,
        "skipped": 0,
        "errors": [],
    }

    for asset_id in asset_ids:
        try:
            asset = Asset.objects.get(pk=asset_id)
            metadata = extract_all_metadata(asset)

            if metadata:
                results["successful"] += 1
            else:
                results["skipped"] += 1

        except Asset.DoesNotExist:
            results["failed"] += 1
            results["errors"].append(f"Asset {asset_id} not found")
        except Exception as e:
            results["failed"] += 1
            results["errors"].append(f"Asset {asset_id}: {str(e)}")

    return results


@shared_task(soft_time_limit=3600, time_limit=3660)
def bulk_generate_renditions(asset_ids, widths=None, formats=None):
    """
    Generate renditions for multiple assets in bulk.

    Args:
        asset_ids: List of asset primary keys
        widths: List of widths to generate
        formats: List of formats

    Returns:
        Dict with bulk generation results
    """
    from .models import Asset
    from .utils import generate_asset_renditions

    results = {
        "total": len(asset_ids),
        "successful": 0,
        "failed": 0,
        "skipped": 0,
        "total_renditions": 0,
        "errors": [],
    }

    for asset_id in asset_ids:
        try:
            asset = Asset.objects.get(pk=asset_id)

            if asset.asset_type != "image":
                results["skipped"] += 1
                continue

            renditions = generate_asset_renditions(
                asset, widths=widths, formats=formats
            )
            results["successful"] += 1
            results["total_renditions"] += len(renditions)

        except Asset.DoesNotExist:
            results["failed"] += 1
            results["errors"].append(f"Asset {asset_id} not found")
        except Exception as e:
            results["failed"] += 1
            results["errors"].append(f"Asset {asset_id}: {str(e)}")

    return results


@shared_task
def publish_scheduled_posts(post_ids=None):
    """
    Transition scheduled posts to published when their published_at time has passed.

    Controlled by SiteSettings.enable_scheduled_publishing — exits immediately
    when disabled to save resources. Designed to run every minute via Celery Beat.
    """
    from django.utils import timezone

    from .models import Post, SiteSettings

    settings = SiteSettings.load()
    if not settings.enable_scheduled_publishing:
        return {"skipped": True, "reason": "Scheduled publishing is disabled."}

    now = timezone.now()
    due = Post.objects.filter(
        status=Post.Status.SCHEDULED,
        published_at__lte=now,
    )
    if post_ids is not None:
        due = due.filter(pk__in=post_ids)
    from django.core.exceptions import ValidationError
    from django.db import transaction

    from .render_queue import request_render

    published = []
    blocked = 0
    for pk in due.order_by("pk").values_list("pk", flat=True):
        with transaction.atomic():
            post = due.select_for_update().filter(pk=pk).first()
            if not post:
                continue
            try:
                if post.expire_at and post.expire_at <= now:
                    raise ValidationError("Expiration time has passed.")
                post.validate_research()
            except ValidationError as error:
                Post.objects.filter(pk=pk).update(
                    schedule_attempt=now,
                    schedule_problem=" ".join(error.messages)[:500],
                )
                blocked += 1
                continue
            post.status = Post.Status.PUBLISHED
            Post.objects.filter(pk=pk).update(
                status=post.status,
                published_by_id=post.published_by_id or post.scheduled_by_id,
                automatic_publication=now,
                schedule_problem="",
                schedule_attempt=now,
            )
            request_render(pk)
            published.append(post)
    due = published
    # A bulk .update() flips the status efficiently but fires no post_save
    # signal, so the InternalLink/similarity handlers (which only run for
    # PUBLISHED posts) never see these posts go live — they would otherwise have
    # no backlinks or similarity until a manual re-save. Extract links and
    # enqueue similarity now that each post is published. The rendered HTML was
    # refreshed separately for the public edition.
    from .links.extractor import update_post_links
    from .signals import _enqueue_similarity

    for post in due:
        try:
            update_post_links(post)
        except Exception:
            logger.exception(
                "Link extraction failed for auto-published post %s", post.pk
            )
        _enqueue_similarity(post.pk)

    return {"success": not blocked, "published": len(due), "blocked": blocked}


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=5,
    retry_kwargs={"max_retries": 3},
)
def update_post_derived_content(self, post_id: int):
    """
    Renders markdown and extracts TOC for a Post asynchronously.

    This is called after a Post is saved to offload slow processing.
    Also updates the search vector for full-text search.
    """
    from django.core.cache import cache
    from django.db import transaction

    from .markdown.extensions.toc_extractor import extract_toc_from_html
    from .markdown.renderer import render_markdown
    from .models import Post

    post = Post.objects.filter(pk=post_id).first()
    if not post:
        return {"success": False, "error": "Post unavailable"}
    marker = render_marker(post.pk, post.render_generation)
    # A generation check is the authority. Locks only reduce redundant work.
    lock = (
        cache.lock(f"task:update_post:{post_id}", timeout=330)
        if hasattr(cache, "lock")
        else None
    )
    if lock and not lock.acquire(blocking=False):
        raise self.retry(countdown=5, max_retries=5)
    try:
        _mark_render_activity(cache, marker, True)
        context = {"post": post}
        html = render_markdown(post.content_markdown or "", context=context)
        if context.get("citation_fallback"):
            raise RuntimeError("Citation formatter unavailable")
        toc = extract_toc_from_html(html)
        abstract = (
            render_markdown(post.abstract, context={"is_abstract": True})
            if post.abstract
            else ""
        )
        from .search.passages import extract_document, post_vector, store_document

        document = extract_document(html)
        search_vector = post_vector(document)

        from .bibliography.extractor import update_post_citations

        with transaction.atomic():
            updated = Post.objects.filter(
                pk=post_id, render_generation=post.render_generation
            ).update(
                table_of_contents=toc,
                search_vector=search_vector,
                content_html_cached=html,
                abstract_html=abstract,
                render_pending=False,
                render_pending_since=None,
            )
            if not updated:
                return {"success": False, "superseded": True}
            from engine.models import RenderFailure

            RenderFailure.objects.filter(post_id=post_id).delete()
            store_document(post, document)
            if "resolved_citations" in context:
                update_post_citations(post, context["resolved_citations"])
            if post.is_published and post.visibility == Post.Visibility.PUBLIC:
                from .models import PublishedEdition

                PublishedEdition.objects.get_or_create(
                    post=post,
                    generation=post.render_generation,
                    defaults={
                        "snapshot": {
                            "title": post.title,
                            "version": post.version,
                            "subtitle": post.subtitle,
                            "abstract": post.abstract,
                            "byline": [
                                u.get_full_name() or u.username
                                for u in [post.author, *post.co_authors.all()]
                            ],
                            "reviewer": post.last_edited_by_id,
                            "correction": post.correction,
                            "evidence_note": post.evidence_note,
                            "evidence": context.get("evidence", {}),
                            "figures": list(
                                post.post_assets.values(
                                    "asset__key",
                                    "asset__id",
                                    "asset__alt_text",
                                    "custom_alt_text",
                                    "custom_caption",
                                    "source_locator",
                                    "figure_credit",
                                    "reuse_terms",
                                    "long_description",
                                    "comparison",
                                    "invert_in_dark",
                                )
                            ),
                        }
                    },
                )

        return {"success": True, "post_id": post_id}
    except Exception as exc:
        from .models import RenderFailure

        with transaction.atomic():
            if (
                Post.objects.select_for_update()
                .filter(pk=post_id, render_generation=post.render_generation)
                .exists()
            ):
                # Do not erase a manual retry timestamp when this generation fails again.
                failure, _ = RenderFailure.objects.select_for_update().get_or_create(
                    post_id=post_id,
                    defaults={
                        "generation": post.render_generation,
                        "reason": type(exc).__name__,
                    },
                )
                if failure.generation != post.render_generation:
                    failure.retry_at = None
                failure.generation = post.render_generation
                failure.reason = type(exc).__name__
                failure.save()
        raise
    finally:
        _mark_render_activity(cache, marker, False)
        if lock:
            lock.release()


def _mark_render_activity(cache, key, active):
    try:
        if active:
            cache.set(key, True, timeout=330)
        else:
            cache.delete(key)
    except Exception:
        logger.warning("Render activity indicator unavailable")


def render_marker(pk, generation):
    return f"rendering:{pk}:{generation}"


@shared_task
def flush_views():
    from .impressions import flush

    return flush()


@shared_task
def recover_pending_renders():
    from django.db.models import F, Q
    from django.utils import timezone

    from .models import Post
    from .render_queue import dispatch

    pending = Post.objects.filter(render_pending=True)
    failed = Q(render_failure__generation=F("render_generation"))
    # Leave room for fresh saves even with a large backlog of recurring failures.
    cutoff = timezone.now() - timezone.timedelta(hours=6)
    retries = (
        pending.filter(failed, render_failure__failed_at__lt=cutoff)
        .filter(
            Q(render_failure__retry_at=None) | Q(render_failure__retry_at__lt=cutoff)
        )
        .order_by("render_failure__failed_at", "pk")
    )
    retry_ids = list(retries.values_list("pk", flat=True)[:20])
    fresh = pending.exclude(failed).order_by("updated_at", "pk")
    for pk in fresh.values_list("pk", flat=True)[: 100 - len(retry_ids)]:
        dispatch(pk)
    for pk in retry_ids:
        dispatch(pk)


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=5,
    retry_kwargs={"max_retries": 3},
    soft_time_limit=900,
    time_limit=960,
)
def recompute_similarity_for_post(self, post_id: int):
    """
    Recompute PostSimilarity rows anchored at ``post_id``.

    Runs the similarity algorithm for the post against the candidate pool
    and replaces its outgoing rows atomically. Skipped if the post is
    soft-deleted or not published. Uses a short-lived cache lock to
    debounce burst saves.
    """
    from django.core.cache import cache
    from django.db import transaction

    from .models import Post, PostSimilarity
    from .similarity import MIN_SCORE_DEFAULT, compute_similar_posts

    lock = cache.lock(f"task:similarity:{post_id}", timeout=180)
    if not lock.acquire(blocking=False):
        return {
            "success": False,
            "error": f"Post {post_id} similarity recompute already in flight.",
        }

    try:
        try:
            post = Post.objects.get(pk=post_id)
        except Post.DoesNotExist:
            return {"success": False, "error": f"Post {post_id} not found."}

        if post.is_deleted or post.status != Post.Status.PUBLISHED:
            # Still clear outgoing rows so stale suggestions disappear.
            with transaction.atomic():
                PostSimilarity.objects.filter(source_post_id=post_id).delete()
            return {
                "success": True,
                "post_id": post_id,
                "rows": 0,
                "message": "Post is unpublished or deleted; cleared rows.",
            }

        scored = compute_similar_posts(post, limit=50, min_score=MIN_SCORE_DEFAULT)
        rows = [
            PostSimilarity(
                source_post_id=post_id,
                target_post_id=c.pk,
                score=c.similarity_score,
                components=c.similarity_components.as_dict(),
            )
            for c in scored
        ]

        with transaction.atomic():
            PostSimilarity.objects.filter(source_post_id=post_id).delete()
            if rows:
                PostSimilarity.objects.bulk_create(rows)

        return {
            "success": True,
            "post_id": post_id,
            "rows": len(rows),
        }
    finally:
        lock.release()


@shared_task(soft_time_limit=1800, time_limit=1860)
def rebuild_search_vectors():
    """
    Rebuild search vectors for all posts and sources.

    Useful after migrations or bulk imports. Run via:
        python manage.py shell -c "from engine.tasks import rebuild_search_vectors; rebuild_search_vectors.delay()"

    Returns:
        Dict with rebuild results
    """
    from .models import Post, Source
    from .models.source import source_search_vector
    from .search.passages import reindex

    updated = 0
    for post in Post.objects.only(
        "pk", "render_generation", "content_html_cached", "render_pending"
    ).iterator(chunk_size=50):
        updated += reindex(post)

    # Update all sources (bibliography library)
    sources_updated = Source.all_objects.update(search_vector=source_search_vector())

    return {
        "success": True,
        "posts_updated": updated,
        "sources_updated": sources_updated,
        "message": (
            f"Rebuilt search vectors for {updated} posts and {sources_updated} sources."
        ),
    }


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=5,
    retry_kwargs={"max_retries": 3},
    # Hashing a multi-hundred-MB video file + ffprobe on it can run past the
    # 5-min global default; bump so large uploads don't silently fail.
    soft_time_limit=900,
    time_limit=960,
)
def finalize_presigned_upload(self, asset_id):
    """
    Process a directly-uploaded file after presigned upload confirmation.

    This task:
    - Verifies file exists in R2
    - Extracts dimensions (PIL for images, ffprobe for video)
    - Calculates file hash for deduplication
    - Calls extract_all_metadata()
    - Generates renditions for images
    - Sets status to 'ready'

    Args:
        asset_id: Primary key of the Asset instance

    Returns:
        Dict with processing results
    """
    from django.core.cache import cache

    from .metadata_extractor import extract_all_metadata
    from .models import Asset

    lock = cache.lock(f"task:finalize_upload:{asset_id}", timeout=300)
    if not lock.acquire(blocking=False):
        return {
            "success": False,
            "error": f"Asset {asset_id} is already being processed.",
        }

    try:
        asset = Asset.all_objects.get(pk=asset_id)
    except Asset.DoesNotExist:
        lock.release()
        return {"success": False, "error": f"Asset {asset_id} not found"}

    if asset.status != "processing":
        lock.release()
        return {
            "success": False,
            "error": f"Asset {asset_id} is not in processing state (current: {asset.status})",
        }

    try:
        # Verify file exists in R2
        from .api.presigned import verify_object_exists

        result = verify_object_exists(asset.file.name)
        if not result.get("exists"):
            asset.status = "failed"
            asset.save(update_fields=["status"])
            return {"success": False, "error": "File not found in storage"}

        # Update file size from actual storage
        if result.get("size"):
            asset.file_size = result["size"]

        # Sanitize SVG files to prevent stored XSS
        if asset.mime_type == "image/svg+xml":
            _sanitize_svg(asset)

        # Extract dimensions and other metadata based on asset type
        if asset.asset_type == "image":
            _extract_image_dimensions(asset)
        elif asset.asset_type == "video":
            _extract_video_metadata(asset)

        # Calculate file hash for deduplication
        _calculate_file_hash(asset)

        # Save dimension/hash updates
        asset.save(
            update_fields=[
                "file_size",
                "width",
                "height",
                "duration",
                "bitrate",
                "frame_rate",
                "file_hash",
            ]
        )

        # Extract extended metadata (EXIF, audio tags, etc.)
        try:
            extract_all_metadata(asset)
        except Exception as e:
            # Log but don't fail the whole task for metadata extraction issues
            import logging

            logging.getLogger(__name__).warning(
                f"Metadata extraction failed for {asset.key}: {e}"
            )

        # Mark as ready before kicking off renditions so downstream consumers
        # (and the renditions task itself) see a non-processing asset.
        asset.status = "ready"
        asset.save(update_fields=["status"])

        # Queue rendition generation in a separate task. This keeps finalize
        # fast and lets the renditions job retry independently.
        if asset.asset_type == "image":
            try:
                generate_renditions_async.delay(asset.pk)
            except Exception as e:
                import logging

                logging.getLogger(__name__).warning(
                    f"Failed to queue renditions for {asset.key}: {e}"
                )
        elif asset.asset_type == "video":
            # Poster first — it's fast and the enhancer can start using it
            # immediately, even while transcoding is still running.
            try:
                extract_video_poster_async.delay(asset.pk)
            except Exception as e:
                import logging

                logging.getLogger(__name__).warning(
                    f"Failed to queue poster extraction for {asset.key}: {e}"
                )
            try:
                generate_video_renditions_async.delay(asset.pk)
            except Exception as e:
                import logging

                logging.getLogger(__name__).warning(
                    f"Failed to queue video renditions for {asset.key}: {e}"
                )

        return {
            "success": True,
            "asset_id": asset.pk,
            "asset_key": asset.key,
            "status": "ready",
        }

    except Exception as e:
        # Mark asset as failed
        try:
            asset.status = "failed"
            asset.save(update_fields=["status"])
        except Exception:
            pass

        return {
            "success": False,
            "asset_id": asset_id,
            "error": str(e),
        }
    finally:
        lock.release()


def _extract_image_dimensions(asset):
    """Extract width and height from an image asset."""
    from PIL import Image

    from .storage_utils import open_field_file

    if asset.width and asset.height:
        return

    try:
        file_obj = open_field_file(asset.file)
        with Image.open(file_obj) as img:
            img.load()
            asset.width, asset.height = img.size
        try:
            file_obj.seek(0)
        except Exception:
            pass
    except Exception as e:
        import logging

        logging.getLogger(__name__).warning(
            f"Failed to extract image dimensions for {asset.key}: {e}"
        )


def _extract_video_metadata(asset):
    """Extract dimensions, duration, bitrate, and frame rate from video."""
    import json
    import subprocess
    from datetime import timedelta
    from decimal import Decimal

    from .storage_utils import ensure_local_file

    try:
        with ensure_local_file(asset.file) as local_path:
            result = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "quiet",
                    "-print_format",
                    "json",
                    "-show_streams",
                    local_path,
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )

        if result.returncode == 0:
            data = json.loads(result.stdout)
            for stream in data.get("streams", []):
                if stream.get("codec_type") == "video":
                    if not asset.width:
                        asset.width = stream.get("width")
                    if not asset.height:
                        asset.height = stream.get("height")
                    if not asset.duration and stream.get("duration"):
                        duration_seconds = float(stream["duration"])
                        asset.duration = timedelta(seconds=duration_seconds)
                    if not asset.bitrate and stream.get("bit_rate"):
                        bitrate_bps = int(stream["bit_rate"])
                        asset.bitrate = bitrate_bps // 1000
                    if not asset.frame_rate and stream.get("r_frame_rate"):
                        frame_rate_str = stream["r_frame_rate"]
                        if "/" in frame_rate_str:
                            num, den = frame_rate_str.split("/")
                            if den != "0":
                                frame_rate = float(num) / float(den)
                                asset.frame_rate = Decimal(str(round(frame_rate, 2)))
                    break
    except FileNotFoundError:
        import logging

        logging.getLogger(__name__).warning(
            f"ffprobe not found - cannot extract video metadata for {asset.key}"
        )
    except Exception as e:
        import logging

        logging.getLogger(__name__).warning(
            f"Failed to extract video metadata for {asset.key}: {e}"
        )


def _sanitize_svg(asset):
    """Sanitize SVG content to remove script tags and event handlers."""
    import logging

    import nh3

    from .storage_utils import open_field_file

    try:
        file_obj = open_field_file(asset.file)
        raw = file_obj.read()
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", errors="replace")

        clean = nh3.clean(
            raw,
            tags={
                "svg",
                "g",
                "path",
                "circle",
                "ellipse",
                "line",
                "polyline",
                "polygon",
                "rect",
                "text",
                "tspan",
                "defs",
                "clipPath",
                "linearGradient",
                "radialGradient",
                "stop",
                "use",
                "symbol",
                "image",
                "title",
                "desc",
                "metadata",
                "style",
            },
            attributes={
                "*": {
                    "id",
                    "class",
                    "style",
                    "transform",
                    "opacity",
                    "fill",
                    "fill-opacity",
                    "fill-rule",
                    "stroke",
                    "stroke-width",
                    "stroke-opacity",
                    "stroke-linecap",
                    "stroke-linejoin",
                    "stroke-dasharray",
                    "stroke-dashoffset",
                    "d",
                    "cx",
                    "cy",
                    "r",
                    "rx",
                    "ry",
                    "x",
                    "y",
                    "x1",
                    "y1",
                    "x2",
                    "y2",
                    "width",
                    "height",
                    "viewBox",
                    "xmlns",
                    "xmlns:xlink",
                    "preserveAspectRatio",
                    "points",
                    "offset",
                    "stop-color",
                    "stop-opacity",
                    "clip-path",
                    "font-family",
                    "font-size",
                    "font-weight",
                    "text-anchor",
                    "dominant-baseline",
                    "href",
                    "xlink:href",
                    "gradientUnits",
                    "gradientTransform",
                    "spreadMethod",
                },
            },
        )

        # Overwrite file with sanitized content
        from django.core.files.base import ContentFile

        asset.file.save(asset.file.name, ContentFile(clean.encode("utf-8")), save=False)
    except Exception as e:
        logging.getLogger(__name__).warning(
            f"SVG sanitization failed for {asset.key}: {e}"
        )


def _calculate_file_hash(asset):
    """Calculate SHA256 hash of asset file."""
    import hashlib

    from .storage_utils import open_field_file

    if asset.file_hash:
        return

    try:
        file_obj = open_field_file(asset.file)
        file_obj.seek(0)
        file_hash = hashlib.sha256(file_obj.read()).hexdigest()
        asset.file_hash = file_hash
        try:
            file_obj.seek(0)
        except Exception:
            pass
    except Exception as e:
        import logging

        logging.getLogger(__name__).warning(
            f"Failed to calculate file hash for {asset.key}: {e}"
        )


@shared_task
def cleanup_expired_uploads():
    """
    Delete Assets stuck in 'uploading' state past their expiry time.

    This task should be run periodically (e.g., hourly via Celery Beat) to clean up
    failed or abandoned presigned uploads.

    Returns:
        Dict with cleanup results
    """
    from django.utils import timezone

    from .models import Asset

    now = timezone.now()

    # Find expired uploads
    expired_assets = Asset.all_objects.filter(
        status="uploading",
        upload_expires_at__lt=now,
    )

    count = expired_assets.count()
    asset_ids = list(expired_assets.values_list("id", flat=True))

    # Delete expired assets
    expired_assets.delete()

    return {
        "success": True,
        "cleaned_up": count,
        "asset_ids": asset_ids,
    }


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=60,
    retry_kwargs={"max_retries": 2},
    soft_time_limit=3600,
    time_limit=3660,
)
def cleanup_orphaned_assets(
    self,
    delete_files: bool = False,
    include_soft_deleted: bool = True,
    days_old: int = 30,
    cleanup_renditions: bool = True,
    cleanup_unused: bool = True,
):
    """Use the same trash-only eligibility and retention as the admin."""
    from engine.admin.media_cleanup import cleanup

    if not include_soft_deleted:
        return {"success": False, "errors": ["Cleanup is limited to the trash."]}
    return cleanup(
        days_old=days_old,
        cleanup_renditions=cleanup_renditions,
        cleanup_unused=cleanup_unused,
        delete_files=delete_files,
    )


def _count_filled_fields(metadata_instance):
    """Count how many fields have non-empty values."""
    count = 0
    fields_to_check = [
        "camera_make",
        "camera_model",
        "lens",
        "focal_length",
        "aperture",
        "shutter_speed",
        "iso",
        "captured_at",
        "latitude",
        "longitude",
        "artist",
        "album",
        "genre",
        "year",
        "track_number",
        "author",
        "subject",
        "keywords",
        "page_count",
        "dpi",
        "color_space",
        "color_profile",
        "average_color",
    ]

    for field in fields_to_check:
        value = getattr(metadata_instance, field, None)
        if value not in (None, "", [], {}):
            count += 1

    return count

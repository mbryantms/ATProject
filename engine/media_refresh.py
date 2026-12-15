"""Refresh saved HTML after editing, withholding, trashing or restoring media."""

from django.db import transaction
from django.db.models import Q


@transaction.atomic
def refresh_assets(ids):
    """Persist invalidation with the change. request_render dispatches only on commit."""
    from engine.models import Asset, Page, PageAsset, Post, PostAsset
    from engine.render_queue import request_render

    keys = list(Asset.all_objects.filter(pk__in=ids).values_list("key", flat=True))
    if not keys:
        return
    posts = Q(pk__in=PostAsset.objects.filter(asset_id__in=ids).values("post_id"))
    pages = Q(pk__in=PageAsset.objects.filter(asset_id__in=ids).values("page_id"))
    # Include global keys, bare fallback keys, and explicit video posters.
    # Chunk searches to avoid a deep expression tree on select-all actions.
    post_ids, page_ids = set(), set()
    for offset in range(0, len(keys), 100):
        for key in keys[offset : offset + 100]:
            for needle in (f"@asset:{key}", f"(@{key}"):
                posts |= Q(content_markdown__contains=needle) | Q(
                    abstract__contains=needle
                )
                pages |= Q(content__contains=needle)
        post_ids.update(Post.objects.filter(posts).values_list("pk", flat=True))
        page_ids.update(Page.objects.filter(pages).values_list("pk", flat=True))
        posts = pages = Q()
    for pk in sorted(post_ids):
        request_render(pk, clear=True)
    for page in Page.objects.select_for_update().filter(pk__in=page_ids).order_by("pk"):
        page.save(update_fields=["content_html"])

"""Coalesce work on the post itself. A broker failure leaves a durable pending flag."""

import logging

from django.db import transaction
from django.db.models import Case, F, When
from django.utils import timezone

logger = logging.getLogger(__name__)


def dispatch(pk):
    from engine.tasks import update_post_derived_content

    try:
        update_post_derived_content.delay(pk)
    except Exception:
        logger.exception("Render pending for post %s", pk)


@transaction.atomic
def request_render(pk, *, clear=False, enqueue=True):
    from engine.models import Post

    changes = {
        "render_generation": F("render_generation") + 1,
        "render_pending": True,
        # Preserve the age of a continuously pending render across coalesced edits.
        "render_pending_since": Case(
            When(
                render_pending=True,
                render_pending_since__isnull=False,
                then=F("render_pending_since"),
            ),
            default=timezone.now(),
        ),
    }
    if clear:
        changes["content_html_cached"] = ""
        changes["abstract_html"] = ""
    if Post.objects.filter(pk=pk).update(**changes):
        if not enqueue:
            return
        generation = Post.objects.values_list("render_generation", flat=True).get(pk=pk)

        def enqueue_latest():
            if Post.objects.filter(
                pk=pk, render_generation=generation, render_pending=True
            ).exists():
                dispatch(pk)

        transaction.on_commit(enqueue_latest)


def refresh_source(source_id):
    from engine.models import PostCitation, PostFurtherReading

    rows = (
        PostCitation.objects.filter(source_id=source_id)
        .order_by()
        .values_list("post_id", flat=True)
    )
    more = (
        PostFurtherReading.objects.filter(source_id=source_id)
        .order_by()
        .values_list("post_id", flat=True)
    )
    for pk in rows.union(more).order_by("post_id"):
        request_render(pk, clear=True)

"""Time-aware post selection for detail, discovery and related rows."""

from django.db.models import Q
from django.utils import timezone


def live_posts(prefix="", *, now=None, public=True):
    now = now or timezone.now()

    def lookup(**conditions):
        return Q(**{prefix + k: v for k, v in conditions.items()})

    match = lookup(is_deleted=False, status="published", published_at__lte=now) & (
        lookup(expire_at__isnull=True) | lookup(expire_at__gt=now)
    )
    return match & lookup(visibility="public") if public else match

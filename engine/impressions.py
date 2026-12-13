"""Approximate public views. No visitor identifiers and no SQL on the read path."""

import logging
from uuid import UUID, uuid4

from django.core.cache import cache
from django.db import transaction
from django.db.models import F
from django_redis import get_redis_connection
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)


def record(pk):
    try:
        get_redis_connection().hincrby(cache.make_key("views"), str(pk), 1)
    except RedisError, NotImplementedError:
        logger.warning("View counter unavailable")


def flush():
    from .models import Post

    redis = get_redis_connection()
    live = cache.make_key("views")
    pending = live + ":pending"
    with redis.lock(live + ":flush", timeout=300, blocking_timeout=1):
        # Rename atomically so concurrent readers start the next batch.
        if not redis.exists(pending):
            if not redis.exists(live):
                return 0
            redis.renamenx(live, pending)
        redis.hsetnx(pending, "batch", str(uuid4()))
        counts = redis.hgetall(pending)
        batch = UUID(counts.pop(b"batch").decode())
        with transaction.atomic():
            for pk, count in sorted(counts.items()):
                Post.all_objects.filter(pk=int(pk)).exclude(
                    last_view_batch=batch
                ).update(view_count=F("view_count") + int(count), last_view_batch=batch)
        # A crash before deletion replays this batch with the same id.
        redis.delete(pending)
        return len(counts)

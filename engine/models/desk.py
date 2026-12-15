"""Persistent editorial operations, independent of the Celery result backend."""

from django.conf import settings
from django.db import models


class CitationAlias(models.Model):
    key = models.SlugField(max_length=120, unique=True)
    source = models.ForeignKey(
        "Source", on_delete=models.PROTECT, related_name="former_keys"
    )


class TopicRedirect(models.Model):
    slug = models.SlugField(max_length=80)
    tag = models.ForeignKey("Tag", null=True, on_delete=models.CASCADE)
    category = models.ForeignKey("Category", null=True, on_delete=models.CASCADE)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(tag__isnull=False, category__isnull=True)
                | models.Q(tag__isnull=True, category__isnull=False),
                name="redirect_one_topic",
            ),
            models.UniqueConstraint(
                fields=["slug"],
                condition=models.Q(tag__isnull=False),
                name="old_tag_slug",
            ),
            models.UniqueConstraint(
                fields=["slug"],
                condition=models.Q(category__isnull=False),
                name="old_category_slug",
            ),
        ]


class SavedQueue(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    name = models.CharField(max_length=72)
    model = models.CharField(max_length=50)
    query = models.TextField()

    class Meta:
        unique_together = [("user", "name")]
        ordering = ["name"]


class SyncRun(models.Model):
    started = models.DateTimeField(auto_now_add=True)
    finished = models.DateTimeField(null=True)
    scope = models.CharField(max_length=32)
    counts = models.JSONField(default=dict)

    class Meta:
        ordering = ["-started"]


class ZoteroProposal(models.Model):
    source = models.OneToOneField(
        "Source", on_delete=models.CASCADE, related_name="proposal"
    )
    incoming = models.JSONField()
    check_pdf = models.BooleanField(default=False, db_default=False)
    received = models.DateTimeField(auto_now=True)


class RenderFailure(models.Model):
    post = models.OneToOneField(
        "Post", on_delete=models.CASCADE, related_name="render_failure"
    )
    generation = models.PositiveBigIntegerField()
    reason = models.CharField(max_length=120)
    failed_at = models.DateTimeField(auto_now=True)
    retry_at = models.DateTimeField(null=True)

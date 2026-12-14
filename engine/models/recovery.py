"""Private, replaceable form snapshots. A null owner denotes an add form."""

from django.conf import settings
from django.db import models


class EditorRecovery(models.Model):
    editor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    kind = models.CharField(max_length=4, choices=[("post", "Post"), ("page", "Page")])
    post = models.ForeignKey("Post", null=True, on_delete=models.CASCADE)
    page = models.ForeignKey("Page", null=True, on_delete=models.CASCADE)
    updated_at = models.DateTimeField(auto_now=True)
    base = models.CharField(max_length=256)
    fields = models.JSONField(default=dict)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["editor", "kind", "post", "page"],
                nulls_distinct=False,
                name="one_editor_recovery",
            )
        ]

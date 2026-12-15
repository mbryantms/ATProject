"""Bind archive access decisions to the saved version shown on the review screen."""

from django import forms
from django.core import signing

from engine.models import SourceFile

review_signer = signing.Signer(salt="archive-review")


class ArchiveReviewForm(forms.ModelForm):
    class Meta:
        model = SourceFile
        fields = ("file", "label", "is_public")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        row = self.instance
        if row.pk and "is_public" in self.fields:
            self.identity = [
                row.pk,
                row.source_id,
                row.sha256,
                row.is_public,
                row.updated_at.isoformat(),
            ]
            self.fields["review_version"] = forms.CharField(
                required=False,
                widget=forms.HiddenInput,
                initial=review_signer.sign_object(self.identity),
            )

    def clean(self):
        data = super().clean()
        if self.instance.pk and data.get("is_public"):
            # Django wraps the admin change view in a transaction. Recheck
            # against the locked row in case a replacement raced validation.
            from django.db import connection

            rows = SourceFile.objects
            if connection.in_atomic_block:
                rows = rows.select_for_update()
            current = rows.filter(pk=self.instance.pk).first()
            if not current or current.updated_at != self.instance.updated_at:
                raise forms.ValidationError(
                    "Reload and review the saved version before sharing."
                )
            try:
                reviewed = review_signer.unsign_object(data.get("review_version") or "")
            except signing.BadSignature:
                reviewed = None
            if reviewed != self.identity:
                raise forms.ValidationError(
                    "The archived version or its sharing status changed. Reload and review the saved file before sharing."
                )
        return data


def log_reviews(model_admin, request, formset):
    """Record the digest reviewed, not just the original filename."""
    changes = [(row, fields) for row, fields in formset.changed_objects]
    changes.extend((row, ["file"]) for row in formset.new_objects)
    for row, fields in changes:
        if "is_public" in fields or "file" in fields:
            state = "Reader sharing approved" if row.is_public else "Private"
            model_admin.log_change(
                request,
                formset.instance,
                f"{state} · file #{row.pk} · SHA-256 {row.sha256}",
            )

"""Explicit, local-only change of sync target. No remote API calls during review."""

from django import forms
from django.contrib import messages
from django.core import signing
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from engine.models import SiteSettings, Source, SyncRun, ZoteroProposal

SALT = "engine.zotero.switch"


class Destination(forms.Form):
    kind = forms.ChoiceField(
        label="Library type", choices=[("user", "User"), ("group", "Group")]
    )
    number = forms.RegexField(
        label="New library ID",
        regex=r"^[1-9][0-9]*$",
        max_length=50,
        error_messages={
            "invalid": "Enter the numeric library ID without leading zeros."
        },
    )


def allowed(user):
    return user.has_perms(("engine.change_sitesettings", "engine.change_source"))


@require_http_methods(["GET", "POST"])
@csrf_protect
@transaction.atomic
def switch_library(request, *, model_admin):
    if not allowed(request.user):
        raise PermissionDenied
    row = get_object_or_404(SiteSettings.objects.select_for_update(), pk=1)
    form = Destination(request.POST if request.method == "POST" else None)
    back = reverse("admin:engine_sitesettings_change", args=[1])
    context = {
        **model_admin.admin_site.each_context(request),
        "title": "Review library switch",
        "form": form,
        "current": row.library_scope or "Not configured",
        "back": back,
    }
    if form.is_valid():
        kind, number = form.cleaned_data["kind"], form.cleaned_data["number"]
        target = f"{kind}:{number}"
        linked = Source.all_objects.exclude(zotero_key="")
        old = linked.filter(zotero_library=row.library_scope)
        new = linked.filter(zotero_library=target)
        collisions = new.filter(zotero_key__in=old.values("zotero_key"))
        impact = {
            "leaving": old.count(),
            "returning": new.count(),
            "matches": collisions.count(),
        }
        state = [
            request.user.pk,
            row.library_scope,
            row.zotero_last_sync_version,
            target,
            impact,
        ]
        if target == row.library_scope:
            form.add_error(
                "number",
                "Choose a different library. Rotate credentials in Integrations.",
            )
        elif SyncRun.objects.filter(finished__isnull=True).exists():
            form.add_error(
                None,
                "A sync is still open. Check worker status and finish it before switching.",
            )
        elif ZoteroProposal.objects.exists():
            form.add_error(None, "Resolve pending Zotero reviews before switching.")
        elif token := request.POST.get("confirm"):
            try:
                valid = signing.loads(token, salt=SALT, max_age=900) == state
            except signing.BadSignature:
                valid = False
            if valid:
                # Ordinary saves reject identity changes. Only a fresh, signed
                # review can update the target and reset all sync state at once.
                SiteSettings.objects.filter(pk=row.pk).update(
                    zotero_library_type=kind,
                    zotero_library_id=number,
                    zotero_api_key="",
                    zotero_last_sync_version=0,
                    zotero_last_sync_at=None,
                )
                transaction.on_commit(lambda: cache.delete("site_settings"))
                model_admin.log_change(
                    request,
                    row,
                    f"Changed Zotero library from {row.library_scope} to {target}. Reset sync position and disconnected key.",
                )
                messages.success(
                    request,
                    "Library changed. Save a key for the new library before syncing.",
                )
                return redirect(back)
            form.add_error(
                None, "This review expired or changed. Review the impact again."
            )
        else:
            context.update(
                **impact, target=target, token=signing.dumps(state, salt=SALT)
            )
    return render(request, "admin/operations/library_switch.html", context)

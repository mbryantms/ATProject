"""Review and apply reversible changes without traversing a hard-delete cascade."""

from hashlib import sha256

from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count
from django.shortcuts import redirect
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils import timezone

from engine.models import Asset, Post, Source
from engine.render_queue import refresh_source, request_render


def inventory(model, ids, restore):
    rows = model.all_objects.filter(pk__in=ids, is_deleted=restore)
    if model is Source:
        rows = rows.filter(merged_into=None)
        relations = {"citing posts": "post_citations", "files": "files"}
    elif model is Post:
        relations = {"incoming links": "incoming_links", "citations": "citations"}
    else:
        relations = {
            "post attachments": "post_usages",
            "page attachments": "page_usages",
        }
    counts = {
        f"impact_{i}": Count(path, distinct=True)
        for i, path in enumerate(relations.values())
    }
    records = list(rows.annotate(**counts).order_by("pk"))
    for item in records:
        item.impact = " · ".join(
            f"{name.capitalize()} {getattr(item, 'impact_' + str(i))}"
            for i, name in enumerate(relations)
        )
    return records


def version(records, request, restore):
    data = [(item.pk, item.updated_at.isoformat(), item.impact) for item in records]
    return sha256(
        str((request.user.pk, records[0]._meta.label, restore, data)).encode()
    ).hexdigest()


def apply_record(item, restore):
    now = timezone.now()
    fields = dict(
        is_deleted=not restore, deleted_at=None if restore else now, updated_at=now
    )
    if isinstance(item, Post):
        # Never make an edition live merely by recovering a record.
        if restore and item.status in (Post.Status.SCHEDULED, Post.Status.PUBLISHED):
            fields.update(
                status=Post.Status.DRAFT,
                scheduled_by=None,
                schedule_problem="",
                schedule_attempt=None,
            )
        fields["content_html_cached"] = ""
    elif isinstance(item, Asset) and restore:
        fields["status"] = Asset.Status.ARCHIVED
    elif isinstance(item, Source) and restore:
        item.files.filter(is_public=True).update(
            is_public=False,
            rights_checked_at=None,
            rights_checked_by=None,
            rights_note="",
            updated_at=now,
        )
    type(item).all_objects.filter(pk=item.pk).update(**fields)
    if isinstance(item, Post):
        if restore:
            request_render(item.pk, clear=True)
        for pk in item.incoming_links.values_list(
            "source_post_id", flat=True
        ).distinct():
            request_render(pk, clear=True)
    elif isinstance(item, Source):
        refresh_source(item.pk)


@transaction.atomic
def review(admin, request, queryset, *, restore=False, single=False):
    model = admin.model
    permission = (
        admin.has_restore_permission if restore else admin.has_delete_permission
    )
    if not permission(request):
        raise PermissionDenied
    path = reverse("admin:" + admin.opts.label_lower.replace(".", "_") + "_changelist")
    ids = queryset.order_by().values_list("pk", flat=True)
    token = request.POST.get("review")
    if token:
        # Lock bare rows, never the changelist's aggregate or nullable joins.
        ids = list(
            model.all_objects.select_for_update()
            .filter(pk__in=ids)
            .order_by("pk")
            .values_list("pk", flat=True)
        )
    records = inventory(model, ids, restore)
    if not records:
        admin.message_user(
            request,
            "No eligible records. Merged sources stay retired.",
            level="warning",
        )
        return redirect(path)
    if not all(permission(request, obj) for obj in records):
        raise PermissionDenied
    action = "Restore" if restore else "Move to trash"
    salt = "engine.admin.trash"
    state = version(records, request, restore)
    if token:
        try:
            valid = signing.loads(token, salt=salt, max_age=900) == state
        except signing.BadSignature:
            valid = False
        if valid:
            for obj in records:
                apply_record(obj, restore)
                admin.log_change(request, obj, f"{action} confirmed in Studio.")
            if model is Asset:
                from engine.media_refresh import refresh_assets

                refresh_assets([obj.pk for obj in records])
            admin.message_user(
                request, f"{action} completed for {len(records)} record(s)."
            )
            return redirect(path)
        admin.message_user(
            request,
            "The selection changed or the review expired. Check the records again.",
            level="warning",
        )
    return TemplateResponse(
        request,
        "admin/operations/trash.html",
        {
            **admin.admin_site.each_context(request),
            "title": action,
            "records": records,
            "opts": admin.opts,
            "restore": restore,
            "single": single,
            "cancel": path + ("?is_deleted__exact=1" if restore else ""),
            "token": signing.dumps(state, salt=salt),
        },
    )

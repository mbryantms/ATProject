"""Shared form state for published posts and active pages."""

import json

from django.contrib import admin, messages
from django.contrib.admin.exceptions import DisallowedModelAdminToField
from django.contrib.admin.options import TO_FIELD_VAR
from django.contrib.admin.utils import unquote
from django.core import signing
from django.core.exceptions import BadRequest, PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Greatest
from django.http import HttpResponseRedirect, QueryDict
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect

from engine.models import Page, Post, PostWorkingCopy
from engine.models.post import DiscardedCopy

from .compare import compare
from .recovery import RecoveryMixin


def live_version(post):
    if isinstance(post, Page):
        return f"{post.updated_at.isoformat()}:{post.is_active}"
    return (
        f"{post.updated_at.isoformat()}:{post.version}:{post.status}:{post.is_deleted}"
    )


def edit_version(post, copy):
    return live_version(post) + (":" + copy.updated_at.isoformat() if copy else "")


def form_data(copy):
    data = QueryDict(mutable=True)
    for key, values in copy.fields.items():
        data.setlist(key, values)
    return data


class CopyEditorFilter(admin.SimpleListFilter):
    title = "Working-copy editor"
    parameter_name = "copy_editor"

    def lookups(self, request, model_admin):
        if not model_admin.has_change_permission(request):
            return ()
        copies = model_admin.working_model.objects.filter(
            **{
                model_admin.opts.model_name + "__in": model_admin.get_queryset(request)
                .order_by()
                .values("pk")
            }
        )
        from django.contrib.auth import get_user_model

        editors = (
            get_user_model()
            .objects.filter(pk__in=copies.values("editor"))
            .order_by("username")
        )
        return [
            ("mine", "My working copies"),
            ("any", "Any working copy"),
            *((str(u.pk), u.get_full_name() or u.get_username()) for u in editors),
        ]

    def queryset(self, request, queryset):
        value = self.value()
        if not value or not self.lookup_choices:
            return queryset
        if value == "any":
            return queryset.filter(working_copy__isnull=False)
        if value == "mine":
            return queryset.filter(working_copy__editor=request.user)
        if value not in dict(self.lookup_choices):
            return queryset.none()
        return queryset.filter(working_copy__editor_id=value)


class WorkingCopyMixin(RecoveryMixin):
    """Use Django's normal form and inline validation when applying a copy.

    Keep incomplete work as form values (including split dates and multiple
    selections). Never store request credentials, submit tokens or file bytes.
    """

    working_model = PostWorkingCopy
    body_field = "content_markdown"

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .annotate(
                _last_edit=Greatest("updated_at", "working_copy__updated_at"),
                has_copy=Q(working_copy__isnull=False),
            )
        )

    @admin.display(description="Last edited", ordering="_last_edit")
    def last_edit(self, obj):
        return obj._last_edit

    def render_change_form(
        self, request, context, add=False, change=False, form_url="", obj=None
    ):
        # Use the same form, inline permissions, error handling and save path.
        # Keep a per-URL classic fallback. Popups and read-only forms keep the standard template.
        response = super().render_change_form(
            request, context, add, change, form_url, obj
        )
        if (
            request.GET.get("studio") != "0"
            and context.get("recovery_url")
            and not context.get("is_popup")
            and (
                self.has_change_permission(request, obj)
                if change
                else self.has_add_permission(request)
            )
        ):
            response.template_name = "admin/engine/post/studio.html"
            context["studio"] = True
        return response

    def editor_redirect(self, request, url):
        if "studio" in request.GET or "workspace" in request.GET:
            params = QueryDict(mutable=True)
            params["studio"] = "0" if request.GET.get("studio") == "0" else "1"
            for key in ("workspace", "_changelist_filters"):
                if key in request.GET:
                    params[key] = request.GET[key]
            url += "?" + params.urlencode()
        return HttpResponseRedirect(url)

    def copies(self, obj):
        return self.working_model.objects.filter(**{self.opts.model_name: obj})

    @method_decorator(csrf_protect)
    @transaction.atomic
    def change_view(self, request, object_id, form_url="", extra_context=None):
        to_field = request.POST.get(TO_FIELD_VAR, request.GET.get(TO_FIELD_VAR))
        if to_field and not self.to_field_allowed(request, to_field):
            raise DisallowedModelAdminToField
        post = self.get_object(request, unquote(object_id), to_field)
        if not post or not self.has_change_permission(request, post):
            return super().change_view(request, object_id, form_url, extra_context)
        writing = request.method == "POST"
        if writing:
            post = self.model._base_manager.select_for_update().get(pk=post.pk)
            if not self.has_change_permission(request, post):
                raise PermissionDenied
        copy = self.copies(post).select_related("editor").first()
        version = edit_version(post, copy)
        active = (
            post.is_active
            if isinstance(post, Page)
            else post.status == Post.Status.PUBLISHED
        )
        protected = active or copy is not None
        conflict = copy and copy.base != live_version(post)
        context = {
            **(extra_context or {}),
            "desk_version": version,
            "desk_protected": protected,
            "desk_copy": copy,
            "desk_conflict": conflict,
            "desk_original": getattr(post, "status", ""),
        }
        backups = DiscardedCopy.objects.filter(**{self.opts.model_name: post})
        kind = (
            request.POST.get("_preview_selection")
            if writing
            else request.GET.get("compare")
        )
        if (
            writing
            and not kind
            and (
                "_saveasnew" in request.POST
                or not {"title", self.body_field}.issubset(request.POST)
            )
        ):
            raise BadRequest("Incomplete editor form")
        if writing and not kind and request.POST.get("_desk_version") != version:
            kind = "tab"
        if kind:
            if kind == "tab" and writing:
                source = None
            elif kind == "private":
                source = self.recoveries(request, post).first()
            elif kind == "discarded":
                source = backups.first()
            elif kind == "shared":
                source = copy
            else:
                raise BadRequest("Unknown comparison")
            if source is None and kind != "tab":
                messages.warning(
                    request,
                    "That copy is no longer available. Check the latest version.",
                )
                return self.editor_redirect(request, request.path)
            return compare(
                self, request, post, copy, version, conflict, source, kind, context
            )
        if conflict:
            context["copy_export"] = json.dumps(
                copy.fields, ensure_ascii=False, indent=2
            )
        if not copy:
            backup = backups.first()
            if backup:
                context["backup"] = backup
                context["backup_fields"] = json.dumps(
                    backup.fields, ensure_ascii=False, indent=2
                )
                if (
                    not writing
                    and request.GET.get("resume_copy") == backup.updated_at.isoformat()
                    and backup.base == live_version(post)
                ):
                    request.desk_values = form_data(backup)
                    context["backup_resumed"] = True
                context["backup_current"] = backup.base == live_version(post)
        if writing:
            if protected:
                if request.POST.get("_discard_copy") == "1" and copy:
                    DiscardedCopy.objects.update_or_create(
                        **{self.opts.model_name: post},
                        defaults={"base": copy.base, "fields": copy.fields},
                    )
                    copy.delete()
                    self.log_change(request, post, "Discarded a working copy.")
                    self.message_user(
                        request,
                        "Working copy discarded. The saved version is unchanged. The latest discarded copy is available in recovery.",
                    )
                    return self.editor_redirect(request, request.path)
                if (
                    conflict
                    and "_rebase" in request.POST
                    and "_apply_post" not in request.POST
                ):
                    try:
                        reviewed = signing.loads(
                            request.POST["_rebase"], salt="studio.rebase"
                        )
                    except signing.BadSignature as exc:
                        raise BadRequest("Invalid comparison") from exc
                    if reviewed != [
                        self.opts.model_name,
                        str(post.pk),
                        str(request.user.pk),
                        version,
                    ]:
                        raise BadRequest("Comparison no longer current")
                    DiscardedCopy.objects.update_or_create(
                        **{self.opts.model_name: post},
                        defaults={"base": copy.base, "fields": copy.fields},
                    )
                    self.log_change(
                        request,
                        post,
                        "Reconciled the working copy with the latest saved version.",
                    )
                    return self.save_working_copy(request, post)
                if conflict:
                    return compare(
                        self,
                        request,
                        post,
                        copy,
                        version,
                        conflict,
                        None,
                        "tab",
                        context,
                    )
                elif "_apply_post" not in request.POST:
                    return self.save_working_copy(request, post)
                else:
                    request.desk_apply = True
        elif copy:
            request.desk_values = form_data(copy)
        if copy and not writing:
            context["previous_discard"] = backups.exists()
        context.update(self.recovery_context(request, post, version))
        return super().change_view(request, object_id, form_url, context)

    def editor_values(self, request, post):
        names = set(self.get_form(request, post, change=post is not None).base_fields)
        if self.model is Post:
            names.add("_editorial_note")
        for field in ("published_at", "expire_at"):
            names.update((field + "_0", field + "_1"))
        prefixes = tuple(
            formset.get_default_prefix() + "-"
            for formset, inline in self.get_formsets_with_inlines(request, post)
            if inline.has_change_permission(request, post)
            or inline.has_add_permission(request, post)
            or inline.has_delete_permission(request, post)
        )
        return {
            key: items
            for key, items in request.POST.lists()
            if key in names or key.startswith(prefixes)
        }

    def save_working_copy(self, request, post):
        values = self.editor_values(request, post)
        self.clear_recovery(request, post)
        self.working_model.objects.update_or_create(
            **{self.opts.model_name: post},
            defaults={
                "editor": request.user,
                "base": live_version(post),
                "fields": values,
            },
        )
        self.log_change(request, post, "Saved a working copy.")
        self.message_user(
            request, "Working copy saved. The published version is unchanged."
        )
        if "_addanother" in request.POST:
            return self.editor_redirect(
                request, reverse(f"admin:engine_{self.opts.model_name}_add")
            )
        if "_save" in request.POST:
            return self.response_post_save_change(request, post)
        return self.editor_redirect(request, request.path)

    def get_form(self, request, obj=None, change=False, **kwargs):
        base = super().get_form(request, obj, change, **kwargs)

        class WorkingForm(base):
            def __init__(self, *args, **kwargs):
                if not args and hasattr(request, "desk_values"):
                    values = request.desk_values
                    if set(values) - {"_editorial_note"} == {"content_markdown"}:
                        # Revision restores change only Markdown. Keep the rest
                        # of this form unbound, with the current post defaults.
                        kwargs["initial"] = {
                            "content_markdown": values["content_markdown"]
                        }
                    else:
                        kwargs["data"] = values
                super().__init__(*args, **kwargs)

        return WorkingForm

    def get_formset_kwargs(self, request, obj, inline, prefix):
        kwargs = super().get_formset_kwargs(request, obj, inline, prefix)
        data = getattr(request, "desk_values", None)
        if (
            data
            and prefix + "-TOTAL_FORMS" in data
            and (
                inline.has_change_permission(request, obj)
                or inline.has_add_permission(request, obj)
            )
        ):
            kwargs["data"] = data
        return kwargs

    def response_change(self, request, obj):
        self.clear_recovery(request, obj)
        if getattr(request, "desk_apply", False):
            self.copies(obj).delete()
        return super().response_change(request, obj)

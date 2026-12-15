"""
Admin mixins for the Engine application.

This module contains reusable admin mixins that provide common functionality
across different admin classes.
"""

from django.contrib import admin
from django.contrib.admin import ActionLocation
from django.contrib.admin.utils import unquote
from django.http import Http404
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect

from .trash import review


class ReadOnlyAdminMixin:
    """Make an admin view-only for system-maintained / derived tables.

    Rows stay browsable but cannot be hand-created, edited, or deleted through
    the admin — appropriate for data the app keeps in sync itself (backlinks,
    revisions, similarity, slug history). Previously each such admin disabled
    add + change but left delete enabled, so staff could delete auto-managed
    rows that would just be regenerated (or leave dangling state).
    """

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class TrashFilter(admin.SimpleListFilter):
    """Keep existing saved filter URLs and leave direct object lookup intact."""

    title = "Location"
    trash_values = ("1", "True")
    parameter_name = "is_deleted__exact"

    def lookups(self, request, model_admin):
        return (("1", "Trash"),) if "_popup" not in request.GET else ()

    def queryset(self, request, queryset):
        trashed = self.value() in self.trash_values and "_popup" not in request.GET
        return queryset.filter(is_deleted=trashed)

    def choices(self, changelist):
        active, trash = super().choices(changelist)
        trash["selected"] = self.value() in self.trash_values
        yield {**active, "display": "Current", "selected": not trash["selected"]}
        yield trash


class SoftDeleteAdminMixin:
    """Allow direct access for recovery. TrashFilter scopes each list and its actions."""

    show_full_result_count = False

    def get_list_display(self, request):
        columns = super().get_list_display(request)
        if request.GET.get(TrashFilter.parameter_name) in TrashFilter.trash_values:
            return (*columns, "deleted_at")
        return columns

    def get_queryset(self, request):
        if "_popup" in request.GET or (
            request.resolver_match and request.resolver_match.url_name == "autocomplete"
        ):
            return super().get_queryset(request)
        return self.model.all_objects.all()

    def get_actions(self, request, action_location=ActionLocation.CHANGE_LIST):
        actions = super().get_actions(request, action_location=action_location)
        actions.pop("delete_selected", None)
        if request.resolver_match and request.resolver_match.url_name.endswith(
            "_changelist"
        ):
            if request.GET.get(TrashFilter.parameter_name) in TrashFilter.trash_values:
                return {k: v for k, v in actions.items() if k == "restore_selected"}
            actions.pop("restore_selected", None)
        return actions

    def render_change_form(
        self, request, context, add=False, change=False, form_url="", obj=None
    ):
        if obj and obj.is_deleted:
            message = "This record is read-only in Trash."
            if getattr(obj, "merged_into_id", None):
                message += " This source has been merged. Use its replacement."
            elif self.has_restore_permission(request, obj):
                message += " To recover it, select it in the Trash list and choose Restore selected from trash."
            self.message_user(request, message, level="warning")
        return super().render_change_form(request, context, add, change, form_url, obj)

    def has_restore_permission(self, request, obj=None):
        return super().has_change_permission(request, obj)

    def has_change_permission(self, request, obj=None):
        return not (obj and obj.is_deleted) and super().has_change_permission(
            request, obj
        )

    def has_delete_permission(self, request, obj=None):
        return not (obj and obj.is_deleted) and super().has_delete_permission(
            request, obj
        )

    @method_decorator(csrf_protect)
    def delete_view(self, request, object_id, extra_context=None):
        obj = self.get_object(request, unquote(object_id))
        if obj is None or obj.is_deleted:
            raise Http404
        return review(self, request, self.model.objects.filter(pk=obj.pk), single=True)

    @admin.action(permissions=["delete"], description="Move selected to trash")
    def soft_delete_selected(self, request, queryset):
        return review(self, request, queryset)

    @admin.action(permissions=["change"], description="Restore selected from trash")
    def restore_selected(self, request, queryset):
        return review(self, request, queryset, restore=True)

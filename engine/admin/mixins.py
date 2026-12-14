"""
Admin mixins for the Engine application.

This module contains reusable admin mixins that provide common functionality
across different admin classes.
"""

from django.contrib import admin, messages
from django.contrib.admin import ActionLocation
from django.utils import timezone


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


class SoftDeleteAdminMixin:
    """Show ALL objects in admin (including soft-deleted), add actions to delete/restore."""

    def get_queryset(self, request):
        # Use the 'all_objects' manager so admins can see and restore soft-deleted rows.
        qs = super().get_queryset(request)
        if hasattr(self.model, "all_objects"):
            return self.model.all_objects.get_queryset()
        return qs

    def get_actions(self, request, action_location=ActionLocation.CHANGE_LIST):
        actions = super().get_actions(request, action_location=action_location)
        actions.pop("delete_selected", None)
        return actions

    @admin.action(permissions=["delete"], description="Move selected to trash")
    def soft_delete_selected(self, request, queryset):
        update_fields = {"is_deleted": True}
        if hasattr(self.model, "deleted_at"):
            update_fields["deleted_at"] = timezone.now()
        count = queryset.filter(is_deleted=not update_fields["is_deleted"]).update(
            **update_fields
        )
        self.message_user(
            request, f"Moved to trash: {count} item(s).", level=messages.SUCCESS
        )

    @admin.action(permissions=["change"], description="Restore selected from trash")
    def restore_selected(self, request, queryset):
        update_fields = {"is_deleted": False}
        if hasattr(self.model, "deleted_at"):
            update_fields["deleted_at"] = None
        count = queryset.filter(is_deleted=not update_fields["is_deleted"]).update(
            **update_fields
        )
        self.message_user(request, f"Restored {count} item(s).", level=messages.SUCCESS)

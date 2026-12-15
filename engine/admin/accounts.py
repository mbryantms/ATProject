"""Keep Django and Celery's forms, actions and permissions for system lists."""

from django.conf import settings
from django.contrib import admin
from django.contrib.auth.admin import GroupAdmin, UserAdmin
from django.contrib.auth.models import Group, User
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db.models import Count
from django.shortcuts import redirect, render
from django.utils import timezone
from django_celery_beat.admin import PeriodicTaskAdmin, PeriodicTaskInline
from django_celery_beat.models import (
    ClockedSchedule,
    CrontabSchedule,
    IntervalSchedule,
    PeriodicTask,
    SolarSchedule,
)
from django_celery_beat.utils import is_database_scheduler


class AccountAdmin(UserAdmin):
    list_display = ("username", "full_name", "email", "role", "access", "last_login")

    @admin.display(description="Name", ordering="last_name")
    def full_name(self, obj):
        return obj.get_full_name() or None

    @admin.display(description="Role")
    def role(self, obj):
        if obj.is_superuser:
            return "Superuser" if obj.is_staff else "Superuser · no staff access"
        return "Staff" if obj.is_staff else "User"

    @admin.display(description="Account", ordering="is_active")
    def access(self, obj):
        return "Active" if obj.is_active else "Inactive"


class AccessGroupAdmin(GroupAdmin):
    list_display = ("name", "permission_count")

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_permissions=Count("permissions"))

    @admin.display(description="Permissions", ordering="_permissions")
    def permission_count(self, obj):
        return obj._permissions


def scheduler_active():
    return is_database_scheduler(settings.CELERY_BEAT_SCHEDULER)


def diagnostics():
    backend = settings.CELERY_RESULT_BACKEND or ""
    # Never include the configured URL or credentials.
    return {
        "checked_at": timezone.now(),
        "scheduler": "Database"
        if scheduler_active()
        else (
            "File"
            if settings.CELERY_BEAT_SCHEDULER == "celery.beat:PersistentScheduler"
            else "External"
        ),
        "backend": {
            "django-db": "Database",
            "redis": "Redis",
            "rediss": "Redis",
            "cache+memory": "Memory",
            "": "Disabled",
        }.get(backend.partition(":")[0], "External"),
    }


class TimerAccess:
    change_list_template = "admin/engine/taskresult_changelist.html"

    def changelist_view(self, request, extra_context=None):
        return super().changelist_view(
            request, {**(extra_context or {}), **diagnostics(), "timers": True}
        )

    def has_add_permission(self, request):
        return scheduler_active() and super().has_add_permission(request)

    def has_change_permission(self, request, obj=None):
        return scheduler_active() and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return scheduler_active() and super().has_delete_permission(request, obj)

    def add_view(self, request, form_url="", extra_context=None):
        if (
            request.method == "GET"
            and not scheduler_active()
            and self.has_view_permission(request)
        ):
            return redirect(
                f"admin:{self.opts.app_label}_{self.opts.model_name}_changelist"
            )
        return super().add_view(request, form_url, extra_context)


class ScheduleAdmin(TimerAccess, PeriodicTaskAdmin):
    def get_fieldsets(self, request, obj=None):
        if not self.has_change_permission(request, obj) and obj:
            return [
                (
                    None,
                    {
                        "fields": (
                            "name",
                            "task",
                            "enabled",
                            "interval",
                            "crontab",
                            "solar",
                            "clocked",
                            "last_run_at",
                        )
                    },
                )
            ]
        return super().get_fieldsets(request, obj)

    def has_run_permission(self, request):
        return request.user.is_superuser and self.has_change_permission(request)

    @admin.action(permissions=["change"], description="Enable selected tasks")
    def enable_tasks(self, request, queryset):
        if not self.has_change_permission(request):
            raise PermissionDenied
        return super().enable_tasks(request, queryset)

    @admin.action(permissions=["change"], description="Disable selected tasks")
    def disable_tasks(self, request, queryset):
        if not self.has_change_permission(request):
            raise PermissionDenied
        return super().disable_tasks(request, queryset)

    @admin.action(permissions=["change"], description="Toggle selected tasks")
    def toggle_tasks(self, request, queryset):
        if not self.has_change_permission(request):
            raise PermissionDenied
        return super().toggle_tasks(request, queryset)

    @admin.action(permissions=["run"], description="Review and run selected tasks now")
    def run_tasks(self, request, queryset):
        if not self.has_run_permission(request):
            raise PermissionDenied
        rows = list(queryset.order_by("pk"))
        state = [[row.pk, row.date_changed.isoformat()] for row in rows]
        token = request.POST.get("confirm_run")
        if token:
            try:
                confirmed = signing.loads(token, salt="admin.run-tasks", max_age=300)
            except signing.BadSignature:
                raise PermissionDenied
            if confirmed != [request.user.pk, state]:
                raise PermissionDenied
            return super().run_tasks(request, rows)
        return render(
            request,
            "admin/operations/run_tasks.html",
            {
                **self.admin_site.each_context(request),
                "title": "Review immediate execution",
                "rows": rows,
                "token": signing.dumps(
                    [request.user.pk, state], salt="admin.run-tasks"
                ),
            },
        )

    list_display = (
        "name",
        "state",
        "scheduler",
        "frequency",
        "start_time",
        "last_run_at",
    )

    @admin.display(description="Status", ordering="enabled")
    def state(self, obj):
        return "Enabled" if obj.enabled else "Disabled"

    @admin.display(description="Runs", ordering="one_off")
    def frequency(self, obj):
        return "Once" if obj.one_off else "Repeating"


for model, model_admin in (
    (User, AccountAdmin),
    (Group, AccessGroupAdmin),
    (PeriodicTask, ScheduleAdmin),
):
    admin.site.unregister(model)
    admin.site.register(model, model_admin)


class ScheduleTasks(PeriodicTaskInline):
    fields = readonly_fields = ("name", "task")


for model in (ClockedSchedule, CrontabSchedule, IntervalSchedule, SolarSchedule):
    original = type(admin.site.get_model_admin(model))
    admin.site.unregister(model)
    admin.site.register(
        model,
        type(original.__name__, (TimerAccess, original), {"inlines": [ScheduleTasks]}),
    )

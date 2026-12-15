"""Navigation built only from the models and URLs Django grants this user."""

from django import template
from django.contrib import admin
from django.db.models import Count, F, Q

from engine.models import Page, Post, SiteSettings

register = template.Library()


@register.simple_tag
def desk_health(request):
    from engine.admin.operations import dashboard

    return dashboard(request)


GROUPS = (
    ("Writing", "pen-line", ("Post", "Page", "Series")),
    ("Research", "book-open", ("Source",)),
    ("Media", "images", ("Asset", "AssetFolder", "AssetCollection", "AssetTag")),
    ("Organization", "tags", ("Category", "Tag", "TagAlias")),
    ("Site & access", "settings", ("SiteSettings", "User", "Group")),
    (
        "Operations",
        "activity",
        (
            "TaskResult",
            "GroupResult",
            "PeriodicTask",
            "CrontabSchedule",
            "IntervalSchedule",
            "SolarSchedule",
            "ClockedSchedule",
        ),
    ),
    (
        "Records",
        "archive",
        (
            "InternalLink",
            "PostRevision",
            "PostSimilarity",
            "PostSlugHistory",
            "AssetMetadata",
            "AssetRendition",
        ),
    ),
)


@register.filter
def desk_groups(apps):
    remaining = [m for app in apps for m in app["models"]]
    groups = []
    for title, icon, names in GROUPS:
        rows = [m for name in names for m in remaining if m["object_name"] == name]
        if rows:
            groups.append((title, icon, rows))
            remaining = [m for m in remaining if m not in rows]
    if remaining:
        groups.append(("Other tools", "boxes", remaining))
    return groups


@register.simple_tag(takes_context=True)
def writing_queue(context):
    request = context["request"]
    posts = admin.site.get_model_admin(Post)
    if context.get("app_label") or not posts.has_view_or_change_permission(request):
        return None
    qs = posts.get_queryset(request).filter(is_deleted=False)
    from engine.admin.operations import running_renders

    running = running_renders(qs)
    totals = qs.aggregate(
        drafts=Count("pk", filter=Q(status=Post.Status.DRAFT)),
        scheduled=Count("pk", filter=Q(status=Post.Status.SCHEDULED)),
        waiting=Count(
            "pk",
            filter=Q(render_pending=True)
            & ~Q(render_failure__generation=F("render_generation"))
            & ~Q(pk__in=running),
        ),
        rendering=Count("pk", filter=Q(pk__in=running)),
    )
    return {
        **totals,
        "running": running,
        "copies": qs.filter(has_copy=True)
        .order_by("-working_copy__updated_at")
        .values(
            "pk", "title", "working_copy__updated_at", "working_copy__editor__username"
        )[:5]
        if posts.has_change_permission(request)
        else [],
        "recent": qs.annotate(render_failed=F("_failed"))
        .only("title", "updated_at", "status", "render_pending")
        .order_by("-updated_at", "-pk")[:5],
        "add": posts.has_add_permission(request),
    }


@register.simple_tag
def page_copies(request):
    pages = admin.site.get_model_admin(Page)
    if not pages.has_change_permission(request):
        return []
    return (
        pages.get_queryset(request)
        .filter(working_copy__isnull=False)
        .order_by("-working_copy__updated_at")
        .values("pk", "slug", "title", "working_copy__updated_at")[:5]
    )


@register.simple_tag
def scheduling_enabled():
    return SiteSettings.objects.filter(pk=1, enable_scheduled_publishing=True).exists()

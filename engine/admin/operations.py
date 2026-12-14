"""Staff queues, review and targeted recovery using existing model permissions."""

from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q
from django.http import QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path, reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from engine.bibliography.zotero_sync import incoming_changes
from engine.models import (
    Asset,
    AssetCollection,
    AssetRendition,
    Category,
    Page,
    Post,
    PostSlugHistory,
    RenderFailure,
    SavedQueue,
    SiteSettings,
    Source,
    SourceFile,
    SyncRun,
    Tag,
    ZoteroProposal,
)

from .consolidate import stamp


def operation_urls(site):
    return [
        path("operations/" + name + "/", site.admin_view(view), name="desk_" + name)
        for name, view in [
            ("duplicates", duplicates),
            ("links", links),
            ("topics", topics),
            ("queues", queues),
            ("renders", renders),
            ("sync", sync),
            ("archive", archive),
        ]
    ]


def can(request, model):
    return any(
        request.user.has_perm(f"engine.{action}_{model}")
        for action in ("view", "change")
    )


def queue_url(request, model):
    for cls, ma in admin.site._registry.items():
        if (
            cls._meta.app_label == "engine"
            and cls._meta.model_name == model
            and ma.has_view_or_change_permission(request)
        ):
            return reverse(f"admin:engine_{model}_changelist")
    return None


@require_POST
def queues(request):
    mine = SavedQueue.objects.filter(user=request.user)
    if request.POST.get("remove"):
        get_object_or_404(mine, pk=request.POST["remove"]).delete()
        return redirect("admin:index")
    model = request.POST.get("model", "")
    url = queue_url(request, model)
    if not url:
        raise PermissionDenied
    name = request.POST.get("name", "").strip()
    params = QueryDict(request.POST.get("query", ""), mutable=True)
    for key in ("p", "_popup", "_to_field", "e", "_changelist_filters"):
        params.pop(key, None)
    query = params.urlencode()
    if not 0 < len(name) <= 72 or len(query) > 4096:
        messages.error(request, "Choose a short queue name and a shorter filter.")
    else:
        SavedQueue.objects.update_or_create(
            user=request.user, name=name, defaults={"query": query, "model": model}
        )
        messages.success(request, "Saved to your workspace.")
    return redirect(url + ("?" + query if query else ""))


def articles(qs, mode, user):
    if mode == "mine":
        return qs.filter(
            Q(author=user) | Q(co_authors=user), is_deleted=False
        ).distinct()
    if mode == "incomplete":
        return qs.filter(
            research_review=True, evidence_note__regex=r"^\s*$", is_deleted=False
        )
    if mode == "failed":
        return qs.filter(
            render_failure__generation=F("render_generation"), is_deleted=False
        )
    return qs


class EditorialFilter(admin.SimpleListFilter):
    title = "Editorial queue"
    parameter_name = "editorial"

    def lookups(self, request, model_admin):
        return (
            ("mine", "My writing"),
            ("incomplete", "Research missing evidence"),
            ("failed", "Failed renders"),
        )

    def queryset(self, request, queryset):
        return articles(queryset, self.value(), request.user)


def quality(qs, mode):
    if mode == "alt":
        return qs.filter(asset_type="image", alt_text__regex=r"^\s*$", is_deleted=False)
    if mode == "failed":
        return qs.filter(
            Exists(
                AssetRendition.objects.filter(asset_id=OuterRef("pk"), status="failed")
            ),
            is_deleted=False,
        )
    if mode == "rights":
        return qs.filter(
            Q(credit__regex=r"^\s*$") | Q(license__regex=r"^\s*$"), is_deleted=False
        )
    return qs


class QualityFilter(admin.SimpleListFilter):
    title = "Media review"
    parameter_name = "quality"

    def lookups(self, request, model_admin):
        return (
            ("alt", "Images missing alt text"),
            ("rights", "Missing license or credit"),
            ("failed", "Failed renditions"),
        )

    def queryset(self, request, queryset):
        return quality(queryset, self.value())


def dashboard(request):
    links = []

    def link(label, name, count=None, query=""):
        links.append((label, reverse("admin:" + name) + query, count))

    if can(request, "post"):
        for label, mode in [
            ("My writing", "mine"),
            ("Research missing evidence", "incomplete"),
            ("Failed renders", "failed"),
        ]:
            count = articles(Post.objects.all(), mode, request.user).count()
            if mode == "failed":
                link(label, "desk_renders", count)
            else:
                link(label, "engine_post_changelist", count, "?editorial=" + mode)
    if can(request, "source"):
        from .source import review_sources

        for label, mode in [
            ("Broken source links", "broken"),
            ("Missing author or date", "details"),
            ("Possible duplicates", "duplicates"),
        ]:
            link(
                label,
                "desk_duplicates"
                if mode == "duplicates"
                else "engine_source_changelist",
                review_sources(Source.objects.all(), mode).count(),
                "" if mode == "duplicates" else "?review=" + mode,
            )
        link(
            "Zotero conflicts",
            "desk_sync",
            ZoteroProposal.objects.filter(source__is_deleted=False).count(),
        )
        if can(request, "sourcefile"):
            link(
                "Sharing enabled",
                "desk_archive",
                SourceFile.objects.filter(is_public=True).exclude(file="").count(),
            )
    if can(request, "asset"):
        for label, mode in [
            ("Missing image alt", "alt"),
            ("Missing credit or license", "rights"),
            ("Failed renditions", "failed"),
        ]:
            link(
                label,
                "engine_asset_changelist",
                quality(Asset.objects.all(), mode).count(),
                "?quality=" + mode,
            )
    if can(request, "post"):
        link("Check internal links", "desk_links")
        link("Worker status", "celery_status")
    saved = []
    for row in SavedQueue.objects.filter(user=request.user):
        if url := queue_url(request, row.model):
            saved.append(
                (row.pk, row.name, url + ("?" + row.query if row.query else ""))
            )
    return {"links": links, "saved": saved}


def screen(request, view, title, **data):
    return render(
        request,
        f"admin/operations/{view}.html",
        {**admin.site.each_context(request), "title": title, **data},
    )


def enqueue(request, task, *args):
    try:
        task.delay(*args)
    except Exception:
        messages.error(
            request,
            "Could not queue the job. Check the worker and broker before retrying.",
        )
        return False
    messages.success(request, "Job queued. Refresh to check the result.")
    return True


@require_http_methods(["GET", "POST"])
def renders(request):
    from engine.tasks import update_post_derived_content

    if not can(request, "post"):
        raise PermissionDenied
    failed = RenderFailure.objects.filter(
        post__is_deleted=False, generation=F("post__render_generation")
    )
    if request.method == "POST":
        if not request.user.has_perm("engine.change_post"):
            raise PermissionDenied
        now = timezone.now()
        row = failed.filter(
            post_id=request.POST["post"], generation=request.POST["generation"]
        ).filter(Q(retry_at=None) | Q(retry_at__lt=now - timezone.timedelta(minutes=2)))
        if row.update(retry_at=now):
            if not enqueue(
                request, update_post_derived_content, int(request.POST["post"])
            ):
                RenderFailure.objects.filter(
                    post_id=request.POST["post"], retry_at=now
                ).update(retry_at=None)
        else:
            messages.warning(
                request, "This version has changed or was retried recently."
            )
        return redirect("admin:desk_renders")
    rows = failed.select_related("post").order_by("-failed_at")
    return screen(
        request,
        "renders",
        "Render recovery",
        rows=Paginator(rows, 25).get_page(request.GET.get("page")),
    )


def display_metadata(value):
    if not value:
        return "Empty"
    if isinstance(value, list):
        return ", ".join(display_metadata(item) for item in value)
    if isinstance(value, dict):
        if value.get("date-parts"):
            return " – ".join(
                "-".join(map(str, part))
                for part in value["date-parts"]
                if isinstance(part, list)
            )
        if "family" in value or "given" in value:
            return " ".join(
                str(value.get(field, "")) for field in ("given", "family")
            ).strip()
        return value.get("literal") or ", ".join(map(str, value.values()))
    return str(value)


def proposal_stamp(proposal):
    return stamp(proposal.source.updated_at, proposal.received, proposal.incoming)


@transaction.atomic
def resolve(request):
    source = get_object_or_404(
        Source.objects.select_for_update(), pk=request.POST["source"]
    )
    proposal = get_object_or_404(
        ZoteroProposal.objects.select_for_update(), source=source
    )
    if proposal_stamp(proposal) != request.POST.get("token"):
        raise ValidationError("The source has changed. Review it again.")
    accepted = []
    for change in incoming_changes(source, proposal.incoming):
        key = change["name"]
        if key in request.POST.getlist("take"):
            setattr(source, key, change["remote"])
            accepted.append(key)
    source.zotero_raw = proposal.incoming
    source.full_clean()
    source.save()
    proposal.delete()
    admin.site._registry[Source].log_change(
        request,
        source,
        "Reviewed Zotero changes. Imported " + (", ".join(accepted) or "no fields"),
    )


@require_http_methods(["GET", "POST"])
def sync(request):
    from engine.bibliography.tasks import sync_zotero_library

    if not can(request, "source"):
        raise PermissionDenied
    settings = SiteSettings.objects.filter(pk=1).first()
    ready = bool(settings and settings.zotero_library_id and settings.zotero_api_key)
    if request.method == "POST":
        if not request.user.has_perm("engine.change_source"):
            raise PermissionDenied
        if "run" in request.POST:
            if not request.user.has_perm("engine.change_sitesettings"):
                raise PermissionDenied
            if ready:
                from django.core.cache import cache

                if cache.add("desk-zotero-dispatch", 1, timeout=120):
                    if not enqueue(request, sync_zotero_library):
                        cache.delete("desk-zotero-dispatch")
                else:
                    messages.warning(
                        request, "A sync was recently queued. Check worker status."
                    )
            else:
                messages.error(request, "Configure the library in site settings first.")
        else:
            try:
                resolve(request)
                messages.success(request, "Review recorded.")
            except ValidationError as exc:
                messages.error(request, " ".join(exc.messages))
        return redirect("admin:desk_sync")
    proposals = (
        ZoteroProposal.objects.select_related("source")
        .filter(source__is_deleted=False)
        .order_by("received")
    )
    rows = Paginator(proposals, 10).get_page(request.GET.get("page"))
    for row in rows:
        row.changes = list(incoming_changes(row.source, row.incoming))
        for change in row.changes:
            change["label"] = str(
                Source._meta.get_field(change["name"]).verbose_name
            ).capitalize()
            for field in ("local", "remote", "previous"):
                change[field + "_display"] = display_metadata(change[field])
        row.token = proposal_stamp(row)
    return screen(
        request,
        "sync",
        "Zotero review",
        ready=ready,
        last=settings and settings.zotero_last_sync_at,
        rows=rows,
        runs=SyncRun.objects.all()[:10],
    )


@require_http_methods(["GET", "POST"])
def archive(request):
    if not (can(request, "sourcefile") and can(request, "source")):
        raise PermissionDenied
    files = SourceFile.objects.exclude(file="")
    if request.method == "POST":
        if not request.user.has_perms(
            ["engine.change_sourcefile", "engine.change_source"]
        ):
            raise PermissionDenied
        with transaction.atomic():
            row = get_object_or_404(files.select_for_update(), pk=request.POST["file"])
            if row.is_public and stamp(
                row.pk, row.source_id, row.updated_at
            ) == request.POST.get("token"):
                from engine.models.source import source_search_vector
                from engine.render_queue import refresh_source

                SourceFile.objects.filter(pk=row.pk).update(
                    is_public=False, updated_at=timezone.now()
                )
                Source.all_objects.filter(pk=row.source_id).update(
                    search_vector=source_search_vector()
                )
                refresh_source(row.source_id)
                admin.site._registry[Source].log_change(
                    request, row.source, f"Revoked file sharing for #{row.pk}"
                )
                messages.success(request, "Reader sharing disabled.")
            else:
                messages.warning(
                    request,
                    "File changed. Check the current access before trying again.",
                )
        return redirect("admin:desk_archive")
    mode = request.GET.get("show", "shared")
    if mode == "shared":
        files = files.filter(is_public=True)
    elif mode == "legacy":
        files = files.exclude(file__startswith="research/")
    elif mode == "private":
        files = files.filter(is_public=False)
    cited = Source.objects.cited_publicly().filter(pk=OuterRef("source_id"))
    files = (
        files.select_related("source")
        .annotate(live=Exists(cited))
        .order_by("-updated_at")
    )
    rows = Paginator(files, 25).get_page(request.GET.get("page"))
    for row in rows:
        row.legacy = not row.file.name.startswith("research/")
        row.token = stamp(row.pk, row.source_id, row.updated_at)
    return screen(request, "archive", "Research archive", rows=rows, mode=mode)


def duplicates(request):
    from .source import duplicate_candidates

    if not can(request, "source"):
        raise PermissionDenied
    groups = {}
    for row in (
        duplicate_candidates()
        .order_by("title")
        .defer("zotero_raw", "search_vector", "abstract", "note", "csl_json")
        .iterator()
    ):
        for label, value in (
            ("Title", row._title),
            ("DOI", row._id),
            ("ISBN", row._book),
            ("URL", row._url),
        ):
            if value:
                groups.setdefault((label, value), []).append(row)
    repeated = [
        (label, value, items)
        for (label, value), items in groups.items()
        if len(items) > 1
    ]
    return screen(
        request,
        "duplicates",
        "Possible duplicates",
        rows=Paginator(repeated, 15).get_page(request.GET.get("page")),
    )


def links(request):
    """Do the full Markdown scan only on demand, never on every dashboard load."""
    if not can(request, "post"):
        raise PermissionDenied
    from engine.markdown.lint import internal_link_matches

    known = set(Post.objects.values_list("slug", flat=True))
    known.update(
        PostSlugHistory.objects.filter(post__is_deleted=False).values_list(
            "old_slug", flat=True
        )
    )
    broken = []
    for model, fields in [
        (Post, ("content_markdown", "abstract")),
        (Page, ("content",)),
    ]:
        kind = model._meta.model_name
        if not can(request, kind):
            continue
        for pk, title, *texts in (
            model.objects.order_by("pk").values_list("pk", "title", *fields).iterator()
        ):
            missing = {
                m.group(1) for text in texts for m in internal_link_matches(text or "")
            } - known
            if missing:
                broken.append(
                    (
                        title,
                        reverse(f"admin:engine_{kind}_change", args=[pk]),
                        sorted(missing),
                    )
                )
    return screen(
        request,
        "links",
        "Internal links",
        rows=Paginator(broken, 30).get_page(request.GET.get("page")),
    )


def topics(request):
    kind = request.GET.get("kind")
    if kind not in ("tag", "category") or not can(request, kind):
        raise PermissionDenied
    model = Tag if kind == "tag" else Category
    nodes = list(model.objects.order_by("name").prefetch_related("topicredirect_set"))
    by_parent = {}
    for row in nodes:
        by_parent.setdefault(row.parent_id, []).append(row)
    tree = []
    seen = set()

    def visit(root):
        pending = [(root, 0)]
        while pending:
            node, depth = pending.pop()
            if node.pk in seen:
                continue
            seen.add(node.pk)
            tree.append(
                (
                    node,
                    reverse(f"admin:engine_{kind}_change", args=[node.pk]),
                    "· " * depth,
                )
            )
            pending.extend(
                (child, depth + 1) for child in reversed(by_parent.get(node.pk, []))
            )

    for root in by_parent.get(None, []) + nodes:
        visit(root)
    return screen(
        request, "topics", kind.capitalize() + " hierarchy", tree=tree, kind=kind
    )


def media_usage(request, queryset):
    from engine.markdown.lint import ASSET_REF_RE

    assets = {a.pk: a for a in queryset}
    by_key = {a.key: a for a in assets.values()}
    for asset in assets.values():
        asset.locations = []
    for model, fields, through in [
        (Post, ("content_markdown", "abstract"), "post_assets"),
        (Page, ("content",), "page_assets"),
    ]:
        kind = model._meta.model_name
        if not can(request, kind):
            continue
        for obj in (
            model.objects.only("pk", "title", *fields)
            .prefetch_related(through)
            .iterator(chunk_size=100)
        ):
            aliases = {}
            found = {}
            for usage in getattr(obj, through).all():
                aliases[usage.alias] = usage.asset_id
                if usage.asset_id in assets:
                    found[usage.asset_id] = [
                        "Attached as "
                        + usage.alias
                        + (" · custom alt" if usage.custom_alt_text else "")
                    ]
            for field in fields:
                for match in ASSET_REF_RE.finditer(getattr(obj, field) or ""):
                    _, alt, global_ref, key = match.groups()
                    pk = aliases.get(key) if not global_ref else None
                    if pk is None and key in by_key:
                        pk = by_key[key].pk
                    if pk in assets:
                        msg = "Markdown" + (" · inline alt" if alt.strip() else "")
                        if msg not in found.setdefault(pk, []):
                            found[pk].append(msg)
            for pk, where in found.items():
                assets[pk].locations.append(
                    (
                        obj.title,
                        reverse(f"admin:engine_{kind}_change", args=[obj.pk]),
                        ", ".join(where),
                    )
                )
    if can(request, "assetcollection"):
        for collection in (
            AssetCollection.objects.filter(
                Q(assets__in=list(assets)) | Q(cover_asset_id__in=list(assets))
            )
            .distinct()
            .prefetch_related("assets")
        ):
            ids = {a.pk for a in collection.assets.all()} | {collection.cover_asset_id}
            for pk in ids.intersection(assets):
                assets[pk].locations.append(
                    (
                        collection.name,
                        reverse(
                            "admin:engine_assetcollection_change", args=[collection.pk]
                        ),
                        "Collection cover"
                        if pk == collection.cover_asset_id
                        else "Collection",
                    )
                )
    return screen(request, "media", "Media usage", assets=assets.values())

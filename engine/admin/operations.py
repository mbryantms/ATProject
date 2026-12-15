"""Staff queues, review and targeted recovery using existing model permissions."""

from copy import copy

from django.contrib import admin, messages
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q
from django.http import QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path, reverse
from django.urls import resolve as resolve_url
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

from .celery_status import can_inspect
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


def queue_admin(request, model):
    for cls, ma in admin.site._registry.items():
        if (
            cls._meta.app_label == "engine"
            and cls._meta.model_name == model
            and ma.has_view_or_change_permission(request)
        ):
            return ma
    return None


def queue_params(request, ma, raw, *, saving=False):
    """Translate positions only at the list boundary. Legacy positions are ambiguous."""
    params = QueryDict(raw, mutable=True)
    for key in ("p", "_popup", "_to_field", "e", "_changelist_filters"):
        params.pop(key, None)
    url = reverse(f"admin:engine_{ma.opts.model_name}_changelist")
    scoped = copy(request)
    scoped.GET = params
    scoped.resolver_match = resolve_url(url)
    order = params.pop("o", [""])[-1]
    names = params.pop("_queue_sort", [""])[-1]
    summary = []
    if not saving:
        if order:
            summary.append("Legacy sort reset")
        allowed = {"q", "_facets", "all"}
        for item in ma.get_list_filter(scoped):
            if isinstance(item, tuple):
                item = item[0]
            allowed.add(item if isinstance(item, str) else item.parameter_name)
        if ma.date_hierarchy:
            allowed.add(ma.date_hierarchy)
        for key in list(params):
            if not any(
                key == field or key.startswith(field + "__") for field in allowed
            ):
                params.pop(key)
                summary.append("Old filter removed")
            else:
                label = key.split("__")[0].replace("_", " ")
                summary.append(
                    f"{'Search' if key == 'q' else label.capitalize()} = {params[key]}"
                )
    if order or names:
        columns = list(ma.get_list_display(scoped))
        if ma.get_actions(scoped):
            columns.insert(0, "action_checkbox")
        converted = []
        for part in (order if saving else names).split("."):
            sign = "-" if part.startswith("-") else ""
            key = part.removeprefix("-")
            if saving:
                if key.isdecimal() and len(key) <= 3 and int(key) < len(columns):
                    field = columns[int(key)]
                    if isinstance(field, str) and field != "action_checkbox":
                        converted.append(sign + field)
            elif key in columns and key != "action_checkbox":
                from django.contrib.admin.utils import label_for_field

                label = label_for_field(key, ma.model, model_admin=ma)
                summary.append(f"{label} {'↓' if sign else '↑'}")
                converted.append(sign + str(columns.index(key)))
            elif key:
                summary.append("Sort unavailable")
        if converted:
            params["_queue_sort" if saving else "o"] = ".".join(converted)
    return params.urlencode(), " · ".join(summary) or "All records"


@require_POST
def queues(request):
    mine = SavedQueue.objects.filter(user=request.user)
    if request.POST.get("remove"):
        get_object_or_404(mine, pk=request.POST["remove"]).delete()
        return redirect("admin:index")
    model = request.POST.get("model", "")
    ma = queue_admin(request, model)
    if not ma:
        raise PermissionDenied
    name = request.POST.get("name", "").strip()
    url = reverse(f"admin:engine_{model}_changelist")
    query, _ = queue_params(request, ma, request.POST.get("query", ""), saving=True)
    if not 0 < len(name) <= 72 or len(query) > 4096:
        messages.error(request, "Choose a short queue name and a shorter filter.")
    else:
        with transaction.atomic():
            row, created = mine.select_for_update().get_or_create(
                user=request.user, name=name, defaults={"query": query, "model": model}
            )
            if not created and row.model != model:
                messages.error(
                    request,
                    "That name belongs to a different list. Choose another name or remove the old queue from your workspace first.",
                )
            else:
                if not created:
                    row.query = query
                    row.save(update_fields=["query"])
                messages.success(request, "Saved to your workspace.")
    query, _ = queue_params(request, ma, query)
    return redirect(url + ("?" + query if query else ""))


def running_renders(queryset):
    """Observe only pending generations. Failures take precedence over retry activity."""
    from engine.tasks import render_marker

    pending = pending_renders(queryset)
    from itertools import batched

    rows = pending.order_by().values_list("pk", "render_generation").iterator()
    active = []
    for chunk in batched(rows, 500):
        markers = {render_marker(pk, generation): pk for pk, generation in chunk}
        try:
            active.extend(markers[key] for key in cache.get_many(markers))
        except Exception:
            # Keep the dashboard usable if the shared activity cache is down.
            return []
    return active


RENDER_DELAY = timezone.timedelta(minutes=10)
SCHEDULE_DELAY = timezone.timedelta(minutes=5)


def pending_renders(qs):
    return qs.filter(render_pending=True).exclude(
        render_failure__generation=F("render_generation")
    )


def publication_delays(request, *, include_healthy=False):
    """Observe database state, independently of worker replies and broker depth."""
    if not can(request, "post"):
        return []
    enabled = SiteSettings.objects.filter(
        pk=1, enable_scheduled_publishing=True
    ).exists()
    now = timezone.now()
    posts = Post.objects.all()
    rows = []
    for label, query, field, threshold, filters, normal in [
        (
            "Pending render",
            pending_renders(posts),
            "render_pending_since",
            RENDER_DELAY,
            "editorial=delayed",
            "editorial=pending",
        ),
        (
            "Overdue publication",
            Post.schedule_queue(posts, "overdue", enabled),
            "published_at",
            SCHEDULE_DELAY,
            "schedule=overdue",
            "schedule=overdue",
        ),
    ]:
        oldest = (
            query.order_by(F(field).asc(nulls_last=True), "pk")
            .values("pk", "title", field)
            .first()
        )
        if not oldest:
            continue
        since = oldest[field]
        late = bool(since and now - since >= threshold)
        if late or include_healthy or not since:
            rows.append(
                {
                    "title": oldest["title"],
                    "pk": oldest["pk"],
                    "label": label,
                    "since": since,
                    "late": late,
                    "filters": filters if late else normal,
                }
            )
    return rows


def articles(qs, mode, user):
    if mode == "mine":
        return qs.filter(Q(author=user) | Q(co_authors=user)).distinct()
    if mode == "incomplete":
        return qs.filter(research_review=True, evidence_note__regex=r"^\s*$")
    if mode == "failed":
        return qs.filter(render_failure__generation=F("render_generation"))
    if mode == "pending":
        return pending_renders(qs)
    if mode == "delayed":
        return pending_renders(qs).filter(
            render_pending_since__lte=timezone.now() - RENDER_DELAY
        )
    if mode in ("waiting", "running"):
        pending = pending_renders(qs)
        active = running_renders(qs)
        return (
            pending.filter(pk__in=active)
            if mode == "running"
            else pending.exclude(pk__in=active)
        )
    return qs


class EditorialFilter(admin.SimpleListFilter):
    title = "Editorial queue"
    parameter_name = "editorial"

    def lookups(self, request, model_admin):
        return (
            ("mine", "My writing"),
            ("incomplete", "Research missing evidence"),
            ("pending", "All pending renders"),
            ("delayed", "Render pending 10+ minutes"),
            ("waiting", "Awaiting render"),
            ("running", "Rendering"),
            ("failed", "Failed renders"),
        )

    def queryset(self, request, queryset):
        return articles(queryset, self.value(), request.user)


def quality(qs, mode):
    if mode == "alt":
        return qs.filter(asset_type="image", alt_text__regex=r"^\s*$")
    if mode == "failed":
        return qs.filter(
            Exists(
                AssetRendition.objects.filter(asset_id=OuterRef("pk"), status="failed")
            ),
        )
    if mode == "rights":
        return qs.filter(Q(credit__regex=r"^\s*$") | Q(license__regex=r"^\s*$"))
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
        enabled = SiteSettings.objects.filter(
            pk=1, enable_scheduled_publishing=True
        ).exists()
        for mode, label in [
            ("blocked", "Blocked schedules"),
            ("overdue", "Overdue schedules"),
        ]:
            link(
                label,
                "engine_post_changelist",
                Post.schedule_queue(Post.objects.all(), mode, enabled).count(),
                "?schedule=" + mode,
            )
    if can(request, "source"):
        from .source import review_sources

        for label, mode in [
            ("Broken source links", "broken"),
            ("Zotero PDF failures", "pdf"),
            ("Pending PDF checks", "pending"),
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
                "File rights to review",
                "desk_archive",
                SourceFile.objects.exclude(file="")
                .filter(rights_checked_at__isnull=True)
                .count(),
                "?show=unchecked",
            )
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
    if can_inspect(request.user):
        link("Worker status", "celery_status")
    saved = []
    for row in SavedQueue.objects.filter(user=request.user):
        if ma := queue_admin(request, row.model):
            url = reverse(f"admin:engine_{row.model}_changelist")
            query, summary = queue_params(request, ma, row.query)
            saved.append(
                (
                    row.pk,
                    row.name,
                    url + ("?" + query if query else ""),
                    ma.opts.verbose_name_plural,
                    summary,
                )
            )
    return {"links": links, "saved": saved, "delays": publication_delays(request)}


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
        delays=publication_delays(request, include_healthy=True),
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
    return stamp(
        proposal.source.updated_at,
        proposal.received,
        proposal.incoming,
        proposal.check_pdf,
    )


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
    if (
        proposal.check_pdf
        and source.zotero_key
        and source.zotero_library
        and not source.files.exists()
    ):
        from engine.bibliography.tasks import resume_reviewed_pdf

        source.zotero_pdf_issue = "pending"

        def dispatch_pdf():
            if not enqueue(
                request,
                resume_reviewed_pdf,
                source.pk,
                source.zotero_library,
                source.zotero_key,
            ):
                Source.objects.filter(
                    pk=source.pk,
                    zotero_library=source.zotero_library,
                    zotero_key=source.zotero_key,
                    zotero_pdf_issue="pending",
                ).update(zotero_pdf_issue="lookup")

        transaction.on_commit(dispatch_pdf)
    source.zotero_raw = proposal.incoming
    source.full_clean()
    source.save()
    proposal.delete()
    admin.site._registry[Source].log_change(
        request,
        source,
        "Reviewed Zotero changes. Imported " + (", ".join(accepted) or "no fields"),
    )


def run_summaries():
    names = {
        "attachments_unavailable": "No PDF",
        "attachments_downloaded": "PDFs downloaded",
        "attachments_skipped": "Already archived",
        "attachments_failed": "PDF failures",
        "attachments_lookup_failed": "Lookup failed",
        "attachments_transfer_failed": "Download failed",
    }
    for run in SyncRun.objects.all()[:10]:
        run.labels = {
            names.get(key, key.replace("_", " ")): value
            for key, value in run.counts.items()
        }
        yield run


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
                    if not enqueue(
                        request, sync_zotero_library, False, settings.library_scope
                    ):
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
        runs=run_summaries(),
    )


def archive_stamp(row):
    return stamp(
        row.pk, row.source_id, row.updated_at, row.file.name, row.sha256, row.is_public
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
            valid = archive_stamp(row) == request.POST.get("token")
            if request.POST.get("decision") == "review" and valid:
                note = request.POST.get("note", "").strip()
                if not note or len(note) > 500:
                    messages.error(
                        request,
                        "Record the basis for this decision in 1 to 500 characters.",
                    )
                else:
                    now = timezone.now()
                    SourceFile.objects.filter(pk=row.pk).update(
                        rights_checked_at=now,
                        rights_checked_by=request.user,
                        rights_note=note,
                        updated_at=now,
                    )
                    admin.site._registry[Source].log_change(
                        request,
                        row.source,
                        f"Reviewed file #{row.pk} · SHA-256 {row.sha256} · sharing {row.is_public}",
                    )
                    messages.success(
                        request, "Rights review recorded. Reader access was unchanged."
                    )
            elif (
                row.is_public
                and valid
                and request.POST.get("decision", "revoke") == "revoke"
            ):
                from engine.models.source import source_search_vector
                from engine.render_queue import refresh_source

                SourceFile.objects.filter(pk=row.pk).update(
                    is_public=False,
                    rights_checked_at=None,
                    rights_checked_by=None,
                    rights_note="",
                    updated_at=timezone.now(),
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
        return redirect(request.get_full_path())
    mode = request.GET.get("show", "shared")
    if mode == "unchecked":
        files = files.filter(rights_checked_at__isnull=True)
    elif mode == "shared":
        files = files.filter(is_public=True)
    elif mode == "legacy":
        files = files.exclude(file__startswith="research/")
    elif mode == "private":
        files = files.filter(is_public=False)
    cited = Source.objects.cited_publicly().filter(pk=OuterRef("source_id"))
    files = (
        files.select_related("source", "rights_checked_by")
        .annotate(live=Exists(cited))
        .order_by("-updated_at")
    )
    rows = Paginator(files, 25).get_page(request.GET.get("page"))
    for row in rows:
        row.legacy = not row.file.name.startswith("research/")
        row.token = archive_stamp(row)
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


def _media_history(request, assets, by_key):
    """Stream retained edits once per report. Group repeated historical uses per article."""
    from collections import Counter

    from engine.models import (
        EditorRecovery,
        PageWorkingCopy,
        PostRevision,
        PostWorkingCopy,
        PublishedEdition,
    )
    from engine.models.post import DiscardedCopy

    from .media_cleanup import reference_ids

    paths = {a.file.name: a.pk for a in assets.values() if a.file}
    paths.update(
        AssetRendition.objects.filter(asset_id__in=assets)
        .exclude(file="")
        .values_list("file", "asset_id")
    )
    by_id = {str(pk): pk for pk in assets}
    for kind, copy_model in [("post", PostWorkingCopy), ("page", PageWorkingCopy)]:
        if not can(request, kind):
            continue
        histories = []
        if request.user.has_perm(f"engine.change_{kind}"):
            histories.extend(
                [
                    ("Working copy", copy_model.objects.all(), "fields"),
                    (
                        "Recoverable discard",
                        DiscardedCopy.objects.filter(**{kind + "__isnull": False}),
                        "fields",
                    ),
                    (
                        "Your recovery",
                        EditorRecovery.objects.filter(kind=kind, editor=request.user),
                        "fields",
                    ),
                ]
            )
        if kind == "post" and can(request, "postrevision"):
            histories.extend(
                [
                    ("Revision", PostRevision.objects.all(), "content_markdown"),
                    ("Published edition", PublishedEdition.objects.all(), "snapshot"),
                ]
            )
        for label, rows, field in histories:
            matches = Counter()
            for owner, title, values in (
                rows.order_by()
                .values_list(kind + "_id", kind + "__title", field)
                .iterator(chunk_size=100)
            ):
                keys, files, ids = reference_ids(values)
                found = {by_id[i] for i in ids if i in by_id}
                found.update(by_key[key].pk for key in keys if key in by_key)
                found.update(paths[path] for path in files if path in paths)
                for pk in found:
                    matches[pk, owner, title] += 1
            for (pk, owner, title), count in matches.items():
                if owner:
                    url = reverse(f"admin:engine_{kind}_change", args=[owner])
                elif request.user.has_perm(f"engine.add_{kind}"):
                    url = reverse(f"admin:engine_{kind}_add")
                else:
                    continue
                assets[pk].locations.append(
                    (
                        title or f"{kind.title()} {owner or 'draft'}",
                        url,
                        f"{label} ({count})" if count > 1 else label,
                    )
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
            model._base_manager.only(
                "pk",
                "title",
                "slug",
                *fields,
                *(
                    ("status", "is_deleted", "visibility")
                    if model is Post
                    else ("is_active",)
                ),
            )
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
            if model is Post:
                state = (
                    "Trash"
                    if obj.is_deleted
                    else f"{obj.get_status_display()} · {obj.get_visibility_display()}"
                )
            else:
                state = "Active page" if obj.is_active else "Inactive page"
            for pk, where in found.items():
                assets[pk].locations.append(
                    (
                        obj.title or obj.slug,
                        reverse(f"admin:engine_{kind}_change", args=[obj.pk]),
                        state + " · " + ", ".join(where),
                    )
                )
    _media_history(request, assets, by_key)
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

"""
Admin configuration for the Source model (bibliography system).

Provides a rich interface for managing the source library with organized
fieldsets, custom display methods, search, and filtering.
"""

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.db.models import BooleanField, Count, Exists, FileField, OuterRef, Q, Value
from django.http import HttpResponseRedirect
from django.utils import timezone
from django.utils.html import format_html, format_html_join

from engine.archive_form import ArchiveReviewForm
from engine.models import SiteSettings, Source, SourceFile, UrlStatus
from engine.publication import live_posts

from .consolidate import MergePermission, consolidate
from .display import admin_change_link, mk_pill, muted
from .mixins import SoftDeleteAdminMixin, TrashFilter
from .research import existing, identify, normalized, search_sources


class CitedFilter(admin.SimpleListFilter):
    """Filter sources by whether any post cites them."""

    title = "cited in current posts"
    parameter_name = "cited"

    def lookups(self, request, model_admin):
        return (("yes", "Cited"), ("no", "Uncited"))

    def queryset(self, request, queryset):
        if self.value() == "yes":
            return queryset.filter(_cited_count__gt=0)
        if self.value() == "no":
            return queryset.filter(_cited_count=0)
        return queryset


def duplicate_candidates(library=None):
    from django.db.models.functions import Lower, Trim

    # Keep changelist annotations and joins out of the grouping query.
    base = (
        Source.objects.all()
        if library is None
        else Source.all_objects.filter(pk__in=library.order_by().values("pk"))
    )
    library = normalized(base).annotate(
        _title=Lower(Trim("title")),
        _url=Trim("url"),
        _id=Lower("_doi"),
        _book=Lower("_isbn"),
    )
    matches = Q()
    for field in ("_title", "_url", "_id", "_book"):
        repeated = (
            library.order_by()
            .exclude(**{field: ""})
            .values(field)
            .annotate(n=Count("pk"))
            .filter(n__gt=1)
            .values(field)
        )
        matches |= Q(**{field + "__in": repeated})
    return library.filter(matches)


def review_sources(active, mode):
    if mode == "duplicates":
        return active.filter(pk__in=duplicate_candidates(active).values("pk"))
    if mode == "broken":
        return active.filter(url_status=UrlStatus.BROKEN)
    if mode in ("pdf", "pending", "unavailable"):
        settings_row = SiteSettings.objects.filter(pk=1).first()
        if not settings_row:
            return active.none()
        active = active.filter(zotero_library=settings_row.library_scope)
        return (
            active.exclude(zotero_key="")
            .filter(
                zotero_pdf_issue__in=["transfer", "lookup"] if mode == "pdf" else [mode]
            )
            .filter(files__isnull=True)
        )
    if mode == "conflicts":
        return active.filter(proposal__isnull=False)
    if mode == "details":
        return active.filter(
            Q(authors=[]) | Q(issued_date__isnull=True) | Q(issued_date={})
        )
    raise ValueError("Unrecognized review filter")


def can_review_files(request):
    return request.user.has_perm("engine.view_sourcefile") or request.user.has_perm(
        "engine.change_sourcefile"
    )


class ReviewFilter(admin.SimpleListFilter):
    title = "Research review"
    parameter_name = "review"

    def lookups(self, request, model_admin):
        return (
            ("duplicates", "Possible duplicates"),
            ("conflicts", "Zotero conflicts"),
            ("pdf", "Zotero PDF failures"),
            ("pending", "PDF check pending"),
            ("unavailable", "No PDF available"),
            ("broken", "Broken links"),
            ("details", "Missing author or date"),
            ("due", "URL check due · 7 days"),
            ("links", "Broken or redirected"),
            *(
                [
                    ("waiting", "Sharing allowed without a live citation"),
                    ("legacy", "Legacy file location"),
                    ("unchecked", "File rights to review"),
                ]
                if can_review_files(request)
                else []
            ),
        )

    def queryset(self, request, queryset):
        from engine.bibliography.link_checker import models_Q_unchecked_or_stale

        mode = self.value()
        if not mode:
            return queryset
        if mode in (
            "duplicates",
            "broken",
            "details",
            "conflicts",
            "pdf",
            "pending",
            "unavailable",
        ):
            return review_sources(queryset, mode)
        if mode == "due":
            return queryset.exclude(url="").filter(
                models_Q_unchecked_or_stale(timezone.now() - timezone.timedelta(days=7))
            )
        if mode == "links":
            return queryset.filter(
                url_status__in=[UrlStatus.BROKEN, UrlStatus.REDIRECT]
            )
        if mode in ("waiting", "legacy", "unchecked"):
            if not can_review_files(request):
                return queryset.none()
            files = SourceFile.objects.filter(source_id=OuterRef("pk")).exclude(file="")
            if mode == "unchecked":
                return queryset.filter(
                    Exists(files.filter(rights_checked_at__isnull=True))
                )
            if mode == "waiting":
                return queryset.filter(Exists(files.filter(is_public=True))).exclude(
                    pk__in=Source.objects.cited_publicly()
                )
            return queryset.filter(Exists(files.exclude(file__startswith="research/")))
        return queryset


class SourceForm(forms.ModelForm):
    distinct_work = forms.BooleanField(
        required=False,
        label="Separate work with a shared identifier",
        help_text="Use only after reviewing a match, for example for separate chapters in one book.",
    )

    class Meta:
        model = Source
        fields = "__all__"
        help_texts = {
            "archive_consent": "Allow external Wayback submission of this public URL. Requires site opt-in and a live public citation. Changing the URL resets consent. File sharing is separate.",
            "abstract": "Searchable and included in citation metadata. Keep private observations in Note.",
        }

    def clean(self):
        data = super().clean()
        for field in ("doi", "isbn", "url"):
            raw = data.get(field)
            if not raw or (self.instance.pk and raw == getattr(self.instance, field)):
                continue
            kind, value = identify(raw)
            if kind == field or (field == "url" and kind == "doi"):
                if kind == field:
                    data[field] = value
                if data.get("distinct_work"):
                    continue
                found = existing(kind, value)
                if found and found.pk != self.instance.pk:
                    self.add_error(
                        field,
                        f"Already in Sources as @{found.citation_key}. Review that record before adding another.",
                    )
        return data


class SourceFileInline(admin.StackedInline):
    """Archived files for a source — upload, label, and visibility control."""

    model = SourceFile
    form = ArchiveReviewForm
    template = "admin/engine/source/files.html"
    view_on_site = False
    extra = 0
    verbose_name = "research file"
    verbose_name_plural = "Research files"
    # Do not invoke the storage URL or expose an object key in a clearable widget.
    formfield_overrides = {FileField: {"widget": forms.FileInput}}

    def get_queryset(self, request):
        return (
            super()
            .get_queryset(request)
            .annotate(
                _can_open=Value(
                    request.user.has_perm("engine.view_sourcefile"),
                    output_field=BooleanField(),
                ),
                _live=Exists(
                    Source.objects.cited_publicly().filter(pk=OuterRef("source_id"))
                ),
                _shared=Exists(
                    SourceFile.objects.filter(file=OuterRef("file")).exclude(
                        pk=OuterRef("pk")
                    )
                ),
            )
        )

    fields = (
        "download_link",
        "reader_access",
        "archive_info",
        "kind",
        "provenance",
        "size_display",
        "sha256_short",
        "file",
        "label",
        "is_public",
    )
    readonly_fields = (
        "download_link",
        "reader_access",
        "archive_info",
        "kind",
        "provenance",
        "size_display",
        "sha256_short",
    )

    @admin.display(description="Access file")
    def download_link(self, obj):
        if (
            not obj.pk
            or not obj.file
            or obj.source.is_deleted
            or not (obj._can_open or (obj.is_public and obj._live))
        ):
            return "—"
        url = obj.get_absolute_url()
        preview = (
            format_html(
                '<a href="{}" target="_blank" rel="noopener">Preview PDF</a> · ', url
            )
            if obj.extension == "pdf" and obj.kind == "pdf"
            else ""
        )
        return format_html('{}<a href="{}?download=1">Download</a>', preview, url)

    @admin.display(description="Reader access · saved")
    def reader_access(self, obj):
        if not obj.pk or not obj.is_public or obj.source.is_deleted:
            return "Private"
        return (
            "Public via live citation"
            if obj._live
            else "Allowed · waiting for live citation"
        )

    @admin.display(description="Storage and indexing")
    def archive_info(self, obj):
        if not obj.pk or not obj.file:
            return "Private archive on upload"
        location = (
            "Private archive"
            if obj.file.name.startswith("research/")
            else "Legacy location · review access"
        )
        text = "Text extracted" if obj.extracted_text else "No extracted text yet"
        return " · ".join(
            [location, text, "Shared copy" if obj._shared else "Single copy"]
        )

    @admin.display(description="Size")
    def size_display(self, obj):
        if not obj.pk or not obj.size:
            return "—"
        size = float(obj.size)
        for unit in ("B", "KB", "MB", "GB"):
            if size < 1024 or unit == "GB":
                return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
            size /= 1024

    @admin.display(description="SHA-256")
    def sha256_short(self, obj):
        if obj.pk and obj.sha256:
            return format_html("<code>{}</code>", obj.sha256[:12])
        return "—"


@admin.register(Source)
class SourceAdmin(MergePermission, SoftDeleteAdminMixin, admin.ModelAdmin):
    class Media:
        js = ("js/admin-source.js", "js/admin-clipboard.js")
        css = {"all": ("css/admin-common.css",)}

    form = SourceForm
    inlines = [SourceFileInline]

    def save_formset(self, request, form, formset, change):
        super().save_formset(request, form, formset, change)
        if formset.model is SourceFile:
            from engine.archive_form import log_reviews

            log_reviews(self, request, formset)

    def get_fieldsets(self, request, obj=None):
        sections = super().get_fieldsets(request, obj)
        if self.has_change_permission(request, obj) or (
            not obj and self.has_add_permission(request)
        ):
            return sections
        return [
            (
                title,
                {
                    **options,
                    "fields": tuple(
                        name for name in options["fields"] if name != "distinct_work"
                    ),
                },
            )
            for title, options in sections
        ]

    def get_readonly_fields(self, request, obj=None):
        return self.readonly_fields + (("citation_key",) if obj else ())

    def get_search_results(self, request, queryset, search_term):
        return search_sources(
            queryset, search_term, ranked="o" not in request.GET
        ), False

    def render_change_form(self, request, context, *args, **kwargs):
        context["archive_ready"] = settings.TESTING or bool(
            settings.PRIVATE_ARCHIVE_BUCKET
            and settings.PRIVATE_ARCHIVE_BUCKET != settings.AWS_STORAGE_BUCKET_NAME
        )
        return super().render_change_form(request, context, *args, **kwargs)

    change_form_template = "admin/engine/source/change_form.html"

    list_display = (
        "work_title",
        "first_author_display",
        "year_display",
        "source_kind",
        "cited_count_display",
        "url_status_display",
        "citation_key_display",
    )
    list_filter = (
        TrashFilter,
        "source_type",
        "url_status",
        CitedFilter,
        ReviewFilter,
        "created_at",
    )
    search_fields = (
        "citation_key",
        "title",
        "doi",
        "isbn",
        "authors",
        "url",
        "abstract",
    )
    search_help_text = "Search title, name, organization, year, key, DOI, ISBN, URL, venue or abstract."
    ordering = ("-created_at",)
    list_per_page = 50
    actions = [
        "rename_key",
        "merge_sources",
        "soft_delete_selected",
        "restore_selected",
        "fetch_metadata_from_doi",
        "fetch_metadata_from_url",
        "check_urls",
        "sync_from_zotero",
    ]

    fieldsets = (
        (
            "Identity",
            {
                "fields": ("citation_key", "source_type", "title"),
                "description": "Leave the key blank to generate one. Saved keys stay fixed to protect existing citations.",
            },
        ),
        (
            "Authors & Editors",
            {
                "fields": ("authors", "editors", "translators"),
                "description": "Use CSL name format: "
                '[{"family": "Smith", "given": "John"}] or '
                '[{"literal": "World Health Organization"}]',
            },
        ),
        (
            "Publication Details",
            {
                "fields": (
                    "container_title",
                    ("publisher", "publisher_place"),
                    ("volume", "issue"),
                    ("page", "edition"),
                ),
            },
        ),
        (
            "Dates",
            {
                "fields": ("issued_date", "accessed_date"),
                "description": "Use CSL date format: "
                '{"date-parts": [[2024, 3, 15]]}. '
                "Partial dates supported (year-only, year-month).",
            },
        ),
        (
            "Identifiers",
            {
                "fields": ("doi", "isbn", "issn", "pmid", "url", "distinct_work"),
                "description": "Lookup contacts Crossref, Open Library or the URL you enter. Review proposed fields before saving.",
            },
        ),
        (
            "Content",
            {
                "fields": ("abstract", "language", "note"),
                "classes": ("collapse",),
            },
        ),
        (
            "Citations",
            {
                "fields": ("cited_in_posts",),
                "description": "Saved post citations count each article once. Further reading is curated separately.",
            },
        ),
        (
            "URL Health",
            {
                "description": "Check redirected links and replace broken URLs or provide an archived alternative. A failed check may also mean a blocked request or timeout.",
                "fields": (
                    "archive_consent",
                    "url_status",
                    "url_last_checked",
                    "url_check_count",
                    "url_archive",
                ),
                "classes": ("collapse",),
            },
        ),
        (
            "Zotero",
            {
                "description": "A Zotero key links this record to an imported item. Review local corrections before running a bulk re-import.",
                "fields": (
                    "zotero_connection",
                    "zotero_library",
                    "zotero_key",
                    "zotero_version",
                    "zotero_raw",
                ),
                "classes": ("collapse",),
            },
        ),
        (
            "System",
            {
                "fields": ("csl_json", "search_vector"),
                "classes": ("collapse",),
                "description": "Auto-generated fields. CSL-JSON is rebuilt on every save.",
            },
        ),
    )

    readonly_fields = (
        "csl_json",
        "search_vector",
        "cited_in_posts",
        "url_last_checked",
        "url_check_count",
        "zotero_key",
        "zotero_library",
        "zotero_version",
        "zotero_raw",
        "zotero_connection",
    )

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        if can_review_files(request):
            files = SourceFile.objects.filter(source_id=OuterRef("pk")).exclude(file="")
            qs = qs.annotate(
                _approved=Exists(files.filter(is_public=True)),
                _unchecked=Exists(files.filter(rights_checked_at__isnull=True)),
                _legacy=Exists(files.exclude(file__startswith="research/")),
                _live_access=Exists(
                    Source.objects.cited_publicly().filter(pk=OuterRef("pk"))
                ),
            )
        return qs.annotate(
            _cited_count=Count(
                "post_citations",
                filter=Q(post_citations__post__is_deleted=False),
                distinct=True,
            ),
            _conflict=Q(proposal__isnull=False),
            _archived=Exists(SourceFile.objects.filter(source_id=OuterRef("pk"))),
        )

    # -- Custom display methods --

    @admin.display(description="Library sync")
    def zotero_connection(self, obj):
        settings_row = (
            SiteSettings.objects.filter(pk=1)
            .only(
                "zotero_library_id",
                "zotero_library_type",
                "zotero_api_key",
                "zotero_last_sync_at",
            )
            .first()
        )
        if not settings_row or not (
            settings_row.zotero_library_id and settings_row.zotero_api_key
        ):
            return "No library configured"
        if obj.zotero_key and obj.zotero_library != settings_row.library_scope:
            return "Inactive library · this source will not be synced"
        if not settings_row.zotero_last_sync_at:
            return "Configured · no recorded sync"
        return "Last library sync · " + timezone.localtime(
            settings_row.zotero_last_sync_at
        ).strftime("%b %d, %Y %H:%M %Z")

    @admin.display(description="Citing posts", ordering="_cited_count")
    def cited_count_display(self, obj):
        count = getattr(obj, "_cited_count", None)
        if count is None:
            count = obj.post_citations.filter(post__is_deleted=False).count()
        return count if count else muted("0")

    @admin.display(description="Cited in")
    def cited_in_posts(self, obj):
        if not obj or not obj.pk:
            return muted("Save the source first.")

        def group(title, entries):
            rows = format_html_join(
                "",
                "<li>{} {}</li>",
                (
                    (
                        admin_change_link(item, item.title),
                        mk_pill(
                            status,
                            "success" if status == "Live" else "muted",
                            size="sm",
                        ),
                    )
                    for item, status in entries
                ),
            )
            return (
                format_html("<strong>{}</strong><ul>{}</ul>", title, rows)
                if rows
                else ""
            )

        def posts(relation):
            for row in (
                relation.select_related("post")
                .annotate(is_live=live_posts("post__"))
                .order_by("post__title")
            ):
                post = row.post
                status = "Deleted" if post.is_deleted else post.get_status_display()
                if status == "Published":
                    status = "Published · not public now"
                yield post, "Live" if row.is_live else status

        recommendations = list(posts(obj.further_reading_entries))
        recommendations.extend(
            (row.page, "Active page" if row.page.is_active else "Inactive page")
            for row in obj.page_further_reading_entries.select_related("page")
        )
        cited = list(posts(obj.post_citations))
        return format_html(
            "{}{}",
            group(f"Cited in posts ({len(cited)})", cited)
            or muted("Not cited in any post yet."),
            group("Further reading", recommendations),
        )

    @admin.display(description="Key", ordering="citation_key")
    def citation_key_display(self, obj):
        if obj.is_deleted:
            return format_html("<code>{}</code>", obj.citation_key)
        return format_html(
            '<code>{}</code> <button type="button" class="mk-copy-btn" data-clipboard-text="[@{}]">Copy</button>',
            obj.citation_key,
            obj.citation_key,
        )

    @admin.display(description="Title", ordering="title")
    def work_title(self, obj):
        title = obj.title or obj.citation_key
        if obj.merged_into_id:
            return format_html("{} · Merged", title)
        if obj.is_deleted:
            return format_html("{} · In trash", title)
        flags = []
        if hasattr(obj, "_approved") and obj._archived:
            if obj._approved:
                flags.append(
                    mk_pill(
                        "Reader access"
                        if obj._live_access
                        else "Approved · awaiting citation",
                        "success" if obj._live_access else "warn",
                    )
                )
            else:
                flags.append(mk_pill("Sharing off", "muted"))
            if obj._legacy:
                flags.append(mk_pill("Legacy file", "warn"))
            if obj._unchecked:
                flags.append(mk_pill("Review rights", "warn"))
        if obj._conflict:
            flags.append(mk_pill("Zotero conflict", "warn"))
        if obj.zotero_key and obj.zotero_pdf_issue and not obj._archived:
            flags.append(
                mk_pill(
                    obj.get_zotero_pdf_issue_display(),
                    "warn"
                    if obj.zotero_pdf_issue in ("lookup", "transfer")
                    else "muted",
                )
            )
        if flags:
            return format_html(
                '{}<span class="list-detail">{}</span>',
                title,
                format_html_join(" ", "{}", ((flag,) for flag in flags)),
            )
        return title

    @admin.display(description="Type", ordering="source_type")
    def source_kind(self, obj):
        return obj.get_source_type_display()

    @admin.display(description="First author")
    def first_author_display(self, obj):
        return obj.first_author or muted()

    @admin.display(description="Year")
    def year_display(self, obj):
        return obj.year or muted()

    @admin.display(description="URL", ordering="url_status")
    def url_status_display(self, obj):
        if not obj.url:
            return muted()
        pill_class = {
            UrlStatus.OK: "mk-pill--success",
            UrlStatus.REDIRECT: "mk-pill--warn",
            UrlStatus.BROKEN: "mk-pill--danger",
            UrlStatus.ARCHIVED: "mk-pill--info",
            UrlStatus.UNCHECKED: "mk-pill--muted",
        }.get(obj.url_status, "mk-pill--muted")
        return format_html(
            '<span class="mk-pill {}">{}</span>',
            pill_class,
            obj.get_url_status_display(),
        )

    # -- Per-object change-form buttons --

    def response_change(self, request, obj):
        """Support old save-and-fetch submissions and explicit Save and check URL.

        These run synchronously so the author sees fields fill in on the
        reload — unlike the bulk changelist actions, which queue on Celery.
        The regular form save has already happened by the time this runs.
        """
        if "_fetch_doi" in request.POST:
            return self._fetch_and_redirect(request, obj, "doi")
        if "_fetch_url" in request.POST:
            return self._fetch_and_redirect(request, obj, "url")
        if "_check_url" in request.POST:
            return self._check_url_and_redirect(request, obj)
        return super().response_change(request, obj)

    def _fetch_and_redirect(self, request, obj, resolve_type):
        from engine.bibliography.metadata_resolvers import (
            apply_metadata_to_source,
            resolve_doi,
            resolve_url,
        )

        value = getattr(obj, resolve_type, "")
        if not value:
            messages.warning(
                request,
                f"This source has no {resolve_type.upper()} to fetch from.",
            )
            return HttpResponseRedirect(request.path)

        resolver = resolve_doi if resolve_type == "doi" else resolve_url
        try:
            csl_data = resolver(value)
        except Exception:
            csl_data = None
        if not csl_data:
            messages.error(request, f"Could not fetch metadata for {value}.")
            return HttpResponseRedirect(request.path)

        updated = apply_metadata_to_source(obj, csl_data)
        if updated:
            obj.save()
            messages.success(
                request,
                f"Filled from {resolve_type.upper()}: {', '.join(updated)}.",
            )
        else:
            messages.info(request, "No empty fields to fill — nothing was changed.")
        return HttpResponseRedirect(request.path)

    def _check_url_and_redirect(self, request, obj):
        from engine.bibliography.link_checker import (
            check_url,
            check_wayback_machine,
        )

        if not obj.url:
            messages.warning(request, "This source has no URL to check.")
            return HttpResponseRedirect(request.path)

        result = check_url(obj.url)
        status = result["status"]
        archive_url = obj.url_archive
        if status == "broken" and obj.may_archive:
            archive_url = check_wayback_machine(obj.url) or archive_url
            if archive_url and archive_url != obj.url_archive:
                status = "archived"
        Source.objects.filter(pk=obj.pk, url=obj.url).update(
            url_status=status,
            url_last_checked=timezone.now(),
            url_check_count=obj.url_check_count + 1,
            url_archive=archive_url,
        )
        if status != obj.url_status or archive_url != obj.url_archive:
            from engine.render_queue import refresh_source

            refresh_source(obj.pk)
        level = messages.SUCCESS if status in ("ok", "redirect") else messages.WARNING
        messages.add_message(
            request, level, f"URL check complete: status is “{status}”."
        )
        return HttpResponseRedirect(request.path)

    def has_change_permission(self, request, obj=None):
        return not (obj and obj.merged_into_id) and super().has_change_permission(
            request, obj
        )

    @admin.action(
        description="Merge two sources · review impact", permissions=["merge"]
    )
    def merge_sources(self, request, queryset):
        return consolidate(self, request, queryset, "merge_sources")

    @admin.action(
        description="Rename citation key · review impact", permissions=["change"]
    )
    def rename_key(self, request, queryset):
        return consolidate(self, request, queryset, "rename_key")

    # -- Admin actions --
    #
    # These fetch external URLs (DOI/CrossRef, arbitrary web pages, the Zotero
    # API), each up to the resolver timeout. Running them inline would time out
    # the admin request for anything but a tiny selection, so they are queued on
    # Celery; results land on the sources and in Task Results / the Celery
    # status page. The .delay() is guarded so a dead broker reports an error
    # instead of 500-ing the action.

    def _queue(self, request, task, *args, queued_msg=""):
        try:
            task.delay(*args)
        except Exception as exc:  # broker unreachable
            self.message_user(
                request,
                f"Could not queue background task (broker unreachable?): {exc}",
                level=messages.ERROR,
            )
            return False
        self.message_user(request, queued_msg, level=messages.SUCCESS)
        return True

    def _queue_metadata_fetch(self, request, queryset, resolve_type, exclude_field):
        from engine.bibliography.tasks import fetch_metadata_for_source

        ids = list(queryset.exclude(**{exclude_field: ""}).values_list("pk", flat=True))
        try:
            for pk in ids:
                fetch_metadata_for_source.delay(pk, resolve_type)
        except Exception as exc:  # broker unreachable
            self.message_user(
                request,
                f"Could not queue task (broker unreachable?): {exc}",
                level=messages.ERROR,
            )
            return
        self.message_user(
            request,
            f"Queued {resolve_type.upper()} metadata fetch for {len(ids)} "
            "source(s). Results appear on the sources shortly (see Task Results).",
            level=messages.SUCCESS,
        )

    @admin.action(
        permissions=["change"], description="Fetch metadata from DOI (background)"
    )
    def fetch_metadata_from_doi(self, request, queryset):
        self._queue_metadata_fetch(request, queryset, "doi", "doi")

    @admin.action(
        permissions=["change"], description="Fetch metadata from URL (background)"
    )
    def fetch_metadata_from_url(self, request, queryset):
        self._queue_metadata_fetch(request, queryset, "url", "url")

    @admin.action(
        permissions=["change"], description="Check URLs for availability (background)"
    )
    def check_urls(self, request, queryset):
        from engine.bibliography.tasks import check_source_urls_for_ids

        ids = list(queryset.exclude(url="").values_list("pk", flat=True))
        self._queue(
            request,
            check_source_urls_for_ids,
            ids,
            queued_msg=f"Queued URL availability check for {len(ids)} source(s). "
            "Check the URL status column in Sources.",
        )

    @admin.action(
        permissions=["change"],
        description="Sync Zotero metadata and retry missing first PDFs",
    )
    def sync_from_zotero(self, request, queryset):
        from engine.bibliography.tasks import resync_zotero_sources

        settings_row = SiteSettings.objects.filter(pk=1).first()
        if (
            not settings_row
            or not settings_row.library_scope
            or not settings_row.zotero_api_key
        ):
            self.message_user(
                request, "Connect a library before importing.", level=messages.WARNING
            )
            return
        ids = list(
            queryset.filter(zotero_library=settings_row.library_scope)
            .exclude(zotero_key="")
            .values_list("pk", flat=True)
        )
        if not ids:
            self.message_user(
                request,
                "No selected sources belong to the active library.",
                level=messages.WARNING,
            )
            return
        self._queue(
            request,
            resync_zotero_sources,
            ids,
            queued_msg=f"Queued Zotero re-import for {len(ids)} source(s). "
            "Check Zotero review for metadata and first PDF results. Existing files are kept.",
        )

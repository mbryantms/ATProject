"""
Source model for the bibliography system.

A centralized, universal source library. Every citable item — journal articles,
books, chapters, web pages, videos, reports, legislation, software, datasets,
interviews, and any other reference type — is stored as a single record.

Uses the CSL (Citation Style Language) type taxonomy and stores both structured
queryable fields and a canonical CSL-JSON representation for citation formatting.
"""

import logging

from django.conf import settings
from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVectorField
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, RegexValidator
from django.db import models, transaction

from engine.archive_storage import ArchiveStorage
from engine.bibliography.citation_keys import (
    CITATION_KEY_PATTERN,
    generate_citation_key,
    resolve_collision,
)
from engine.publication import live_posts

from .base import (
    SoftDeleteManager,
    SoftDeleteModel,
    SoftDeleteQuerySet,
    TimeStampedModel,
)

logger = logging.getLogger(__name__)


class SourceType(models.TextChoices):
    """CSL type taxonomy — the standard used by Zotero, Mendeley, and Pandoc."""

    ARTICLE = "article", "Article"
    ARTICLE_JOURNAL = "article-journal", "Journal Article"
    ARTICLE_MAGAZINE = "article-magazine", "Magazine Article"
    ARTICLE_NEWSPAPER = "article-newspaper", "Newspaper Article"
    BILL = "bill", "Bill"
    BOOK = "book", "Book"
    BROADCAST = "broadcast", "Broadcast"
    CHAPTER = "chapter", "Book Chapter"
    CLASSIC = "classic", "Classic"
    COLLECTION = "collection", "Collection"
    DATASET = "dataset", "Dataset"
    DOCUMENT = "document", "Document"
    ENTRY = "entry", "Entry"
    ENTRY_DICTIONARY = "entry-dictionary", "Dictionary Entry"
    ENTRY_ENCYCLOPEDIA = "entry-encyclopedia", "Encyclopedia Entry"
    EVENT = "event", "Event"
    FIGURE = "figure", "Figure"
    GRAPHIC = "graphic", "Graphic"
    HEARING = "hearing", "Hearing"
    INTERVIEW = "interview", "Interview"
    LEGAL_CASE = "legal_case", "Legal Case"
    LEGISLATION = "legislation", "Legislation"
    MANUSCRIPT = "manuscript", "Manuscript"
    MAP = "map", "Map"
    MOTION_PICTURE = "motion_picture", "Film"
    MUSICAL_SCORE = "musical_score", "Musical Score"
    PAMPHLET = "pamphlet", "Pamphlet"
    PAPER_CONFERENCE = "paper-conference", "Conference Paper"
    PATENT = "patent", "Patent"
    PERFORMANCE = "performance", "Performance"
    PERIODICAL = "periodical", "Periodical"
    PERSONAL_COMMUNICATION = "personal_communication", "Personal Communication"
    POST = "post", "Post"
    POST_WEBLOG = "post-weblog", "Blog Post"
    REGULATION = "regulation", "Regulation"
    REPORT = "report", "Report"
    REVIEW = "review", "Review"
    REVIEW_BOOK = "review-book", "Book Review"
    SOFTWARE = "software", "Software"
    SONG = "song", "Song"
    SPEECH = "speech", "Speech"
    STANDARD = "standard", "Standard"
    THESIS = "thesis", "Thesis"
    TREATY = "treaty", "Treaty"
    WEBPAGE = "webpage", "Web Page"


class UrlStatus(models.TextChoices):
    """URL health check status."""

    UNCHECKED = "unchecked", "Unchecked"
    OK = "ok", "OK"
    REDIRECT = "redirect", "Redirect"
    BROKEN = "broken", "Broken"
    ARCHIVED = "archived", "Archived"


class SourceQuerySet(SoftDeleteQuerySet):
    """Custom queryset for Source with domain-specific filters."""

    def by_type(self, source_type):
        return self.filter(source_type=source_type)

    def with_doi(self):
        return self.exclude(doi="")

    def with_url(self):
        return self.exclude(url="")

    def broken_urls(self):
        return self.filter(url_status=UrlStatus.BROKEN)

    def unchecked_urls(self):
        return self.filter(url_status=UrlStatus.UNCHECKED).exclude(url="")

    def from_zotero(self):
        return self.exclude(zotero_key="")

    def cited(self):
        """Sources that are cited in at least one post."""
        return self.filter(post_citations__isnull=False).distinct()

    def cited_publicly(self):
        """Sources cited in at least one published, public, live post."""
        return self.filter(live_posts("post_citations__post__")).distinct()


class SourceManager(SoftDeleteManager):
    """Manager for Source that uses SourceQuerySet."""

    def get_queryset(self):
        return SourceQuerySet(self.model, using=self._db).alive()

    def by_type(self, source_type):
        return self.get_queryset().by_type(source_type)

    def with_doi(self):
        return self.get_queryset().with_doi()

    def with_url(self):
        return self.get_queryset().with_url()

    def broken_urls(self):
        return self.get_queryset().broken_urls()

    def unchecked_urls(self):
        return self.get_queryset().unchecked_urls()

    def from_zotero(self):
        return self.get_queryset().from_zotero()

    def cited(self):
        return self.get_queryset().cited()

    def cited_publicly(self):
        return self.get_queryset().cited_publicly()


citation_key_validator = RegexValidator(
    regex=CITATION_KEY_PATTERN,
    message="Citation key must start with a letter or digit, and contain only "
    "lowercase letters, digits, hyphens, and underscores.",
)


def source_search_vector():
    """
    Weighted SearchVector expression for Source rows.

    Shared by the signal handlers (per-row refresh) and the
    rebuild_search_vectors task (bulk backfill). ``authors`` is a JSONField,
    so it's cast to text — noisy but sufficient for name lookups. Extracted
    full text from archived files joins at weight D via a correlated
    subquery, capped so the combined tsvector stays under Postgres's 1MB
    limit.
    """
    from django.contrib.postgres.lookups import Unaccent
    from django.contrib.postgres.search import SearchVector
    from django.db.models import OuterRef, StringAgg, Subquery, Value
    from django.db.models.functions import Cast, Coalesce, Left

    file_text = Left(
        Coalesce(
            Subquery(
                SourceFile.objects.filter(source=OuterRef("pk"), is_public=True)
                .exclude(extracted_text="")
                .values("source")
                .annotate(
                    txt=StringAgg(Left("extracted_text", 150_000), delimiter=Value(" "))
                )
                .values("txt")[:1]
            ),
            Value(""),
        ),
        300_000,
    )

    return (
        SearchVector(Unaccent("title"), weight="A", config="english")
        + SearchVector("citation_key", weight="A", config="english")
        + SearchVector(Unaccent("container_title"), weight="B", config="english")
        + SearchVector(
            Unaccent(Cast("authors", models.TextField())), weight="B", config="english"
        )
        + SearchVector(Unaccent("abstract"), weight="C", config="english")
        + SearchVector(Unaccent(file_text), weight="D", config="english")
    )


class Source(TimeStampedModel, SoftDeleteModel):
    """
    A citable source in the universal source library.

    Stores both structured, queryable fields and a canonical CSL-JSON blob.
    The structured fields power admin search/filtering/display. The CSL-JSON
    is the input for the citation formatting engine (citeproc-js).
    """

    merged_into = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="merged_records",
        editable=False,
    )
    # -- Identity --
    citation_key = models.CharField(
        max_length=120,
        unique=True,
        db_index=True,
        blank=True,
        validators=[citation_key_validator],
        help_text='Unique key for citations, e.g., "smith2024climate". '
        "Auto-generated if left blank.",
    )
    source_type = models.CharField(
        max_length=40,
        choices=SourceType.choices,
        default=SourceType.WEBPAGE,
        db_index=True,
        help_text="CSL source type.",
    )
    title = models.TextField(
        help_text="Full title of the source.",
    )

    # -- People (CSL name-variable format) --
    authors = models.JSONField(
        default=list,
        blank=True,
        help_text='List of author objects: [{"family": "Smith", "given": "John"}, ...]',
    )
    editors = models.JSONField(
        default=list,
        blank=True,
        help_text="List of editor objects in CSL name-variable format.",
    )
    translators = models.JSONField(
        default=list,
        blank=True,
        help_text="List of translator objects in CSL name-variable format.",
    )

    # -- Publication metadata --
    container_title = models.CharField(
        max_length=500,
        blank=True,
        help_text="Journal, book, or website name.",
    )
    publisher = models.CharField(max_length=300, blank=True)
    publisher_place = models.CharField(
        max_length=200,
        blank=True,
        help_text="City of publication.",
    )
    volume = models.CharField(max_length=20, blank=True)
    issue = models.CharField(max_length=20, blank=True)
    page = models.CharField(
        max_length=50,
        blank=True,
        help_text='Page range, e.g., "100-115".',
    )
    edition = models.CharField(max_length=50, blank=True)

    # -- Dates (CSL date-parts format for partial dates) --
    issued_date = models.JSONField(
        null=True,
        blank=True,
        help_text='CSL date, e.g., {"date-parts": [[2024, 3, 15]]}. '
        "Supports partial dates (year-only, year-month).",
    )
    accessed_date = models.JSONField(
        null=True,
        blank=True,
        help_text="Date the source was last accessed (for web sources).",
    )

    # -- Identifiers --
    doi = models.CharField(
        "DOI",
        max_length=200,
        blank=True,
        db_index=True,
        help_text='Digital Object Identifier, e.g., "10.1038/s41558-024-01234-5".',
    )
    isbn = models.CharField(
        "ISBN",
        max_length=20,
        blank=True,
    )
    issn = models.CharField(
        "ISSN",
        max_length=20,
        blank=True,
    )
    pmid = models.CharField(
        "PubMed ID",
        max_length=20,
        blank=True,
    )
    url = models.URLField(
        "URL",
        max_length=2000,
        blank=True,
    )

    # -- Content --
    abstract = models.TextField(blank=True)
    language = models.CharField(max_length=12, default="en", blank=True)
    archive_consent = models.BooleanField(
        default=False,
        help_text="Allow external Wayback submission of this public URL when cited publicly. Requires site opt-in.",
    )
    note = models.TextField(
        blank=True,
        help_text="Internal notes. Excluded from public search and citation exports.",
    )

    # -- Canonical CSL-JSON (auto-synced on save) --
    csl_json = models.JSONField(
        "CSL-JSON",
        default=dict,
        blank=True,
        help_text="Canonical CSL-JSON representation. Auto-generated from structured fields.",
    )

    # -- Zotero sync tracking (Phase 4) --
    zotero_key = models.CharField(
        max_length=50,
        blank=True,
        db_index=True,
        help_text="Zotero item key for sync tracking.",
    )
    zotero_library = models.CharField(
        max_length=64, blank=True, editable=False, default="", db_index=True
    )
    zotero_pdf_issue = models.CharField(
        max_length=12,
        blank=True,
        default="",
        editable=False,
        choices=[
            ("lookup", "PDF lookup failed"),
            ("transfer", "PDF download failed"),
            ("pending", "PDF check pending"),
            ("unavailable", "No PDF available"),
        ],
    )
    zotero_version = models.IntegerField(
        null=True,
        blank=True,
        help_text="Zotero library version at last sync.",
    )
    zotero_raw = models.JSONField(
        null=True,
        blank=True,
        help_text="Raw Zotero JSON data.",
    )

    # -- URL health (Phase 7) --
    url_status = models.CharField(
        max_length=20,
        choices=UrlStatus.choices,
        default=UrlStatus.UNCHECKED,
        db_index=True,
    )
    url_last_checked = models.DateTimeField(null=True, blank=True)
    url_check_count = models.PositiveIntegerField(default=0)
    url_archive = models.URLField(
        max_length=2000,
        blank=True,
        help_text="Wayback Machine or other archive URL.",
    )

    # -- File storage: see SourceFile below (related_name="files") --

    # -- Search --
    search_vector = SearchVectorField(null=True, blank=True)

    # -- Managers --
    objects = SourceManager()
    all_objects = models.Manager()

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            GinIndex(fields=["search_vector"], name="source_vector_gin"),
            models.Index(fields=["source_type", "is_deleted"]),
            models.Index(fields=["url_status", "url_last_checked"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(citation_key__regex=r"^[a-z0-9][a-z0-9_-]*$"),
                name="valid_citation_key_format",
            ),
        ]

    def __str__(self):
        return f"{self.citation_key}: {self.title[:80]}"

    @property
    def may_archive(self):
        from urllib.parse import urlsplit

        if not (settings.WAYBACK_AUTO_SUBMIT and self.archive_consent and self.url):
            return False
        url = urlsplit(self.url)
        return (
            url.scheme in ("http", "https")
            and not (url.query or url.fragment or url.username or url.password)
            and Source.objects.cited_publicly().filter(pk=self.pk).exists()
        )

    def _generate_citation_key(self):
        """Auto-generate a citation key from author + year + title."""
        base_key = generate_citation_key(
            authors=self.authors or [],
            issued_date=self.issued_date,
            title=self.title or "",
        )
        # Collect existing keys (including soft-deleted) for collision check
        existing_keys = set(
            Source.all_objects.filter(citation_key__startswith=base_key).values_list(
                "citation_key", flat=True
            )
        )
        from .desk import CitationAlias

        existing_keys.update(
            CitationAlias.objects.filter(key__startswith=base_key).values_list(
                "key", flat=True
            )
        )
        # Exclude our own key if updating
        if self.pk:
            try:
                existing_keys.discard(Source.all_objects.get(pk=self.pk).citation_key)
            except Source.DoesNotExist:
                pass
        return resolve_collision(base_key, existing_keys)

    def clean(self):
        """Auto-generate citation key and CSL-JSON before validation."""
        super().clean()

        if not self.citation_key:
            self.citation_key = self._generate_citation_key()

        self._check_key()
        self.csl_json = self._build_csl_json()

    def _check_key(self):
        from .desk import CitationAlias

        if (
            not self.merged_into_id
            and CitationAlias.objects.filter(key=self.citation_key).exists()
        ):
            raise ValidationError(
                {"citation_key": "This key is reserved by a previous citation."}
            )

    @transaction.atomic
    def save(self, *args, **kwargs):
        if self._state.adding and self.zotero_key and not self.zotero_library:
            from engine.models import SiteSettings

            active = SiteSettings.objects.filter(pk=1).first()
            self.zotero_library = active.library_scope if active else ""
        if self.merged_into_id and not self.is_deleted:
            raise ValidationError(
                "Merged sources cannot be restored as independent records."
            )
        # Safety fallback for programmatic use that skips clean()
        if not self.citation_key:
            self.citation_key = self._generate_citation_key()

        if kwargs.get("update_fields") is not None:
            fields = set(kwargs["update_fields"])
            if "url" in fields:
                fields.update(
                    {
                        "url_archive",
                        "url_status",
                        "archive_consent",
                        "url_last_checked",
                        "url_check_count",
                    }
                )
            kwargs["update_fields"] = fields | {"csl_json"}
        self._check_key()
        # Auto-rebuild CSL-JSON from structured fields
        self.csl_json = self._build_csl_json()

        super().save(*args, **kwargs)

    def _build_csl_json(self) -> dict:
        """Build a CSL-JSON dict from structured fields."""
        csl = {
            "id": self.citation_key,
            "type": self.source_type,
            "title": self.title,
        }

        if self.authors:
            csl["author"] = self.authors
        if self.editors:
            csl["editor"] = self.editors
        if self.translators:
            csl["translator"] = self.translators

        if self.container_title:
            csl["container-title"] = self.container_title
        if self.publisher:
            csl["publisher"] = self.publisher
        if self.publisher_place:
            csl["publisher-place"] = self.publisher_place
        if self.volume:
            csl["volume"] = self.volume
        if self.issue:
            csl["issue"] = self.issue
        if self.page:
            csl["page"] = self.page
        if self.edition:
            csl["edition"] = self.edition

        if self.issued_date:
            csl["issued"] = self.issued_date
        if self.accessed_date:
            csl["accessed"] = self.accessed_date

        if self.doi:
            csl["DOI"] = self.doi
        if self.isbn:
            csl["ISBN"] = self.isbn
        if self.issn:
            csl["ISSN"] = self.issn
        if self.pmid:
            csl["PMID"] = self.pmid
        if self.url:
            csl["URL"] = self.url

        if self.abstract:
            csl["abstract"] = self.abstract
        if self.language:
            csl["language"] = self.language

        return csl

    @property
    def year(self) -> str | None:
        """Extract the year from issued_date for display."""
        if self.issued_date:
            date_parts = self.issued_date.get("date-parts", [[]])
            if date_parts and date_parts[0]:
                return str(date_parts[0][0])
        return None

    @property
    def first_author(self) -> str:
        """Extract the first author's name for display."""
        if not self.authors:
            return ""
        first = self.authors[0]
        if "family" in first:
            given = first.get("given", "")
            if given:
                return f"{first['family']}, {given[0]}."
            return first["family"]
        return first.get("literal", "")


# ---------------------------------------------------------------------------
# Source file archive
# ---------------------------------------------------------------------------

# Accepted formats cover the overwhelming majority of research and primary
# literature. Candidates for future support: epub, txt, md, rtf, xml/nxml
# (JATS), tex, odt, djvu, ps, mhtml — see BIBLIOGRAPHY.md.
ARCHIVE_ALLOWED_EXTENSIONS = ["pdf", "doc", "docx", "html", "htm"]


class SourceFileKind(models.TextChoices):
    """File format category, auto-detected from the extension."""

    PDF = "pdf", "PDF"
    DOC = "doc", "Word document"
    HTML = "html", "HTML snapshot"
    OTHER = "other", "Other"


class SourceFileProvenance(models.TextChoices):
    """How the file entered the archive."""

    MANUAL = "manual", "Manual upload"
    ZOTERO = "zotero", "Zotero attachment"


_EXTENSION_KINDS = {
    "pdf": SourceFileKind.PDF,
    "doc": SourceFileKind.DOC,
    "docx": SourceFileKind.DOC,
    "html": SourceFileKind.HTML,
    "htm": SourceFileKind.HTML,
}

# Leading bytes expected per extension (magic-byte sniff; html is checked
# leniently as "text starting with <" since snapshots vary).
_MAGIC_SIGNATURES = {
    "pdf": (b"%PDF",),
    "docx": (b"PK\x03\x04",),
    "doc": (b"\xd0\xcf\x11\xe0",),
}


class SourceFile(TimeStampedModel):
    """
    An archived file attached to a Source.

    A source may hold several files — the published PDF, an author-manuscript
    DOCX, an HTML snapshot, supplements. Files are hashed for deduplication
    (identical bytes are stored once), text-extracted asynchronously for
    search, and rendered as type-labeled links in bibliographies when public.
    """

    source = models.ForeignKey(
        Source,
        on_delete=models.CASCADE,
        related_name="files",
    )
    file = models.FileField(
        storage=ArchiveStorage(),
        upload_to="research/%Y/%m/",
        validators=[
            FileExtensionValidator(allowed_extensions=ARCHIVE_ALLOWED_EXTENSIONS)
        ],
        help_text="Archived copy of the source (PDF, DOC/DOCX, or HTML).",
    )
    kind = models.CharField(
        max_length=10,
        choices=SourceFileKind.choices,
        blank=True,
        db_index=True,
        help_text="Auto-detected from the file extension.",
    )
    label = models.CharField(
        max_length=100,
        blank=True,
        help_text='Optional role label, e.g. "Preprint", "Supplement".',
    )
    is_public = models.BooleanField(
        default=False,
        help_text="I have permission to share this file with readers of published articles.",
    )
    provenance = models.CharField(
        max_length=10,
        choices=SourceFileProvenance.choices,
        default=SourceFileProvenance.MANUAL,
    )
    sha256 = models.CharField(
        max_length=64,
        blank=True,
        db_index=True,
        help_text="SHA-256 hash for deduplication.",
    )
    original_filename = models.CharField(max_length=255, blank=True)
    size = models.PositiveBigIntegerField(default=0)
    rights_checked_at = models.DateTimeField(null=True, editable=False)
    rights_checked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        editable=False,
        related_name="+",
        on_delete=models.SET_NULL,
    )
    rights_note = models.CharField(
        blank=True, editable=False, max_length=500, db_default="", default=""
    )
    extracted_text = models.TextField(
        blank=True,
        help_text="Full text extracted for search indexing (async).",
    )

    class Meta:
        ordering = ["created_at"]
        indexes = [
            models.Index(fields=["source", "is_public"]),
        ]

    def __str__(self):
        filename = (self.original_filename or self.file.name or "").rsplit("/", 1)[-1]
        return f"{self.source.citation_key}: {filename}"

    def get_absolute_url(self):
        from django.urls import reverse

        return reverse("source-download", args=[self.pk, self.extension])

    @property
    def extension(self) -> str:
        name = self.original_filename or self.file.name or ""
        return name.rsplit(".", 1)[-1].lower() if "." in name else ""

    def clean(self):
        """Magic-byte sniff: reject files whose content contradicts their extension."""
        super().clean()
        if not self.file:
            return

        if not self.file._committed:
            if not settings.TESTING and (
                not settings.PRIVATE_ARCHIVE_BUCKET
                or settings.PRIVATE_ARCHIVE_BUCKET == settings.AWS_STORAGE_BUCKET_NAME
            ):
                raise ValidationError(
                    {
                        "file": "Configure a separate PRIVATE_ARCHIVE_BUCKET before uploading."
                    }
                )
            if self.file.size > settings.ASSET_MAX_SIZES["document"]:
                raise ValidationError(
                    {"file": "Archive file exceeds the document limit."}
                )
        ext = (self.file.name or "").rsplit(".", 1)[-1].lower()
        try:
            self.file.seek(0)
            head = self.file.read(8)
            self.file.seek(0)
        except Exception:
            return  # Stored file not readable here; extension validator already ran
        if ext in _MAGIC_SIGNATURES:
            if not any(head.startswith(sig) for sig in _MAGIC_SIGNATURES[ext]):
                raise ValidationError(
                    {"file": f"File content does not look like a .{ext} file."}
                )
        elif ext in ("html", "htm"):
            if not head.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"<"):
                raise ValidationError(
                    {"file": "File content does not look like an HTML document."}
                )

    @transaction.atomic
    def save(self, *args, **kwargs):
        previous = None
        if self.pk:
            previous = type(self).objects.select_for_update().filter(pk=self.pk).first()
            if (
                previous
                and self.file._committed
                and (
                    self.file.name != previous.file.name
                    or self.sha256 != previous.sha256
                )
            ):
                raise ValidationError(
                    "The archive file changed. Reload it before saving."
                )
        if self.file and not self.file._committed:
            self.clean()
        file_changed = self._sync_file_metadata()
        # Signal hook: enqueue text extraction for new/replaced files
        if file_changed and previous:
            if self.sha256 != previous.sha256:
                self.is_public = False
            self.extracted_text = ""
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = set(kwargs["update_fields"]) | {
                    "file",
                    "sha256",
                    "size",
                    "kind",
                    "original_filename",
                    "extracted_text",
                    "is_public",
                }
        if previous and (
            previous.is_public != self.is_public
            or previous.source_id != self.source_id
            or previous.sha256 != self.sha256
            or previous.file.name != self.file.name
        ):
            self.rights_checked_at = self.rights_checked_by = None
            self.rights_note = ""
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = set(kwargs["update_fields"]) | {
                    "rights_checked_at",
                    "rights_checked_by",
                    "rights_note",
                }
        self._needs_extraction = file_changed and not self.extracted_text
        if file_changed:
            self._dedupe_against_existing()
        super().save(*args, **kwargs)

    def _sync_file_metadata(self) -> bool:
        """Fill original_filename/size/kind/sha256; return True if file is new/changed."""
        if not self.file:
            return False

        old_name = ""
        if self.pk:
            old_name = (
                SourceFile.objects.filter(pk=self.pk)
                .values_list("file", flat=True)
                .first()
                or ""
            )
        if self.file._committed and self.file.name == old_name and self.sha256:
            return False  # Unchanged file, metadata already recorded

        import os

        if not self.original_filename or self.pk:
            self.original_filename = os.path.basename(self.file.name)
        self.kind = _EXTENSION_KINDS.get(self.extension, SourceFileKind.OTHER)

        import hashlib

        try:
            digest = hashlib.sha256()
            self.file.seek(0)
            size = 0
            for chunk in self.file.chunks():
                digest.update(chunk)
                size += len(chunk)
            self.file.seek(0)
            self.sha256 = digest.hexdigest()
            self.size = size
        except Exception:
            logger.warning(
                "Could not hash archive file for source %s",
                self.source_id,
                exc_info=True,
            )
            raise ValidationError("Cannot verify the archive file. Please retry.")
        return True

    def _dedupe_against_existing(self):
        """Reuse an already-stored object when identical bytes exist."""
        if not self.sha256:
            return
        duplicate = (
            SourceFile.objects.filter(sha256=self.sha256, file__startswith="research/")
            .exclude(pk=self.pk)
            .exclude(file="")
            .first()
        )
        if duplicate:
            self.file = duplicate.file.name
            logger.info(
                "Reusing stored file %s for source %s (hash %s)",
                duplicate.file.name,
                self.source_id,
                self.sha256[:12],
            )

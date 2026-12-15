"""
Asset management models.

Includes Asset (with queryset/manager), AssetMetadata, AssetRendition, and content-asset models
for managing media assets across the site.
"""

import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models
from django.db.models import Q
from django.template.defaultfilters import slugify

from .base import (
    SoftDeleteManager,
    SoftDeleteModel,
    SoftDeleteQuerySet,
    TimeStampedModel,
)


class AssetQuerySet(SoftDeleteQuerySet):
    """Custom queryset with optimizations and filters."""

    def with_asset_tags(self):
        """Prefetch asset tags to avoid N+1 queries."""
        return self.prefetch_related("asset_tags")

    def with_usage(self):
        """Prefetch post and page usages."""
        return self.prefetch_related(
            "post_usages", "post_usages__post", "page_usages", "page_usages__page"
        )

    def by_type(self, asset_type):
        """Filter by asset type."""
        return self.filter(asset_type=asset_type)

    def images(self):
        """Get only images."""
        return self.filter(asset_type="image")

    def videos(self):
        """Get only videos."""
        return self.filter(asset_type="video")

    def ready(self):
        """Get only ready assets."""
        return self.filter(status="ready")

    def search(self, query):
        """Full-text search across relevant fields."""
        return self.filter(
            Q(key__icontains=query)
            | Q(title__icontains=query)
            | Q(description__icontains=query)
            | Q(alt_text__icontains=query)
            | Q(caption__icontains=query)
            | Q(credit__icontains=query)
        )


class AssetManager(SoftDeleteManager):
    """Custom manager for Asset model."""

    def get_queryset(self):
        return AssetQuerySet(self.model, using=self._db).alive()


class Asset(TimeStampedModel, SoftDeleteModel):
    """
    Global asset library for all media types.

    Assets are reusable across posts and have global keys for markdown reference.
    """

    ASSET_TYPES = [
        ("image", "Image"),
        ("video", "Video"),
        ("audio", "Audio"),
        ("document", "Document"),
        ("archive", "Archive"),
        ("other", "Other"),
    ]

    # Short prefix per asset type, used when auto-generating ``key``. The admin
    # key-preview reads this too, so the preview can never drift from what
    # ``_generate_unique_key`` actually produces.
    TYPE_PREFIXES = {
        "image": "img",
        "video": "vid",
        "audio": "aud",
        "document": "doc",
        "archive": "arc",
        "other": "asset",
    }

    class Status(models.TextChoices):
        UPLOADING = "uploading", "Uploading"
        PROCESSING = "processing", "Processing"
        READY = "ready", "Ready for Use"
        FAILED = "failed", "Failed"
        ARCHIVED = "archived", "Archived"

    # Core Fields
    key = models.SlugField(
        max_length=200,
        unique=True,
        blank=True,
        help_text="Global unique key for markdown reference. Leave blank for auto-generation with smart prefixes. "
        "Use in markdown as @asset:key",
    )

    title = models.CharField(max_length=255, help_text="Human-readable title")

    asset_type = models.CharField(
        max_length=20,
        choices=ASSET_TYPES,
        help_text="Type of asset (auto-detected from file extension)",
    )

    file = models.FileField(
        upload_to="assets/%Y/%m/",
        validators=[
            FileExtensionValidator(
                allowed_extensions=[
                    "jpg",
                    "jpeg",
                    "png",
                    "gif",
                    "webp",
                    "avif",
                    "svg",
                    "bmp",
                    "ico",
                    "heic",
                    "heif",  # images
                    "mp4",
                    "webm",
                    "mov",
                    "avi",
                    "mkv",
                    "m4v",  # video
                    "mp3",
                    "wav",
                    "ogg",
                    "m4a",
                    "flac",
                    "aac",  # audio
                    "pdf",
                    "epub",
                    "doc",
                    "docx",
                    "txt",
                    "md",  # documents
                    "csv",
                    "json",
                    "xml",
                    "jsonl",
                    "tsv",
                    "yaml",
                    "yml",  # data
                ]
            )
        ],
        help_text="The asset file (max: 100MB for images, 500MB for videos)",
    )

    original_filename = models.CharField(
        max_length=255, blank=True, help_text="Original filename when uploaded"
    )

    file_extension = models.CharField(
        max_length=20,
        blank=True,
        db_index=True,
        help_text="File extension (e.g., 'jpg', 'mp4')",
    )

    # Metadata
    alt_text = models.CharField(
        max_length=255,
        blank=True,
        help_text="Alternative text for accessibility (required for images)",
    )

    caption = models.TextField(blank=True, help_text="Caption to display with asset")

    description = models.TextField(
        blank=True, help_text="Detailed description for admin/search"
    )

    credit = models.CharField(
        max_length=255,
        blank=True,
        help_text="Credit/attribution (e.g., 'Photo by John Doe')",
    )

    license = models.CharField(
        max_length=100, blank=True, help_text="License information (e.g., 'CC BY 4.0')"
    )

    # File metadata (auto-populated)
    file_size = models.PositiveIntegerField(
        null=True, blank=True, help_text="File size in bytes"
    )

    mime_type = models.CharField(
        max_length=100, blank=True, help_text="MIME type (e.g., 'image/jpeg')"
    )

    width = models.PositiveIntegerField(
        null=True, blank=True, help_text="Width in pixels (for images/videos)"
    )

    height = models.PositiveIntegerField(
        null=True, blank=True, help_text="Height in pixels (for images/videos)"
    )

    duration = models.DurationField(
        null=True, blank=True, help_text="Duration (for audio/video)"
    )

    bitrate = models.PositiveIntegerField(
        null=True, blank=True, help_text="Bitrate in kbps (for audio/video)"
    )

    frame_rate = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Frame rate in fps (for video)",
    )

    # File hash for deduplication
    file_hash = models.CharField(
        max_length=64,
        blank=True,
        db_index=True,
        help_text="SHA256 hash for deduplication",
    )

    # Organization and workflow
    is_public = models.BooleanField(
        default=True,
        db_index=True,
        help_text="Whether this asset is publicly accessible",
    )

    permissions = models.JSONField(
        default=dict,
        blank=True,
        help_text="Custom permissions for this asset (e.g., user/group access)",
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.READY,
        db_index=True,
        help_text="Asset status workflow",
    )

    source_url = models.URLField(
        blank=True, help_text="Original source URL if asset was imported"
    )

    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="uploaded_assets",
        help_text="User who uploaded this asset",
    )

    # Focal point for smart cropping (0.0 to 1.0)
    focal_point_x = models.FloatField(
        null=True, blank=True, help_text="X coordinate (0.0-1.0) for image focal point"
    )

    focal_point_y = models.FloatField(
        null=True, blank=True, help_text="Y coordinate (0.0-1.0) for image focal point"
    )

    # Organization fields
    asset_folder = models.ForeignKey(
        "AssetFolder",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="folder_assets",
        help_text="Folder this asset belongs to",
    )

    asset_tags = models.ManyToManyField(
        "AssetTag",
        blank=True,
        related_name="tagged_assets",
        help_text="Asset-specific tags (separate from post tags)",
    )

    # Usage and analytics tracking
    usage_count = models.PositiveIntegerField(
        default=0, help_text="Number of posts using this asset"
    )

    view_count = models.PositiveIntegerField(
        default=0, help_text="Number of times this asset has been viewed"
    )

    download_count = models.PositiveIntegerField(
        default=0, help_text="Number of times this asset has been downloaded"
    )

    last_accessed = models.DateTimeField(
        null=True, blank=True, help_text="Last time this asset was accessed/viewed"
    )

    # Presigned upload fields
    upload_token = models.CharField(
        max_length=64,
        blank=True,
        null=True,
        unique=True,
        db_index=True,
        help_text="Single-use token for presigned upload verification",
    )

    upload_expires_at = models.DateTimeField(
        blank=True,
        null=True,
        help_text="Expiry time for presigned upload URL",
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["key"]),
            models.Index(fields=["asset_type", "-created_at"]),
            models.Index(fields=["is_deleted", "asset_type"]),
            models.Index(fields=["file_hash"]),
            models.Index(fields=["status", "-created_at"]),
            models.Index(fields=["uploaded_by", "-created_at"]),
            models.Index(fields=["file_extension", "asset_type"]),
            models.Index(fields=["is_public", "status"]),
            models.Index(fields=["-last_accessed"]),
            models.Index(fields=["-view_count"]),
            models.Index(fields=["-download_count"]),
            # GinIndex(fields=["search_vector"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(file_size__gte=0) | models.Q(file_size__isnull=True),
                name="asset_file_size_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(width__gte=0) | models.Q(width__isnull=True),
                name="asset_width_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(height__gte=0) | models.Q(height__isnull=True),
                name="asset_height_positive",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(focal_point_x__gte=0.0, focal_point_x__lte=1.0)
                    | models.Q(focal_point_x__isnull=True)
                ),
                name="asset_focal_point_x_range",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(focal_point_y__gte=0.0, focal_point_y__lte=1.0)
                    | models.Q(focal_point_y__isnull=True)
                ),
                name="asset_focal_point_y_range",
            ),
        ]

    # Managers
    objects = AssetManager()
    all_objects = models.Manager()

    def __str__(self):
        return f"{self.title} - {self.get_asset_type_display()} ({self.key})"

    @classmethod
    def available(cls):
        """Eligible for embedding. Public storage itself has no access control."""
        return cls.objects.filter(
            status=cls.Status.READY, is_deleted=False, is_public=True, permissions={}
        )

    @property
    def is_available(self):
        return (
            self.status == self.Status.READY
            and not self.is_deleted
            and self.is_public
            and self.permissions == {}
        )

    def get_asset_type_display(self) -> str:
        """Return the human readable label for the asset_type choice."""
        field = self._meta.get_field("asset_type")
        return self._get_FIELD_display(field)

    def clean(self):
        """Validate asset fields."""
        super().clean()

        # Validate file size based on type
        if self.file and hasattr(self.file, "size"):
            max_sizes = {
                "image": 100 * 1024 * 1024,  # 100MB
                "video": 500 * 1024 * 1024,  # 500MB
                "audio": 50 * 1024 * 1024,  # 50MB
                "document": 50 * 1024 * 1024,
                "archive": 10 * 1024 * 1024,
                "other": 100 * 1024 * 1024,
            }
            max_size = max_sizes.get(self.asset_type, 100 * 1024 * 1024)
            if self.file.size > max_size:
                raise ValidationError(
                    {
                        "file": f"File size ({self.human_file_size}) exceeds maximum for {self.get_asset_type_display()}"
                    }
                )

        # Require alt_text for images (accessibility)
        if (
            self.asset_type == "image"
            and not self.alt_text
            and self.status == self.Status.READY
        ):
            raise ValidationError(
                {"alt_text": "Alternative text is required for images (accessibility)"}
            )

        # Validate focal point ranges
        if self.focal_point_x is not None and not (0.0 <= self.focal_point_x <= 1.0):
            raise ValidationError(
                {"focal_point_x": "Focal point X must be between 0.0 and 1.0"}
            )

        if self.focal_point_y is not None and not (0.0 <= self.focal_point_y <= 1.0):
            raise ValidationError(
                {"focal_point_y": "Focal point Y must be between 0.0 and 1.0"}
            )

    def preview_key(self):
        """Base key that auto-generation would produce from the current title
        and type (without the uniqueness suffix). Used by the admin preview so
        it stays in sync with ``_generate_unique_key``."""
        from django.template.defaultfilters import slugify

        prefix = self.TYPE_PREFIXES.get(self.asset_type, "asset")
        return f"{prefix}-{slugify(self.title) or 'asset'}"

    def thumbnail_url(self, prefer_width=400):
        """Return a small image-rendition URL for admin previews.

        Picks the smallest completed rendition at least ``prefer_width`` wide
        (or the largest available if none reach it), so admin list pages don't
        download full-size originals. Falls back to the original file. Iterates
        the ``renditions`` relation in Python, so prefetch it on changelists.
        Returns ``""`` for a fileless asset.
        """
        if self.asset_type == "image" and self.pk:
            candidates = [
                r
                for r in self.renditions.all()
                if r.status == "completed" and r.width and r.file
            ]
            if candidates:
                at_or_above = [r for r in candidates if r.width >= prefer_width]
                chosen = (
                    min(at_or_above, key=lambda r: r.width)
                    if at_or_above
                    else max(candidates, key=lambda r: r.width)
                )
                return chosen.url
        return self.file.url if self.file else ""

    def _generate_unique_key(self, base_slug):
        """
        Generate a unique key with intelligent organization.

        Format: [collection/][type-]base[-suffix]
        Examples:
            - blog-2024/img-sunset-beach
            - diagrams/img-revenue-chart-a7f8
            - video-tutorial-intro
        """
        import secrets

        parts = []

        # Add type prefix for better organization
        type_prefix = self.TYPE_PREFIXES.get(self.asset_type, "asset")

        # Construct base key
        if parts:
            # collection/type-slug format
            base_key = f"{'/'.join(parts)}/{type_prefix}-{base_slug}"
        else:
            # type-slug format
            base_key = f"{type_prefix}-{base_slug}"

        # Uniqueness must be checked against ``all_objects``: ``key`` is unique
        # at the database level across every row, including soft-deleted ones,
        # so checking only the alive-only default manager would hand back a key
        # already held by a soft-deleted asset and raise IntegrityError on save.
        existing = Asset.all_objects

        # Check if base key is unique
        if not existing.filter(key=base_key).exclude(pk=self.pk).exists():
            return base_key

        # If not unique, add short hash suffix
        # Try without collection first (for backwards compatibility)
        simple_key = f"{type_prefix}-{base_slug}"
        if (
            not parts
            and not existing.filter(key=simple_key).exclude(pk=self.pk).exists()
        ):
            return simple_key

        # Add 4-character random suffix for uniqueness
        for _ in range(10):  # Try up to 10 times
            suffix = secrets.token_hex(2)  # 4 characters
            unique_key = f"{base_key}-{suffix}"
            if not existing.filter(key=unique_key).exclude(pk=self.pk).exists():
                return unique_key

        # Fallback: use timestamp-based suffix
        from datetime import datetime

        timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
        return f"{base_key}-{timestamp}"

    def save(self, *args, **kwargs):
        fields = kwargs.get("update_fields")
        if self.pk and (fields is None or {"file", "key"}.intersection(fields)):
            original = (
                type(self).all_objects.filter(pk=self.pk).values("file", "key").first()
            )
            if original and (
                original["key"] != self.key
                or (
                    original["file"]
                    and (not self.file._committed or original["file"] != self.file.name)
                )
            ):
                raise ValidationError(
                    "A saved media key and original are fixed. Upload a new version and update its references."
                )
        # Skip file operations for presigned uploads (file doesn't exist yet)
        is_presigned_upload = self.status == "uploading" and self.upload_token

        # Store original filename if not already set
        if self.file and not self.original_filename:
            import os

            self.original_filename = os.path.basename(self.file.name)

        # Store file extension
        if self.file and not self.file_extension:
            import os

            ext = os.path.splitext(self.file.name)[1].lower()
            self.file_extension = ext.lstrip(".")  # Remove leading dot

        # Auto-detect asset type from file extension first (needed for key generation)
        if self.file and not self.asset_type:
            self.asset_type = self.detect_asset_type()

        # Auto-generate organized key from title if not provided
        if not self.key and self.title:
            base_slug = slugify(self.title) or "asset"
            self.key = self._generate_unique_key(base_slug)

        # Skip file reading operations for presigned uploads
        if not is_presigned_upload and (
            self._state.adding or (fields and "file" in fields)
        ):
            # Calculate file hash for deduplication
            if self.file and not self.file_hash:
                import hashlib

                try:
                    self.file.seek(0)
                    file_hash = hashlib.sha256(self.file.read()).hexdigest()
                    self.file_hash = file_hash
                    self.file.seek(0)
                except Exception:
                    pass  # Skip if file can't be read

            # Auto-populate file metadata
            if self.file:
                self.populate_file_metadata()

        super().save(*args, **kwargs)

    def detect_asset_type(self):
        """Detect asset type from file extension."""
        import os

        ext = os.path.splitext(self.file.name)[1].lower()

        image_exts = [
            ".jpg",
            ".jpeg",
            ".png",
            ".gif",
            ".webp",
            ".avif",
            ".svg",
            ".bmp",
            ".ico",
            ".heic",
            ".heif",
        ]
        video_exts = [".mp4", ".webm", ".mov", ".avi", ".mkv", ".m4v"]
        audio_exts = [".mp3", ".wav", ".ogg", ".m4a", ".flac", ".aac"]
        document_exts = [".pdf", ".epub", ".doc", ".docx", ".txt", ".md"]
        archive_exts = [".zip", ".tar", ".gz", ".bz2", ".7z", ".rar"]

        if ext in image_exts:
            return "image"
        elif ext in video_exts:
            return "video"
        elif ext in audio_exts:
            return "audio"
        elif ext in document_exts:
            return "document"
        elif ext in archive_exts:
            return "archive"

        return "other"  # Default

    def populate_file_metadata(self):
        """Populate file size and MIME type."""
        if self.file:
            self.file_size = self.file.size

            # Detect MIME type
            import mimetypes

            mime_type, _ = mimetypes.guess_type(self.file.name)
            if mime_type:
                self.mime_type = mime_type

            # Populate dimensions for images
            if self.asset_type == "image":
                try:
                    from PIL import Image

                    self.file.open("rb")
                    try:
                        self.file.seek(0)
                    except Exception:
                        pass
                    with Image.open(getattr(self.file, "file", self.file)) as img:
                        self.width, self.height = img.size
                    try:
                        self.file.seek(0)
                    except Exception:
                        pass
                except Exception:
                    pass

    @property
    def url(self):
        """Get URL for asset (file.url for now, can be extended for CDN)."""
        if self.file:
            return self.file.url
        return ""

    @property
    def markdown_reference(self):
        """Get markdown reference string."""
        return f"@asset:{self.key}"

    @property
    def human_file_size(self):
        """Get human-readable file size."""
        if not self.file_size:
            return "Unknown"

        size = float(self.file_size)
        for unit in ["B", "KB", "MB", "GB"]:
            if size < 1024.0:
                return f"{size:.1f} {unit}"
            size /= 1024.0
        return f"{size:.1f} TB"


class AssetMetadata(TimeStampedModel):
    """
    Extended metadata for assets including EXIF, color, and media-specific information.
    """

    asset = models.OneToOneField(
        Asset,
        on_delete=models.CASCADE,
        related_name="metadata",
        primary_key=True,
        help_text="Asset this metadata belongs to",
    )

    # EXIF and technical metadata
    exif_data = models.JSONField(
        blank=True, null=True, help_text="Raw EXIF data from image"
    )

    # Camera metadata (images)
    camera_make = models.CharField(
        max_length=100,
        blank=True,
        help_text="Camera manufacturer (e.g., 'Canon', 'Nikon')",
    )

    camera_model = models.CharField(
        max_length=100, blank=True, help_text="Camera model (e.g., 'EOS 5D Mark IV')"
    )

    lens = models.CharField(
        max_length=100,
        blank=True,
        help_text="Lens used (e.g., 'EF 24-70mm f/2.8L II USM')",
    )

    focal_length = models.FloatField(
        null=True, blank=True, help_text="Focal length in mm"
    )

    aperture = models.FloatField(
        null=True, blank=True, help_text="Aperture f-stop (e.g., 2.8, 5.6)"
    )

    shutter_speed = models.CharField(
        max_length=50, blank=True, help_text="Shutter speed (e.g., '1/500', '2s')"
    )

    iso = models.IntegerField(null=True, blank=True, help_text="ISO sensitivity")

    captured_at = models.DateTimeField(
        null=True, blank=True, help_text="Date and time the photo/video was captured"
    )

    # Location metadata (GPS)
    latitude = models.FloatField(null=True, blank=True, help_text="GPS latitude")

    longitude = models.FloatField(null=True, blank=True, help_text="GPS longitude")

    location_name = models.CharField(
        max_length=255, blank=True, help_text="Human-readable location name"
    )

    # Audio metadata
    artist = models.CharField(
        max_length=255, blank=True, help_text="Artist/performer name (audio)"
    )

    album = models.CharField(max_length=255, blank=True, help_text="Album name (audio)")

    genre = models.CharField(max_length=100, blank=True, help_text="Genre (audio)")

    year = models.IntegerField(
        null=True, blank=True, help_text="Year of creation/publication"
    )

    track_number = models.IntegerField(
        null=True, blank=True, help_text="Track number in album (audio)"
    )

    # Document metadata
    author = models.CharField(
        max_length=255, blank=True, help_text="Author/creator name (documents)"
    )

    subject = models.CharField(
        max_length=255, blank=True, help_text="Subject/topic (documents)"
    )

    keywords = models.TextField(
        blank=True, help_text="Keywords/tags from document metadata"
    )

    page_count = models.IntegerField(
        null=True, blank=True, help_text="Number of pages (documents)"
    )

    # Color information (images)
    dominant_colors = models.JSONField(
        blank=True,
        null=True,
        help_text="Dominant colors in the image (array of hex codes)",
    )

    color_palette = models.JSONField(
        blank=True, null=True, help_text="Color palette extracted from image"
    )

    average_color = models.CharField(
        max_length=7,
        blank=True,
        help_text="Average color as hex code (e.g., '#FF5733')",
    )

    lqip_data_url = models.TextField(
        blank=True,
        help_text=(
            "Low-quality image placeholder as an inline data URL. Rendered as "
            "a CSS background while the full image streams in so the reader "
            "sees the image's shape (not just a flat color)."
        ),
    )

    color_space = models.CharField(
        max_length=50,
        blank=True,
        help_text="Color space (e.g., 'sRGB', 'Adobe RGB', 'ProPhoto RGB')",
    )

    color_profile = models.CharField(
        max_length=100, blank=True, help_text="ICC color profile name"
    )

    # Image quality metadata
    dpi = models.IntegerField(
        null=True, blank=True, help_text="Dots per inch (DPI) for images"
    )

    has_alpha = models.BooleanField(
        default=False, help_text="Whether image has alpha channel (transparency)"
    )

    # Extensibility
    custom_fields = models.JSONField(
        blank=True,
        null=True,
        default=dict,
        help_text="Additional custom metadata fields",
    )

    class Meta:
        verbose_name = "Asset Metadata"
        verbose_name_plural = "Asset Metadata"
        indexes = [
            models.Index(fields=["camera_make", "camera_model"]),
            models.Index(fields=["captured_at"]),
            models.Index(fields=["artist", "album"]),
            models.Index(fields=["author"]),
            models.Index(fields=["year"]),
        ]

    def __str__(self):
        return f"Metadata for {self.asset.key}"

    @property
    def has_gps(self):
        """Check if GPS coordinates are available."""
        return self.latitude is not None and self.longitude is not None

    @property
    def has_camera_info(self):
        """Check if camera metadata is available."""
        return bool(self.camera_make or self.camera_model)

    @property
    def has_audio_info(self):
        """Check if audio metadata is available."""
        return bool(self.artist or self.album)


class AssetRendition(TimeStampedModel):
    """
    Auto-generated renditions of assets (primarily for responsive images).
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
        help_text="Unique identifier for this rendition",
    )

    asset = models.ForeignKey(
        Asset, on_delete=models.CASCADE, related_name="renditions"
    )

    # Rendition specifications
    width = models.PositiveIntegerField(help_text="Width of this rendition")

    height = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Height of this rendition (may be auto-calculated)",
    )

    format = models.CharField(
        max_length=10, default="auto", help_text="Image format (jpeg, webp, auto)"
    )

    # Quality presets
    class Quality(models.TextChoices):
        LOW = "low", "Low (60%)"
        MEDIUM = "medium", "Medium (75%)"
        HIGH = "high", "High (85%)"
        MAX = "max", "Maximum (95%)"

    quality = models.CharField(
        max_length=10,
        choices=Quality.choices,
        default=Quality.HIGH,
        help_text="Compression quality",
    )

    # Preset names for easy reference (also known as size/rendition size)
    preset = models.CharField(
        max_length=50,
        blank=True,
        help_text="Preset/size name (e.g., 'thumbnail', 'hero', 'card', 'small', 'medium', 'large')",
    )

    file = models.FileField(
        upload_to="assets/renditions/%Y/%m/",
        help_text="Rendition file (image, video, or poster frame)",
    )

    file_size = models.PositiveIntegerField(help_text="File size in bytes")

    # Media-specific metadata
    bitrate = models.PositiveIntegerField(
        null=True, blank=True, help_text="Bitrate in kbps (for video/audio renditions)"
    )

    codec = models.CharField(
        max_length=50,
        blank=True,
        help_text="Codec used for encoding (e.g., 'h264', 'vp9', 'aac')",
    )

    # CDN delivery
    cdn_url = models.URLField(
        blank=True,
        max_length=500,
        help_text="CDN URL for this rendition (if using external CDN)",
    )

    # Track generation status
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PROCESSING = "processing", "Processing"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
        help_text="Generation status",
    )

    error_message = models.TextField(
        blank=True, help_text="Error message if generation failed"
    )

    # WebP flag
    is_webp = models.BooleanField(default=False, help_text="Is this a WebP rendition")

    class Meta:
        ordering = ["width"]
        indexes = [
            models.Index(fields=["asset", "width", "format"]),
            models.Index(fields=["status"]),
            models.Index(fields=["preset", "asset"]),
            models.Index(fields=["codec", "format"]),
        ]
        constraints = [
            # ``preset`` is part of the key because the same (width, format)
            # can exist multiple times — a plain 1200w srcset rendition AND a
            # 1200x630 "social-wide" crop AND a 1200x1200 "social-square"
            # crop, for example. Without preset in the constraint the second
            # insert would collide with the first.
            models.UniqueConstraint(
                fields=["asset", "width", "format", "quality", "preset"],
                name="unique_asset_rendition",
            ),
        ]

    def __str__(self):
        preset_info = f" [{self.preset}]" if self.preset else ""
        return f"{self.asset.key} - {self.width}w ({self.format}){preset_info}"

    @property
    def url(self):
        """Get URL for this rendition (CDN URL if available, otherwise file URL)."""
        if self.cdn_url:
            return self.cdn_url
        if self.file:
            return self.file.url
        return ""

    @property
    def human_file_size(self):
        """Get human-readable file size."""
        if not self.file_size:
            return "Unknown"

        size = float(self.file_size)
        for unit in ["B", "KB", "MB", "GB"]:
            if size < 1024.0:
                return f"{size:.1f} {unit}"
            size /= 1024.0
        return f"{size:.1f} TB"


class PostAsset(TimeStampedModel):
    """
    Association between posts and assets with optional per-post aliases.
    """

    post = models.ForeignKey(
        "engine.Post", on_delete=models.CASCADE, related_name="post_assets"
    )

    asset = models.ForeignKey(
        Asset, on_delete=models.CASCADE, related_name="post_usages"
    )

    alias = models.SlugField(
        max_length=100,
        blank=True,
        help_text="Optional short alias for this post (e.g., 'diagram1' → 'diagram-2024-revenue'). "
        "Use in markdown as @alias",
    )

    # Ordering for display
    order = models.PositiveIntegerField(default=0, help_text="Display order in admin")

    # Override metadata per post (optional)
    custom_caption = models.TextField(
        blank=True, help_text="Override default caption for this post"
    )

    custom_alt_text = models.CharField(
        max_length=255, blank=True, help_text="Override default alt text for this post"
    )

    figure_credit = models.CharField(max_length=300, blank=True)
    source_locator = models.CharField(
        max_length=400,
        blank=True,
        help_text="Public source title, edition and exact page, table or archive record.",
    )
    reuse_terms = models.CharField(max_length=300, blank=True)
    long_description = models.TextField(blank=True)
    invert_in_dark = models.BooleanField(
        default=False, help_text="Opt in only for monochrome illustrations."
    )
    comparison = models.JSONField(
        blank=True,
        null=True,
        help_text='Optional chart and data table, for example {"unit":"Parcels","rows":[["1900",120,"Ledger A, p. 3"],["1910",127,"Ledger B, p. 4"]]}',
    )

    def clean(self):
        from .figures import validate_comparison

        super().clean()
        validate_comparison(self.comparison)

    class Meta:
        ordering = ["order", "created_at"]
        indexes = [
            models.Index(fields=["post", "order"]),
            models.Index(fields=["post", "asset"]),
        ]
        constraints = [
            # Only enforce unique alias when it's not blank
            models.UniqueConstraint(
                fields=["post", "alias"],
                condition=~models.Q(alias=""),
                name="unique_post_alias_when_not_blank",
            ),
        ]

    def __str__(self):
        alias_str = f" (alias: @{self.alias})" if self.alias else ""
        return f"{self.post.title} → {self.asset.key}{alias_str}"

    @property
    def markdown_reference(self):
        """Get markdown reference string (prefers alias if available)."""
        if self.alias:
            return f"@{self.alias}"
        return f"@asset:{self.asset.key}"

    def get_caption(self):
        """Get caption (custom or default)."""
        return self.custom_caption or self.asset.caption

    def get_alt_text(self):
        """Get alt text (custom or default)."""
        return self.custom_alt_text or self.asset.alt_text


class PageAsset(TimeStampedModel):
    """Association between pages and assets with optional page-local aliases."""

    page = models.ForeignKey(
        "engine.Page", on_delete=models.CASCADE, related_name="page_assets"
    )
    asset = models.ForeignKey(
        Asset, on_delete=models.CASCADE, related_name="page_usages"
    )
    alias = models.SlugField(
        max_length=100,
        blank=True,
        help_text="Optional short alias for this page. Use in markdown as @alias",
    )
    order = models.PositiveIntegerField(default=0, help_text="Display order in admin")
    custom_caption = models.TextField(
        blank=True, help_text="Override default caption for this page"
    )
    custom_alt_text = models.CharField(
        max_length=255, blank=True, help_text="Override default alt text for this page"
    )

    class Meta:
        ordering = ["order", "created_at"]
        indexes = [
            models.Index(fields=["page", "order"], name="pageasset_page_order_idx"),
            models.Index(fields=["page", "asset"], name="pageasset_page_asset_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["page", "alias"],
                condition=~models.Q(alias=""),
                name="unique_page_alias_when_not_blank",
            ),
        ]

    def __str__(self):
        alias_str = f" (alias: @{self.alias})" if self.alias else ""
        return f"{self.page} → {self.asset.key}{alias_str}"

    @property
    def markdown_reference(self):
        """Get markdown reference string (prefers alias if available)."""
        if self.alias:
            return f"@{self.alias}"
        return f"@asset:{self.asset.key}"

    def get_caption(self):
        """Get caption (custom or default)."""
        return self.custom_caption or self.asset.caption

    def get_alt_text(self):
        """Get alt text (custom or default)."""
        return self.custom_alt_text or self.asset.alt_text

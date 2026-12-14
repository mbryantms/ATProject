"""
Page model for static/editable content pages.

Used for pages like the homepage intro that need editable content
stored in the database. Can also store configuration like featured tags.
"""

from functools import cached_property

from django.conf import settings
from django.db import models

from engine.markdown import dropcaps
from engine.markdown.extensions.toc_extractor import (
    extract_toc_from_html,
    normalize_toc_structure,
)
from engine.markdown.renderer import render_markdown

from .base import TimeStampedModel


class Page(TimeStampedModel):
    """
    A page model for storing editable content and page-specific configuration.

    Content is written in Markdown and rendered to HTML on save.
    Can also store related tags for featured sections (e.g., homepage).
    """

    slug = models.SlugField(
        max_length=100,
        unique=True,
        help_text="URL-friendly identifier for this page (e.g., 'home-intro')",
    )
    title = models.CharField(
        max_length=200,
        blank=True,
        help_text="Optional title for the page",
    )
    content = models.TextField(
        blank=True,
        help_text="Markdown content for this page",
    )
    content_html = models.TextField(
        blank=True,
        editable=False,
        help_text="Rendered HTML (auto-generated from content)",
    )
    table_of_contents = models.JSONField(
        default=list,
        blank=True,
        editable=False,
        help_text="Heading structure extracted from rendered content.",
    )
    show_toc = models.BooleanField(
        default=False,
        verbose_name="Show Table of Contents",
        help_text="Display a generated table of contents above the page body.",
    )
    first_line_caps = models.BooleanField(
        default=False,
        verbose_name="Intro Paragraph Small Caps",
        help_text="Style the first line of the opening paragraph with small caps.",
    )
    dropcap_style = models.CharField(
        max_length=40,
        blank=True,
        default=dropcaps.INHERIT,
        choices=dropcaps.document_dropcap_choices,
        verbose_name="Dropcap",
        help_text=(
            "Dropcap style for the opening paragraph. Inherits the site default "
            "unless set; choose None to switch it off for this page."
        ),
    )

    @property
    def effective_dropcap_style(self) -> str:
        """Style key for the opening paragraph after applying the site
        default, or ``""`` when no dropcap should show."""
        from .settings import SiteSettings

        return dropcaps.resolve_style(
            self.dropcap_style, SiteSettings.load().default_dropcap_style
        )

    is_active = models.BooleanField(
        default=True,
        help_text="Whether this page content is active",
    )
    featured_tags = models.ManyToManyField(
        "Tag",
        through="PageFeaturedTag",
        blank=True,
        help_text="Tags to feature on this page (with custom titles and ordering)",
    )
    featured_categories = models.ManyToManyField(
        "Category",
        through="PageFeaturedCategory",
        blank=True,
        help_text="Categories to feature on this page (with custom titles and ordering)",
    )

    class Meta:
        ordering = ["slug"]
        verbose_name = "Page"
        verbose_name_plural = "Pages"

    def __str__(self):
        return self.title or self.slug

    def save(self, *args, **kwargs):
        if self.content:
            context = {
                "content_object": self,
                "first_line_caps": self.first_line_caps,
            }
            self.content_html = render_markdown(self.content, context=context)
            self.table_of_contents = extract_toc_from_html(self.content_html)
        else:
            self.content_html = ""
            self.table_of_contents = []
        self.__dict__.pop("toc_tree", None)
        update_fields = kwargs.get("update_fields")
        if update_fields is not None:
            kwargs["update_fields"] = set(update_fields) | {
                "content_html",
                "table_of_contents",
            }
        super().save(*args, **kwargs)

    @cached_property
    def toc_tree(self):
        """Normalized hierarchical TOC derived from the rendered content."""
        return normalize_toc_structure(self.table_of_contents or [])

    @classmethod
    def get_content(cls, slug, default=""):
        """
        Get the rendered HTML content for a page by slug.

        Returns the default if the page doesn't exist or is inactive.
        """
        try:
            page = cls.objects.get(slug=slug, is_active=True)
            return page.content_html
        except cls.DoesNotExist:
            return default

    def get_featured_tags_config(self):
        """
        Get featured tags configuration for this page.

        Returns a list of dicts with 'tag' and 'display_title' keys,
        ordered by the configured order.
        """
        return [
            {
                "tag": pft.tag,
                "display_title": pft.display_title or pft.tag.name,
            }
            for pft in self.pagefeaturedtag_set.select_related("tag").order_by("order")
        ]

    def get_featured_categories_config(self):
        """
        Get featured categories configuration for this page.

        Returns a list of dicts with 'category' and 'display_title' keys,
        ordered by the configured order.
        """
        return [
            {
                "category": pfc.category,
                "display_title": pfc.display_title or pfc.category.name,
            }
            for pfc in self.pagefeaturedcategory_set.select_related(
                "category"
            ).order_by("order")
        ]


class PageWorkingCopy(models.Model):
    """Unpublished form state for an active page, including its inline rows."""

    page = models.OneToOneField(
        Page, primary_key=True, on_delete=models.CASCADE, related_name="working_copy"
    )
    editor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True
    )
    updated_at = models.DateTimeField(auto_now=True)
    base = models.CharField(max_length=128)
    fields = models.JSONField(default=dict)


class PageFeaturedTag(models.Model):
    """
    Through model for Page featured tags with ordering and custom display titles.
    """

    page = models.ForeignKey(Page, on_delete=models.CASCADE)
    tag = models.ForeignKey("Tag", on_delete=models.CASCADE)
    display_title = models.CharField(
        max_length=100,
        blank=True,
        help_text="Custom title for this section (defaults to tag name)",
    )
    order = models.PositiveIntegerField(
        default=0,
        help_text="Display order (lower numbers appear first)",
    )

    class Meta:
        ordering = ["order"]
        constraints = [
            models.UniqueConstraint(
                fields=["page", "tag"],
                name="unique_page_featured_tag",
            ),
        ]
        verbose_name = "Featured Tag"
        verbose_name_plural = "Featured Tags"

    def __str__(self):
        return f"{self.page.slug}: {self.tag.name}"


class PageFeaturedCategory(models.Model):
    """
    Through model for Page featured categories with ordering and custom display titles.
    """

    page = models.ForeignKey(Page, on_delete=models.CASCADE)
    category = models.ForeignKey("Category", on_delete=models.CASCADE)
    display_title = models.CharField(
        max_length=100,
        blank=True,
        help_text="Custom title for this section (defaults to category name)",
    )
    order = models.PositiveIntegerField(
        default=0,
        help_text="Display order (lower numbers appear first)",
    )

    class Meta:
        ordering = ["order"]
        constraints = [
            models.UniqueConstraint(
                fields=["page", "category"],
                name="unique_page_featured_category",
            ),
        ]
        verbose_name = "Featured Category"
        verbose_name_plural = "Featured Categories"

    def __str__(self):
        return f"{self.page.slug}: {self.category.name}"

"""
Models for the engine app.

This package contains all model definitions organized by domain:
- base: Base models and mixins (TimeStampedModel, SoftDeleteModel)
- taxonomy: Content taxonomy (Tag, TagAlias, Category, Series)
- post: Post content models (Post, InternalLink)
- asset: Asset management (Asset, AssetMetadata, AssetRendition, PostAsset)
- organization: Asset organization (AssetFolder, AssetTag, AssetCollection)
"""

# Base models and mixins
# Asset models
from .asset import (
    Asset,
    AssetManager,
    AssetMetadata,
    AssetQuerySet,
    AssetRendition,
    PageAsset,
    PostAsset,
)
from .base import (
    SoftDeleteManager,
    SoftDeleteModel,
    SoftDeleteQuerySet,
    TimeStampedModel,
)

# Citation (bibliography)
from .citation import PageFurtherReading, PostCitation, PostFurtherReading
from .desk import (
    CitationAlias,
    RenderFailure,
    SavedQueue,
    SyncRun,
    TopicRedirect,
    ZoteroProposal,
)

# Organization models
from .organization import (
    AssetCollection,
    AssetFolder,
    AssetTag,
)

# Page model
from .page import Page, PageFeaturedCategory, PageFeaturedTag, PageWorkingCopy

# Post models
from .post import (
    ArticleSearchDocument,
    InternalLink,
    Post,
    PostManager,
    PostQuerySet,
    PostRevision,
    PostSimilarity,
    PostSlugHistory,
    PostWorkingCopy,
    PublishedEdition,
)
from .recovery import EditorRecovery

# Settings
from .settings import SiteSettings

# Source (bibliography)
from .source import (
    Source,
    SourceFile,
    SourceFileKind,
    SourceFileProvenance,
    SourceManager,
    SourceQuerySet,
    SourceType,
    UrlStatus,
)

# Taxonomy models
from .taxonomy import (
    Category,
    Series,
    Tag,
    TagAlias,
    TagManager,
    TagQuerySet,
)

__all__ = [
    # Base
    "TimeStampedModel",
    "SoftDeleteModel",
    "SoftDeleteQuerySet",
    "SoftDeleteManager",
    # Taxonomy
    "Tag",
    "TagAlias",
    "TagQuerySet",
    "TagManager",
    "Category",
    "Series",
    # Post
    "ArticleSearchDocument",
    "Post",
    "PostQuerySet",
    "PostManager",
    "InternalLink",
    "PostRevision",
    "PostWorkingCopy",
    "PublishedEdition",
    "PostSimilarity",
    "PostSlugHistory",
    # Page
    "Page",
    "PageWorkingCopy",
    "EditorRecovery",
    "CitationAlias",
    "TopicRedirect",
    "SavedQueue",
    "SyncRun",
    "ZoteroProposal",
    "RenderFailure",
    "PageFeaturedTag",
    "PageFeaturedCategory",
    "PageFurtherReading",
    # Asset
    "Asset",
    "AssetQuerySet",
    "AssetManager",
    "AssetMetadata",
    "AssetRendition",
    "PostAsset",
    "PageAsset",
    # Organization
    "AssetFolder",
    "AssetTag",
    "AssetCollection",
    # Settings
    "SiteSettings",
    # Citation (bibliography)
    "PostCitation",
    "PostFurtherReading",
    # Source (bibliography)
    "Source",
    "SourceFile",
    "SourceFileKind",
    "SourceFileProvenance",
    "SourceQuerySet",
    "SourceManager",
    "SourceType",
    "UrlStatus",
]

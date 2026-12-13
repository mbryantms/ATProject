from django.urls import path

from .search.views import SearchPageView
from .views import (
    CategoryArchiveView,
    CategoryListView,
    FeedIndexView,
    IndexView,
    LibraryView,
    PageView,
    PostArchiveView,
    PostDetailView,
    SeriesDetailView,
    SeriesListView,
    TagArchiveView,
    TagListView,
    article_history,
    library_export,
    post_bibliography_export,
    source_detail,
    source_download,
)

urlpatterns = [
    path("search/", SearchPageView.as_view(), name="search"),
    path("", IndexView.as_view(), name="index"),
    path("posts/", PostArchiveView.as_view(), name="post-archive"),
    path(
        "posts/<slug:slug>/bibliography.<str:fmt>",
        post_bibliography_export,
        name="post-bibliography-export",
    ),
    path("posts/<slug:slug>/history/", article_history, name="article-history"),
    path("posts/<slug:slug>/", PostDetailView.as_view(), name="post-detail"),
    path(
        "library/files/<int:pk>.<str:extension>",
        source_download,
        name="source-download",
    ),
    path("library/source/<slug:key>/", source_detail, name="source-detail"),
    path("library/", LibraryView.as_view(), name="library"),
    path("library/export.<str:fmt>", library_export, name="library-export"),
    path("series/", SeriesListView.as_view(), name="series-list"),
    path("series/<slug:slug>/", SeriesDetailView.as_view(), name="series-detail"),
    path("tags/", TagListView.as_view(), name="tag-list"),
    path("tags/<slug:slug>/", TagArchiveView.as_view(), name="tag-archive"),
    path("categories/", CategoryListView.as_view(), name="category-list"),
    path(
        "categories/<slug:slug>/",
        CategoryArchiveView.as_view(),
        name="category-archive",
    ),
    path("about/", PageView.as_view(page_slug="about"), name="about"),
    path("feeds/", FeedIndexView.as_view(), name="feed-index"),
]

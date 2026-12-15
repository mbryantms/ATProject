"""One conservative trash policy for admin, scheduled jobs and the CLI."""

import hashlib
import logging
import re
from datetime import timedelta

from celery import shared_task
from django.core import signing
from django.db import transaction
from django.db.models import Sum
from django.template.defaultfilters import filesizeformat
from django.utils import timezone

from engine.models import (
    Asset,
    AssetCollection,
    AssetRendition,
    EditorRecovery,
    Page,
    PageWorkingCopy,
    Post,
    PostRevision,
    PostWorkingCopy,
    PublishedEdition,
    SourceFile,
)
from engine.models.post import DiscardedCopy

logger = logging.getLogger(__name__)
# Retain even examples and historic aliases. False positives are preferable to
# losing an original needed by an edition or a recoverable form.
KEY = re.compile(r"@(?:asset:)?([\w/-]+)")
PATH = re.compile(r"""assets/[^?#\s"'<>)}\]]+""")


def reference_ids(value):
    keys, paths, ids = set(), set(), set()

    def scan(value):
        if isinstance(value, str):
            keys.update(KEY.findall(value))
            paths.update(PATH.findall(value))
        elif isinstance(value, dict):
            for name, item in value.items():
                if name in {"asset", "asset__id"} or name.endswith("-asset"):
                    ids.update(
                        str(i) for i in (item if isinstance(item, list) else [item])
                    )
                scan(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                scan(item)

    scan(value)
    return keys, paths, ids


def protected_references():
    keys, paths, ids = set(), set(), set()
    for model, fields in (
        (Post, ("content_markdown", "abstract")),
        (Page, ("content",)),
        (PostRevision, ("content_markdown",)),
        (PublishedEdition, ("snapshot",)),
        (PostWorkingCopy, ("fields",)),
        (PageWorkingCopy, ("fields",)),
        (EditorRecovery, ("fields",)),
        (DiscardedCopy, ("fields",)),
    ):
        for values in model._base_manager.values_list(*fields).order_by().iterator():
            found_keys, found_paths, found_ids = reference_ids(values)
            keys.update(found_keys)
            paths.update(found_paths)
            ids.update(found_ids)
    return keys, paths, ids


def candidates(days=None, *, lock=False):
    assets = Asset.all_objects.filter(is_deleted=True, deleted_at__isnull=False)
    if days is not None:
        if type(days) is not int or days < 1:
            raise ValueError("Choose at least one day of retention.")
        assets = assets.filter(deleted_at__lt=timezone.now() - timedelta(days=days))
    assets = (
        assets.exclude(post_usages__isnull=False)
        .exclude(page_usages__isnull=False)
        .exclude(collections__isnull=False)
        .exclude(
            pk__in=AssetCollection.objects.filter(cover_asset__isnull=False).values(
                "cover_asset"
            )
        )
    )
    if lock:
        assets = assets.select_for_update()
    rows = list(assets.order_by("pk").values_list("pk", "key", "file"))
    if rows:
        keys, paths, ids = protected_references()
        kept = set(
            AssetRendition.objects.filter(file__in=paths).values_list(
                "asset_id", flat=True
            )
        )
        eligible = [
            pk
            for pk, key, path in rows
            if pk not in kept
            and key not in keys
            and path not in paths
            and str(pk) not in ids
        ]
        assets = assets.filter(pk__in=eligible)
    else:
        assets = assets.none()
    renditions = AssetRendition.objects.filter(asset_id__in=assets.values("pk"))
    if lock:
        renditions = renditions.select_for_update()
    return assets, renditions


def size_of(rows):
    return rows.aggregate(size=Sum("file_size", default=0))["size"]


def fingerprint(assets, renditions, options):
    digest = hashlib.sha256(repr(sorted(options.items())).encode())
    for qs in (assets, renditions):
        for row in qs.order_by("pk").values_list("pk", "updated_at", "file").iterator():
            digest.update(repr(row).encode())
    return digest.hexdigest()


def cleanup(
    *,
    days_old,
    cleanup_unused,
    cleanup_renditions,
    delete_files,
    review=None,
    dry_run=False,
):
    result = {
        "success": True,
        "orphaned_renditions": {"found": 0, "deleted": 0, "files_deleted": 0},
        "unused_assets": {"found": 0, "deleted": 0, "files_deleted": 0},
        "total_size_freed": 0,
        "errors": [],
    }

    def remove_files(files):
        for path, (storage, section, size) in files.items():
            try:
                if (
                    Asset.all_objects.filter(file=path).exists()
                    or AssetRendition.objects.filter(file=path).exists()
                    or SourceFile.objects.filter(file=path).exists()
                ):
                    continue
                storage.delete(path)
                result[section]["files_deleted"] += 1
                result["total_size_freed"] += size or 0
            except Exception:
                result["success"] = False
                result["errors"].append(
                    "A storage deletion failed. Check the worker log."
                )
                logger.exception("Storage cleanup failed for %s", path)

    with transaction.atomic():
        assets, renditions = candidates(days_old, lock=not dry_run)
        if review is not None:
            options = dict(
                days_old=days_old,
                cleanup_unused=cleanup_unused,
                cleanup_renditions=cleanup_renditions,
                delete_files=delete_files,
            )
            expected = signing.loads(review, salt="asset-cleanup", max_age=1800)
            if expected != fingerprint(assets, renditions, options):
                raise signing.BadSignature("The cleanup selection has changed.")
        files = {}
        for qs, section, enabled in (
            (renditions, "orphaned_renditions", cleanup_renditions or cleanup_unused),
            (assets, "unused_assets", cleanup_unused),
        ):
            if not enabled:
                continue
            count = qs.count()
            result[section]["found"] = count
            if dry_run:
                continue
            if delete_files:
                for item in qs.only("file", "file_size").iterator():
                    if item.file:
                        files[item.file.name] = (
                            item.file.storage,
                            section,
                            item.file_size,
                        )
            # Django's total also includes cascaded metadata. Count only the target.
            _, details = qs.delete()
            result[section]["deleted"] = details.get(qs.model._meta.label, 0)
        if files:
            transaction.on_commit(lambda: remove_files(files))
    result["total_size_freed_human"] = filesizeformat(result["total_size_freed"])
    return result


@shared_task
def run_admin_cleanup(*, review, **options):
    return cleanup(review=review, **options)

"""Keep new source archives isolated and retain read access to legacy files."""

from functools import cached_property

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.files.storage import Storage, default_storage
from django.utils.deconstruct import deconstructible


@deconstructible
class ArchiveStorage(Storage):
    @cached_property
    def private(self):
        if settings.TESTING:
            return default_storage
        bucket = settings.PRIVATE_ARCHIVE_BUCKET
        if not bucket or bucket == settings.AWS_STORAGE_BUCKET_NAME:
            raise ImproperlyConfigured(
                "Set PRIVATE_ARCHIVE_BUCKET to a separate private bucket before uploading research files."
            )
        from storages.backends.s3 import S3Storage

        return S3Storage(
            bucket_name=bucket,
            custom_domain=None,
            querystring_auth=True,
            querystring_expire=90,
            file_overwrite=False,
            object_parameters={
                "CacheControl": "private, no-store",
                "ContentDisposition": "attachment",
            },
        )

    def backend(self, name):
        return self.private if name.startswith("research/") else default_storage

    def exists(self, name):
        return self.backend(name).exists(name)

    def _open(self, name, mode="rb"):
        return self.backend(name).open(name, mode)

    def _save(self, name, content):
        if not name.startswith("research/"):
            raise ValueError("New archive objects require the research prefix")
        return self.private.save(name, content)

    def size(self, name):
        return self.backend(name).size(name)

    def url(self, name):
        return self.backend(name).url(name)

"""Inventory or copy legacy source files. Never delete legacy objects."""

import hashlib
from pathlib import PurePosixPath
from uuid import uuid4

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from engine.models import SourceFile


class Command(BaseCommand):
    help = "Inventory legacy files. --apply copies, verifies and switches database pointers."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--id", type=int)

    def handle(self, *args, **options):
        files = (
            SourceFile.objects.exclude(file__startswith="research/")
            .exclude(file="")
            .order_by("pk")
        )
        if options.get("id") is not None:
            files = files.filter(pk=options["id"])
        for item in files.iterator():
            self.stdout.write(
                f"File {item.pk} · {item.size} bytes · public={item.is_public} · checksum recorded={bool(item.sha256)}"
            )
            if not options["apply"]:
                continue
            old = item.file.name
            storage = item.file.storage
            target = f"research/import/{uuid4().hex}{PurePosixPath(old).suffix}"
            # Migration 0042 imported some originals without a digest or size.
            # Measure the original independently of the destination, and never
            # replace a recorded checksum with an unexpected one.
            with item.file.open("rb") as source:
                hasher = hashlib.sha256()
                size = 0
                for chunk in source.chunks():
                    hasher.update(chunk)
                    size += len(chunk)
                digest = hasher.hexdigest()
                if (
                    not size
                    or (item.size and item.size != size)
                    or (item.sha256 and item.sha256 != digest)
                ):
                    raise CommandError(
                        f"Missing or changed original for {item.pk}. No copy made."
                    )
                source.seek(0)
                name = storage.save(target, source)
            with storage.open(name, "rb") as copy:
                if hashlib.file_digest(copy, "sha256").hexdigest() != digest:
                    raise CommandError(
                        f"Digest mismatch for {item.pk}. Original retained."
                    )
            if not SourceFile.objects.filter(
                pk=item.pk,
                file=old,
                sha256=item.sha256,
                size=item.size,
                updated_at=item.updated_at,
            ).update(
                file=name,
                sha256=digest,
                size=size,
                rights_checked_at=None,
                rights_checked_by=None,
                rights_note="",
                updated_at=timezone.now(),
            ):
                raise CommandError(
                    f"File {item.pk} changed during copy. Inspect the unreferenced copy."
                )
            self.stdout.write(f"Verified {item.pk}. Legacy object retained.")

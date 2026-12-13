"""Inventory or copy legacy source files. Never delete legacy objects."""

import hashlib
from pathlib import PurePosixPath
from uuid import uuid4

from django.core.management.base import BaseCommand, CommandError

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
                f"File {item.pk} · {item.size} bytes · public={item.is_public}"
            )
            if not options["apply"]:
                continue
            old = item.file.name
            storage = item.file.storage
            if not item.sha256:
                raise CommandError(f"File {item.pk} has no recorded digest")
            target = f"research/import/{uuid4().hex}{PurePosixPath(old).suffix}"
            with item.file.open("rb") as source:
                name = storage.save(target, source)
            with storage.open(name, "rb") as copy:
                if hashlib.file_digest(copy, "sha256").hexdigest() != item.sha256:
                    raise CommandError(
                        f"Digest mismatch for {item.pk}. Original retained."
                    )
            if not SourceFile.objects.filter(
                pk=item.pk, file=old, sha256=item.sha256
            ).update(file=name):
                raise CommandError(
                    f"File {item.pk} changed during copy. Inspect the unreferenced copy."
                )
            self.stdout.write(f"Verified {item.pk}. Legacy object retained.")

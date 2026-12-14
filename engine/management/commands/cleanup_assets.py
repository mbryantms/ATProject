"""
Management command to clean up orphaned renditions and unused assets.
"""

from django.core.management.base import BaseCommand, CommandError

from engine.admin.media_cleanup import cleanup


class Command(BaseCommand):
    help = "Clean up orphaned renditions and optionally unused assets"

    def add_arguments(self, parser):
        parser.add_argument(
            "--orphaned-renditions",
            action="store_true",
            help="Delete renditions whose parent assets no longer exist or are deleted",
        )
        parser.add_argument(
            "--unused-assets",
            action="store_true",
            help="Remove unreferenced assets from trash",
        )
        parser.add_argument(
            "--soft-deleted",
            action="store_true",
            help="Retained for compatibility. Only trash is eligible.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Show what would be deleted without actually deleting",
        )
        parser.add_argument(
            "--days",
            type=int,
            help="Minimum days in trash (default 30)",
        )
        parser.add_argument(
            "--delete-files",
            action="store_true",
            help="Also delete files from R2 storage (prevents orphaned files)",
        )

    def handle(self, *args, **options):
        if not (options["orphaned_renditions"] or options["unused_assets"]):
            raise CommandError("Choose --unused-assets or --orphaned-renditions.")
        days = options["days"] if options["days"] is not None else 30
        if days < 1:
            raise CommandError("Choose at least one day in trash.")
        result = cleanup(
            days_old=days,
            cleanup_unused=options["unused_assets"],
            cleanup_renditions=options["orphaned_renditions"],
            delete_files=options["delete_files"],
            dry_run=options["dry_run"],
        )
        self.stdout.write("Preview" if options["dry_run"] else "Cleanup complete")
        for section in ("unused_assets", "orphaned_renditions"):
            row = result[section]
            self.stdout.write(
                f"{section} · {row['found']} eligible, {row['deleted']} removed, {row['files_deleted']} files removed"
            )
        if not result["success"]:
            raise CommandError(" ".join(result["errors"]))

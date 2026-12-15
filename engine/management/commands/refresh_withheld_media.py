"""One-time refresh for content cached before media eligibility was enforced."""

from django.core.management.base import BaseCommand

from engine.media_refresh import refresh_assets
from engine.models import Asset


class Command(BaseCommand):
    help = "Count ineligible assets, or refresh their referring posts and pages with --apply."

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Invalidate cached embeds and enqueue post renders",
        )

    def handle(self, *args, **options):
        blocked = Asset.all_objects.exclude(pk__in=Asset.available().values("pk"))
        count = blocked.count()
        if not options["apply"]:
            self.stdout.write(
                f"Dry run. Found {count} ineligible assets. No content changed."
            )
            return
        remaining = blocked
        processed = 0
        while ids := list(remaining.order_by("pk").values_list("pk", flat=True)[:100]):
            refresh_assets(ids)
            remaining = blocked.filter(pk__gt=ids[-1])
            processed += len(ids)
        self.stdout.write(
            f"Checked references for {processed} ineligible assets. Monitor pending post renders in Studio."
        )

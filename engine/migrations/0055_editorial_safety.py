from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("engine", "0054_editorial_operations"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.AddField(
            model_name="post",
            name="scheduled_by",
            field=models.ForeignKey(
                settings.AUTH_USER_MODEL,
                null=True,
                editable=False,
                on_delete=models.SET_NULL,
                related_name="+",
            ),
        ),
        migrations.AddField(
            model_name="post",
            name="schedule_problem",
            field=models.CharField(
                max_length=500, editable=False, blank=True, default=""
            ),
        ),
        migrations.AddField(
            model_name="post",
            name="schedule_attempt",
            field=models.DateTimeField(null=True, editable=False),
        ),
        migrations.AddField(
            model_name="post",
            name="automatic_publication",
            field=models.DateTimeField(null=True, editable=False),
        ),
        migrations.CreateModel(
            name="DiscardedCopy",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "post",
                    models.OneToOneField(
                        "engine.post",
                        null=True,
                        on_delete=models.CASCADE,
                        related_name="+",
                    ),
                ),
                (
                    "page",
                    models.OneToOneField(
                        "engine.page",
                        null=True,
                        on_delete=models.CASCADE,
                        related_name="+",
                    ),
                ),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("fields", models.JSONField(default=dict)),
                ("base", models.CharField(max_length=128)),
            ],
        ),
    ]

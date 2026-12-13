"""Remove private data from existing derived values without calling workers."""

from django.db import migrations, models


def refresh(apps, schema_editor):
    Source = apps.get_model("engine", "Source")
    Post = apps.get_model("engine", "Post")
    SourceFile = apps.get_model("engine", "SourceFile")
    db = schema_editor.connection.alias
    from django.contrib.postgres.search import SearchVector
    from django.db.models import OuterRef, StringAgg, Subquery, Value
    from django.db.models.functions import Cast, Coalesce, Left

    file_text = Left(
        Coalesce(
            Subquery(
                SourceFile.objects.filter(source=OuterRef("pk"), is_public=True)
                .exclude(extracted_text="")
                .values("source")
                .annotate(
                    txt=StringAgg(Left("extracted_text", 150_000), delimiter=Value(" "))
                )
                .values("txt")[:1]
            ),
            Value(""),
        ),
        300_000,
    )

    vector = (
        SearchVector("title", weight="A", config="english")
        + SearchVector("citation_key", weight="A", config="english")
        + SearchVector("container_title", weight="B", config="english")
        + SearchVector(
            Cast("authors", models.TextField()), weight="B", config="english"
        )
        + SearchVector("abstract", weight="C", config="english")
        + SearchVector(file_text, weight="D", config="english")
    )
    Source.objects.using(db).update(search_vector=vector)
    # The author retains the original note in Source.note.
    Source.objects.using(db).filter(csl_json__has_key="note").update(
        csl_json=models.ExpressionWrapper(
            models.F("csl_json") - models.Value("note"), output_field=models.JSONField()
        )
    )
    posts = Post.objects.using(db)
    posts.filter(content_html_cached__contains="reference-file-link").update(
        content_html_cached=""
    )
    posts.filter(is_deleted=False).update(
        render_pending=True, render_generation=models.F("render_generation") + 1
    )


class Migration(migrations.Migration):
    dependencies = [("engine", "0048_figures_and_counts")]
    operations = [migrations.RunPython(refresh, migrations.RunPython.noop)]

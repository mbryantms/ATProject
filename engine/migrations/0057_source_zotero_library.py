from django.db import migrations, models


def scope_known_items(apps, schema_editor):
    db = schema_editor.connection.alias
    row = (
        apps.get_model("engine", "SiteSettings").objects.using(db).filter(pk=1).first()
    )
    if not row or not row.zotero_library_id:
        return
    scope = f"{row.zotero_library_type or 'user'}:{row.zotero_library_id}"
    apps.get_model("engine", "Source")._base_manager.using(db).exclude(
        zotero_key=""
    ).update(zotero_library=scope)


class Migration(migrations.Migration):
    dependencies = [("engine", "0056_source_zotero_pdf_issue")]
    operations = [
        migrations.AddField(
            model_name="source",
            name="zotero_library",
            field=models.CharField(
                blank=True, db_index=True, default="", editable=False, max_length=64
            ),
        ),
        migrations.RunPython(scope_known_items, migrations.RunPython.noop),
    ]

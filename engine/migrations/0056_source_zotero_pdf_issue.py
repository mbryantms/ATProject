from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("engine", "0055_editorial_safety")]
    operations = [
        migrations.AddField(
            model_name="source",
            name="zotero_pdf_issue",
            field=models.CharField(
                blank=True,
                default="",
                editable=False,
                max_length=12,
                choices=[
                    ("lookup", "PDF lookup failed"),
                    ("transfer", "PDF download failed"),
                ],
            ),
        )
    ]

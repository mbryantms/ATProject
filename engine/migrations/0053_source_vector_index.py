from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations


class Migration(migrations.Migration):
    atomic = False
    dependencies = [("engine", "0052_editorial_recovery")]
    operations = [
        AddIndexConcurrently(
            model_name="source",
            index=GinIndex(fields=["search_vector"], name="source_vector_gin"),
        ),
    ]

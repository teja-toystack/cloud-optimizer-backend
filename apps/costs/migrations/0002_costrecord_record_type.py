from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("costs", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="costrecord",
            name="record_type",
            field=models.CharField(default="Usage", max_length=40),
        ),
        migrations.AlterUniqueTogether(
            name="costrecord",
            unique_together={("account", "date", "service", "region", "resource_id", "record_type")},
        ),
        migrations.AddIndex(
            model_name="costrecord",
            index=models.Index(fields=["account", "record_type"], name="costs_record_type_idx"),
        ),
    ]

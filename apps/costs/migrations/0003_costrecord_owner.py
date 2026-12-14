from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("costs", "0002_costrecord_record_type"),
    ]

    operations = [
        migrations.AddField(
            model_name="costrecord",
            name="owner",
            field=models.CharField(blank=True, max_length=120),
        ),
        migrations.AddIndex(
            model_name="costrecord",
            index=models.Index(fields=["account", "owner"], name="costs_costr_account_owner_idx"),
        ),
    ]

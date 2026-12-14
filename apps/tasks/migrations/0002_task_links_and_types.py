from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("tasks", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="task",
            name="pipeline_url",
            field=models.URLField(blank=True, max_length=500),
        ),
        migrations.AddField(
            model_name="task",
            name="pr_url",
            field=models.URLField(blank=True, max_length=500),
        ),
        migrations.AddField(
            model_name="task",
            name="runbook_url",
            field=models.URLField(blank=True, max_length=500),
        ),
        migrations.AlterField(
            model_name="task",
            name="type",
            field=models.CharField(
                choices=[
                    ("deployment", "Deployment"),
                    ("incident", "Incident"),
                    ("change_request", "Change Request"),
                    ("infra_provisioning", "Infra Provisioning"),
                    ("pipeline_fix", "Pipeline Fix"),
                    ("access_request", "Access Request"),
                    ("monitoring", "Monitoring/Alert"),
                    ("cost_optimization", "Cost Optimization"),
                    ("security_patch", "Security Patch"),
                    ("automation", "Automation"),
                    ("documentation", "Documentation"),
                    ("toil", "Toil"),
                    ("request", "Request"),
                    ("on_call", "On-call"),
                    ("other", "Other"),
                ],
                default="other",
                max_length=30,
            ),
        ),
    ]

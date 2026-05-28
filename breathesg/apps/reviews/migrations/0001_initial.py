import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("ingestion", "0001_initial"),
        ("tenants", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="ReviewIssue",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("issue_type", models.CharField(choices=[("missing_field", "Missing Field"), ("suspicious_value", "Suspicious Value"), ("statistical_outlier", "Statistical Outlier"), ("malformed_date", "Malformed Date"), ("duplicate_row", "Duplicate Row"), ("normalization_failure", "Normalization Failure")], max_length=30)),
                ("severity", models.CharField(choices=[("warning", "Warning"), ("error", "Error")], max_length=10)),
                ("field_name", models.CharField(blank=True, max_length=100, null=True)),
                ("raw_value", models.TextField(blank=True, null=True)),
                ("description", models.TextField()),
                ("status", models.CharField(choices=[("open", "Open"), ("resolved", "Resolved")], default="open", max_length=20)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("normalized_record", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="issues", to="ingestion.normalizedrecord")),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="review_issues", to="tenants.tenant")),
            ],
            options={"db_table": "review_issue", "ordering": ["-created_at"]},
        ),
        migrations.CreateModel(
            name="Approval",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("analyst", models.CharField(max_length=255)),
                ("decision", models.CharField(choices=[("approved", "Approved"), ("rejected", "Rejected")], max_length=20)),
                ("reason", models.TextField(blank=True, null=True)),
                ("notes", models.TextField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("normalized_record", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="approvals", to="ingestion.normalizedrecord")),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="approvals", to="tenants.tenant")),
            ],
            options={"db_table": "approval", "ordering": ["-created_at"]},
        ),
    ]

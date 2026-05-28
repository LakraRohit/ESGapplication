import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("tenants", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="Upload",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("source_type", models.CharField(choices=[("sap", "SAP Fuel"), ("utility", "Utility Electricity"), ("travel", "Corporate Travel")], max_length=20)),
                ("filename", models.CharField(max_length=500)),
                ("status", models.CharField(choices=[("pending", "Pending"), ("processing", "Processing"), ("completed", "Completed"), ("failed", "Failed")], default="pending", max_length=20)),
                ("uploader", models.CharField(max_length=255)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("row_count", models.PositiveIntegerField(blank=True, null=True)),
                ("normalized_count", models.PositiveIntegerField(blank=True, null=True)),
                ("issue_count", models.PositiveIntegerField(blank=True, null=True)),
                ("error_message", models.TextField(blank=True, null=True)),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="uploads", to="tenants.tenant")),
            ],
            options={"db_table": "upload", "ordering": ["-created_at"]},
        ),
        migrations.CreateModel(
            name="RawRecord",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("row_index", models.PositiveIntegerField()),
                ("raw_data", models.JSONField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("upload", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="raw_records", to="ingestion.upload")),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="raw_records", to="tenants.tenant")),
            ],
            options={"db_table": "raw_record", "ordering": ["upload", "row_index"]},
        ),
        migrations.AlterUniqueTogether(
            name="rawrecord",
            unique_together={("upload", "row_index")},
        ),
        migrations.CreateModel(
            name="NormalizedRecord",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("source_type", models.CharField(choices=[("sap", "SAP Fuel"), ("utility", "Utility Electricity"), ("travel", "Corporate Travel")], max_length=20)),
                ("normalization_status", models.CharField(choices=[("clean", "Clean"), ("normalized_with_warnings", "Normalized with Warnings"), ("failed", "Failed")], max_length=30)),
                ("approval_status", models.CharField(choices=[("pending", "Pending"), ("approved", "Approved"), ("rejected", "Rejected"), ("locked", "Locked")], default="pending", max_length=20)),
                ("date", models.DateField(blank=True, null=True)),
                ("quantity", models.DecimalField(blank=True, decimal_places=6, max_digits=18, null=True)),
                ("quantity_unit", models.CharField(blank=True, max_length=50, null=True)),
                ("original_quantity", models.DecimalField(blank=True, decimal_places=6, max_digits=18, null=True)),
                ("original_unit", models.CharField(blank=True, max_length=50, null=True)),
                ("co2e_kg", models.DecimalField(blank=True, decimal_places=6, max_digits=18, null=True)),
                ("site_location", models.CharField(blank=True, max_length=500, null=True)),
                ("extra_fields", models.JSONField(default=dict)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("raw_record", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="normalized_records", to="ingestion.rawrecord")),
                ("upload", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="normalized_records", to="ingestion.upload")),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="normalized_records", to="tenants.tenant")),
            ],
            options={"db_table": "normalized_record", "ordering": ["-created_at"]},
        ),
    ]

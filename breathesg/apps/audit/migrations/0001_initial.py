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
            name="AuditLog",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("actor", models.CharField(max_length=255)),
                ("action_type", models.CharField(choices=[("upload_created", "Upload Created"), ("normalization_completed", "Normalization Completed"), ("record_edited", "Record Edited"), ("record_approved", "Record Approved"), ("record_rejected", "Record Rejected"), ("record_locked", "Record Locked")], max_length=50)),
                ("entity_type", models.CharField(max_length=50)),
                ("entity_id", models.UUIDField()),
                ("timestamp", models.DateTimeField(auto_now_add=True)),
                ("snapshot", models.JSONField(default=dict)),
                ("tenant", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="audit_logs", to="tenants.tenant")),
            ],
            options={"db_table": "audit_log", "ordering": ["-timestamp"]},
        ),
    ]

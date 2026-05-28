from django.contrib import admin

from .models import NormalizedRecord, RawRecord, Upload


@admin.register(Upload)
class UploadAdmin(admin.ModelAdmin):
    list_display = (
        "filename",
        "source_type",
        "status",
        "uploader",
        "tenant",
        "row_count",
        "normalized_count",
        "issue_count",
        "created_at",
    )
    list_filter = ("status", "source_type", "tenant")
    search_fields = ("filename", "uploader")
    readonly_fields = ("id", "created_at", "updated_at")
    ordering = ("-created_at",)


@admin.register(RawRecord)
class RawRecordAdmin(admin.ModelAdmin):
    list_display = ("id", "upload", "tenant", "row_index", "created_at")
    list_filter = ("tenant",)
    search_fields = ("upload__filename",)
    readonly_fields = ("id", "upload", "tenant", "row_index", "raw_data", "created_at")
    ordering = ("upload", "row_index")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(NormalizedRecord)
class NormalizedRecordAdmin(admin.ModelAdmin):
    list_display = (
        "id", "source_type", "date", "quantity", "quantity_unit",
        "normalization_status", "approval_status", "tenant", "created_at",
    )
    list_filter = ("source_type", "normalization_status", "approval_status", "tenant")
    search_fields = ("site_location",)
    readonly_fields = ("id", "raw_record", "upload", "tenant", "created_at", "updated_at")
    ordering = ("-created_at",)

from django.contrib import admin

from .models import Approval, ReviewIssue


@admin.register(ReviewIssue)
class ReviewIssueAdmin(admin.ModelAdmin):
    list_display = ("issue_type", "severity", "status", "field_name", "normalized_record", "created_at")
    list_filter = ("issue_type", "severity", "status")
    search_fields = ("field_name", "description", "raw_value")
    readonly_fields = ("id", "created_at")
    ordering = ("-created_at",)


@admin.register(Approval)
class ApprovalAdmin(admin.ModelAdmin):
    list_display = ("decision", "analyst", "normalized_record", "created_at")
    list_filter = ("decision",)
    search_fields = ("analyst", "reason", "notes")
    readonly_fields = ("id", "created_at")
    ordering = ("-created_at",)

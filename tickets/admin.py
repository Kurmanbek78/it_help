from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import Attachment, Category, Comment, Location, Ticket, TicketHistory, User


class AttachmentInline(admin.TabularInline):
    model = Attachment
    extra = 0
    max_num = 3
    readonly_fields = ("created_at",)


class TicketHistoryInline(admin.TabularInline):
    model = TicketHistory
    extra = 0
    can_delete = False
    readonly_fields = ("actor", "old_status", "new_status", "note", "created_at")

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (("Роль", {"fields": ("role",)}),)
    add_fieldsets = UserAdmin.add_fieldsets + (("Роль", {"fields": ("role",)}),)
    list_display = ("username", "email", "role", "is_staff")
    list_filter = ("role", "is_staff")
    search_fields = ("username", "email", "first_name", "last_name")


@admin.register(Location)
class LocationAdmin(admin.ModelAdmin):
    list_display = ("building", "room")
    list_filter = ("building",)
    search_fields = ("building", "room")


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name",)
    search_fields = ("name",)


@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "location", "category", "status", "priority", "author", "assignee", "created_at", "resolved_at")
    list_filter = ("status", "priority", "category", "location")
    search_fields = ("title", "description", "author__username", "assignee__username")
    readonly_fields = ("status", "priority", "author", "assignee", "created_at", "updated_at", "resolved_at")
    inlines = [AttachmentInline, TicketHistoryInline]

    def has_add_permission(self, request):
        return False


@admin.register(Attachment)
class AttachmentAdmin(admin.ModelAdmin):
    list_display = ("id", "ticket", "file", "created_at")
    list_filter = ("created_at",)
    search_fields = ("ticket__title",)
    readonly_fields = ("created_at",)

    def has_add_permission(self, request):
        return False


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ("id", "ticket", "author", "short_text", "created_at")
    list_filter = ("created_at",)
    search_fields = ("text", "author__username", "ticket__title")
    readonly_fields = ("created_at",)

    @admin.display(description="Текст")
    def short_text(self, obj):
        return obj.text[:60] + ("…" if len(obj.text) > 60 else "")


@admin.register(TicketHistory)
class TicketHistoryAdmin(admin.ModelAdmin):
    list_display = ("id", "ticket", "actor", "old_status", "new_status", "note", "created_at")
    list_filter = ("old_status", "new_status", "created_at")
    search_fields = ("ticket__title", "actor__username", "note")
    readonly_fields = ("ticket", "actor", "old_status", "new_status", "note", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

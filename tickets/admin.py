from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import Attachment, Category, Comment, Location, Ticket, TicketHistory, User


@admin.register(User)
class CustomUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (("Роль", {"fields": ("role",)}),)
    add_fieldsets = UserAdmin.add_fieldsets + (("Роль", {"fields": ("role",)}),)
    list_display = ("username", "role", "is_staff")
    list_filter = ("role",)


@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display = ("id", "title", "status", "priority", "author", "assignee")
    list_filter = ("status", "priority", "category")


admin.site.register(Location)
admin.site.register(Category)
admin.site.register(Attachment)
admin.site.register(Comment)
admin.site.register(TicketHistory)
"""Django admin registrations for rubrics and posts."""
from django.contrib import admin

from .models import Post, Rubric


@admin.register(Rubric)
class RubricAdmin(admin.ModelAdmin):
    list_display = ("code", "name_uz", "name_ru", "hashtag", "sort_order")
    ordering = ("sort_order", "code")
    search_fields = ("code", "name_uz", "name_ru", "hashtag")


@admin.register(Post)
class PostAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "rubric",
        "language",
        "status",
        "scheduled_at",
        "comments_enabled",
        "telegram_message_id",
        "published_at",
    )
    list_filter = ("status", "rubric", "language", "comments_enabled")
    search_fields = ("text", "extra_hashtags", "error_message")
    filter_horizontal = ("products", "stores", "cities")
    readonly_fields = ("claimed_at", "telegram_message_id", "discussion_message_id", "published_at")

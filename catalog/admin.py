"""Django admin registrations for catalog models."""
from django.contrib import admin

from .models import Basket, BasketItem, Category, City, Price, Product, Store


@admin.register(City)
class CityAdmin(admin.ModelAdmin):
    list_display = ("name_uz", "name_ru", "hashtag", "slug")
    search_fields = ("name_uz", "name_ru", "hashtag")
    prepopulated_fields = {"slug": ("name_uz",)}


@admin.register(Store)
class StoreAdmin(admin.ModelAdmin):
    list_display = ("name", "city", "address", "is_new", "is_active", "opening_date")
    list_filter = ("city", "is_new", "is_active")
    search_fields = ("name", "address", "city__name_uz")


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name_uz", "name_ru", "slug")
    search_fields = ("name_uz", "name_ru")
    prepopulated_fields = {"slug": ("name_uz",)}


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("id", "name_uz", "name_ru", "category", "unit", "brand")
    list_filter = ("category", "unit")
    search_fields = ("name_uz", "name_ru", "brand")


@admin.register(Price)
class PriceAdmin(admin.ModelAdmin):
    list_display = ("product", "store", "price", "is_promo", "old_price", "recorded_at")
    list_filter = ("is_promo", "store__city", "store", "product__category")
    search_fields = ("product__name_uz", "store__name")
    date_hierarchy = "recorded_at"


class BasketItemInline(admin.TabularInline):
    model = BasketItem
    extra = 1
    autocomplete_fields = ("product",)


@admin.register(Basket)
class BasketAdmin(admin.ModelAdmin):
    list_display = ("name_uz", "name_ru", "created_at")
    search_fields = ("name_uz", "name_ru")
    inlines = (BasketItemInline,)

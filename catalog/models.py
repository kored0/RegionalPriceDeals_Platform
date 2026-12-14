"""Core data models for locations, stores, products, price history, and baskets."""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone
from django.utils.text import slugify
from django.utils.translation import get_language
from django.utils.translation import gettext_lazy as _


def normalize_hashtag(raw_tag: str) -> str:
    """Normalize a single hashtag token to lowercase with a leading '#'."""
    cleaned = raw_tag.strip().lstrip("#").replace(" ", "_").lower()
    return f"#{cleaned}" if cleaned else ""


class LocalizedNameMixin:
    """Provide Uzbek-first name resolution with optional Russian translation."""

    def get_name(self, language: str | None = None) -> str:
        lang = (language or get_language() or "uz").lower()
        if lang.startswith("ru") and getattr(self, "name_ru", ""):
            return self.name_ru
        return self.name_uz


class City(LocalizedNameMixin, models.Model):
    """Fergana Valley city or district with an associated Telegram hashtag."""

    name_uz = models.CharField(_("Nomi (O'zbekcha)"), max_length=100, unique=True)
    name_ru = models.CharField(_("Nomi (Ruscha)"), max_length=100, blank=True)
    slug = models.SlugField(_("Slug"), max_length=100, unique=True, blank=True)
    hashtag = models.CharField(_("Xeshteg"), max_length=64, unique=True)

    class Meta:
        verbose_name = _("Shahar / Tuman")
        verbose_name_plural = _("Shaharlar va tumanlar")
        ordering = ["name_uz"]

    def clean(self):
        self.hashtag = normalize_hashtag(self.hashtag)
        if not self.hashtag or len(self.hashtag) < 2:
            raise ValidationError({"hashtag": _("Yaroqli xeshteg kiriting (masalan: #qoqon).")})
        if not self.slug:
            self.slug = slugify(self.name_uz)

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name_uz)
        if self.hashtag:
            self.hashtag = normalize_hashtag(self.hashtag)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.get_name()


class Store(models.Model):
    """Physical retail store in a city."""

    name = models.CharField(_("Do'kon nomi"), max_length=150)
    city = models.ForeignKey(
        City,
        on_delete=models.PROTECT,
        related_name="stores",
        verbose_name=_("Shahar"),
    )
    address = models.CharField(_("Manzil"), max_length=255)
    map_url = models.URLField(_("Xarita havolasi"), blank=True)
    latitude = models.DecimalField(
        _("Kenglik (latitude)"), max_digits=9, decimal_places=6, null=True, blank=True
    )
    longitude = models.DecimalField(
        _("Uzunlik (longitude)"), max_digits=9, decimal_places=6, null=True, blank=True
    )
    opening_date = models.DateField(_("Ochilish sanasi"), null=True, blank=True)
    is_new = models.BooleanField(_("Yangi do'kon"), default=False)
    is_active = models.BooleanField(_("Faol"), default=True)
    created_at = models.DateTimeField(_("Yaratilgan vaqt"), auto_now_add=True)

    class Meta:
        verbose_name = _("Do'kon")
        verbose_name_plural = _("Do'konlar")
        ordering = ["city__name_uz", "name"]
        unique_together = [("name", "city")]

    @property
    def maps_link(self) -> str:
        if self.map_url:
            return self.map_url
        if self.latitude is not None and self.longitude is not None:
            return f"https://maps.google.com/?q={self.latitude},{self.longitude}"
        return ""

    def __str__(self) -> str:
        return f"{self.name} ({self.city.get_name()})"


class Category(LocalizedNameMixin, models.Model):
    """Product category such as groceries, dairy, or household chemicals."""

    name_uz = models.CharField(_("Nomi (O'zbekcha)"), max_length=120, unique=True)
    name_ru = models.CharField(_("Nomi (Ruscha)"), max_length=120, blank=True)
    slug = models.SlugField(_("Slug"), max_length=120, unique=True, blank=True)

    class Meta:
        verbose_name = _("Kategoriya")
        verbose_name_plural = _("Kategoriyalar")
        ordering = ["name_uz"]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name_uz)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.get_name()


class Product(LocalizedNameMixin, models.Model):
    """Trackable retail product with unit of measure and optional photo."""

    class Unit(models.TextChoices):
        KG = "kg", _("kg")
        LITRE = "litre", _("litr")
        PIECE = "piece", _("dona")
        PACK = "pack", _("qadoq")

    name_uz = models.CharField(_("Nomi (O'zbekcha)"), max_length=200)
    name_ru = models.CharField(_("Nomi (Ruscha)"), max_length=200, blank=True)
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="products",
        verbose_name=_("Kategoriya"),
    )
    unit = models.CharField(
        _("O'lchov birligi"),
        max_length=16,
        choices=Unit.choices,
        default=Unit.KG,
    )
    brand = models.CharField(_("Brend"), max_length=120, blank=True)
    description = models.TextField(_("Tavsif"), blank=True)
    photo = models.ImageField(_("Rasm"), upload_to="products/", blank=True, null=True)
    created_at = models.DateTimeField(_("Yaratilgan vaqt"), auto_now_add=True)

    class Meta:
        verbose_name = _("Mahsulot")
        verbose_name_plural = _("Mahsulotlar")
        ordering = ["name_uz"]

    def __str__(self) -> str:
        brand_part = f" ({self.brand})" if self.brand else ""
        return f"{self.get_name()}{brand_part}"


class Price(models.Model):
    """Append-only price history entry for a product at a specific store."""

    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="prices",
        verbose_name=_("Mahsulot"),
    )
    store = models.ForeignKey(
        Store,
        on_delete=models.CASCADE,
        related_name="prices",
        verbose_name=_("Do'kon"),
    )
    price = models.PositiveIntegerField(
        _("Narx (so'm)"),
        validators=[MinValueValidator(1)],
    )
    recorded_at = models.DateTimeField(
        _("Kiritilgan sana"),
        default=timezone.now,
        db_index=True,
    )
    is_promo = models.BooleanField(_("Aksiya / Chegirma"), default=False)
    old_price = models.PositiveIntegerField(
        _("Eski narx (so'm)"),
        null=True,
        blank=True,
    )
    promo_start = models.DateField(_("Aksiya boshlanish sanasi"), null=True, blank=True)
    promo_end = models.DateField(_("Aksiya tugash sanasi"), null=True, blank=True)

    class Meta:
        verbose_name = _("Narx")
        verbose_name_plural = _("Narxlar tarixi")
        ordering = ["-recorded_at", "-id"]
        indexes = [
            models.Index(fields=["product", "store", "-recorded_at", "-id"]),
        ]

    def clean(self):
        errors = {}
        if self.price is not None and self.price <= 0:
            errors["price"] = _("Narx 0 dan katta bo'lishi kerak.")
        if self.is_promo and self.old_price is not None and self.price is not None:
            if self.old_price <= self.price:
                errors["old_price"] = _("Eski narx joriy aksiya narxidan katta bo'lishi kerak.")
        if self.promo_start and self.promo_end and self.promo_end < self.promo_start:
            errors["promo_end"] = _("Aksiya tugash sanasi boshlanish sanasidan oldin bo'lishi mumkin emas.")
        if errors:
            raise ValidationError(errors)

    def is_active_promo(self, on_date=None) -> bool:
        if not self.is_promo:
            return False
        today = on_date or timezone.localdate()
        if self.promo_start and today < self.promo_start:
            return False
        if self.promo_end and today > self.promo_end:
            return False
        return True

    @property
    def discount_percent(self) -> int | None:
        if self.is_promo and self.old_price and self.old_price > self.price:
            return round(((self.old_price - self.price) / self.old_price) * 100)
        return None

    def __str__(self) -> str:
        return f"{self.product.get_name()} @ {self.store.name}: {self.price:,} so'm"


class Basket(LocalizedNameMixin, models.Model):
    """Named basket of products and quantities used for cross-store comparison."""

    name_uz = models.CharField(_("Savat nomi (O'zbekcha)"), max_length=150)
    name_ru = models.CharField(_("Savat nomi (Ruscha)"), max_length=150, blank=True)
    description = models.TextField(_("Tavsif"), blank=True)
    created_at = models.DateTimeField(_("Yaratilgan vaqt"), auto_now_add=True)

    class Meta:
        verbose_name = _("Savat")
        verbose_name_plural = _("Savatlar")
        ordering = ["name_uz"]

    def __str__(self) -> str:
        return self.get_name()


class BasketItem(models.Model):
    """Product and quantity entry within a comparison basket."""

    basket = models.ForeignKey(
        Basket,
        on_delete=models.CASCADE,
        related_name="items",
        verbose_name=_("Savat"),
    )
    product = models.ForeignKey(
        Product,
        on_delete=models.CASCADE,
        related_name="basket_items",
        verbose_name=_("Mahsulot"),
    )
    quantity = models.DecimalField(
        _("Miqdor"),
        max_digits=8,
        decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01"))],
    )

    class Meta:
        verbose_name = _("Savat mahsuloti")
        verbose_name_plural = _("Savat mahsulotlari")
        unique_together = [("basket", "product")]
        ordering = ["product__name_uz"]

    def __str__(self) -> str:
        return f"{self.quantity} {self.product.get_unit_display()} {self.product.get_name()}"

"""Models for Telegram rubrics and scheduled channel posts."""
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _

from catalog.models import City, LocalizedNameMixin, Product, Store, normalize_hashtag


class Rubric(LocalizedNameMixin, models.Model):
    """Channel content category with an automatic hashtag."""

    code = models.SlugField(_("Kod"), max_length=64, unique=True)
    name_uz = models.CharField(_("Nomi (O'zbekcha)"), max_length=120)
    name_ru = models.CharField(_("Nomi (Ruscha)"), max_length=120, blank=True)
    hashtag = models.CharField(_("Xeshteg"), max_length=64)
    sort_order = models.PositiveSmallIntegerField(_("Tartib"), default=0)

    class Meta:
        verbose_name = _("Rubrika")
        verbose_name_plural = _("Rubrikalar")
        ordering = ["sort_order", "code"]

    def clean(self):
        self.hashtag = normalize_hashtag(self.hashtag)
        if not self.hashtag or len(self.hashtag) < 2:
            raise ValidationError({"hashtag": _("Yaroqli xeshteg kiriting (masalan: #chegirma).")})

    def save(self, *args, **kwargs):
        if self.hashtag:
            self.hashtag = normalize_hashtag(self.hashtag)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.get_name()} ({self.hashtag})"


class Post(models.Model):
    """Telegram channel post supporting drafting, scheduling, and delivery tracking."""

    class Status(models.TextChoices):
        DRAFT = "draft", _("Qoralama")
        SCHEDULED = "scheduled", _("Rejalashtirilgan")
        PUBLISHING = "publishing", _("Yuborilmoqda")
        PUBLISHED = "published", _("Chop etilgan")
        FAILED = "failed", _("Xatolik")

    class Language(models.TextChoices):
        UZ = "uz", "O'zbek (Lotin)"
        RU = "ru", "Русский"

    rubric = models.ForeignKey(
        Rubric,
        on_delete=models.PROTECT,
        related_name="posts",
        verbose_name=_("Rubrika"),
    )
    language = models.CharField(
        _("Til"),
        max_length=8,
        choices=Language.choices,
        default=Language.UZ,
    )
    text = models.TextField(_("Post matni (Telegram HTML)"))
    photo = models.ImageField(_("Rasm"), upload_to="posts/", blank=True, null=True)
    products = models.ManyToManyField(
        Product,
        blank=True,
        related_name="posts",
        verbose_name=_("Bog'langan mahsulotlar"),
    )
    stores = models.ManyToManyField(
        Store,
        blank=True,
        related_name="posts",
        verbose_name=_("Bog'langan do'konlar"),
    )
    cities = models.ManyToManyField(
        City,
        blank=True,
        related_name="posts",
        verbose_name=_("Shaharlar (xeshteg uchun)"),
    )
    extra_hashtags = models.CharField(
        _("Qo'shimcha xeshteglar"),
        max_length=255,
        blank=True,
        help_text=_("Bo'sh joy bilan ajrating, masalan: #sut #foydali"),
    )
    scheduled_at = models.DateTimeField(
        _("Rejalashtirilgan vaqt (Toshkent)"),
        null=True,
        blank=True,
        db_index=True,
    )
    comments_enabled = models.BooleanField(_("Izohlarni yoqish"), default=True)
    status = models.CharField(
        _("Holat"),
        max_length=16,
        choices=Status.choices,
        default=Status.DRAFT,
        db_index=True,
    )
    claimed_at = models.DateTimeField(_("Qulflangan vaqt"), null=True, blank=True)
    telegram_message_id = models.BigIntegerField(
        _("Telegram xabar ID"), null=True, blank=True
    )
    discussion_message_id = models.BigIntegerField(
        _("Muhokama guruhi xabar ID"), null=True, blank=True
    )
    published_at = models.DateTimeField(_("Chop etilgan vaqt"), null=True, blank=True)
    error_message = models.TextField(_("Xatolik matni"), blank=True)
    created_at = models.DateTimeField(_("Yaratilgan vaqt"), auto_now_add=True)
    updated_at = models.DateTimeField(_("Yangilangan vaqt"), auto_now=True)

    class Meta:
        verbose_name = _("Post")
        verbose_name_plural = _("Postlar")
        ordering = ["-created_at", "-id"]

    def clean(self):
        from .services import build_hashtags, format_telegram_post_text, validate_telegram_message

        if self.status == self.Status.SCHEDULED and not self.scheduled_at:
            raise ValidationError(
                {"scheduled_at": _("Rejalashtirilgan post uchun sana va vaqtni kiriting.")}
            )

        if self.rubric_id and self.text is not None:
            cities = list(self.cities.all()) if self.pk else []
            hashtags = build_hashtags(self.rubric, cities, self.extra_hashtags)
            full_text = format_telegram_post_text(self.text, hashtags)
            validate_telegram_message(full_text, has_photo=bool(self.photo))

    def get_hashtags(self, cities=None) -> list[str]:
        from .services import build_hashtags

        city_list = list(cities) if cities is not None else (list(self.cities.all()) if self.pk else [])
        return build_hashtags(self.rubric, city_list, self.extra_hashtags)

    def render_telegram_message(self, cities=None) -> str:
        from .services import format_telegram_post_text

        return format_telegram_post_text(self.text, self.get_hashtags(cities=cities))

    def __str__(self) -> str:
        preview = (self.text or "").replace("\n", " ")[:40]
        return f"[{self.get_status_display()}] {self.rubric.hashtag}: {preview}"

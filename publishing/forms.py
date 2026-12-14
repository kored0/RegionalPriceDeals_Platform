"""Forms for creating, editing, scheduling, and generating Telegram posts."""
from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from catalog.forms import CHECKBOX_CLASS, INPUT_CLASS, StyledFormMixin
from catalog.models import Basket, City, Product, Store

from .models import Post, Rubric
from .services import build_hashtags, format_telegram_post_text, validate_telegram_message


class PostForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Post
        fields = [
            "rubric",
            "language",
            "text",
            "photo",
            "cities",
            "products",
            "stores",
            "extra_hashtags",
            "scheduled_at",
            "comments_enabled",
            "status",
        ]
        widgets = {
            "text": forms.Textarea(
                attrs={
                    "rows": 8,
                    "placeholder": "<b>Sarlavha</b>\n\nPost matnini shu yerga yozing...",
                }
            ),
            "scheduled_at": forms.DateTimeInput(
                format="%Y-%m-%dT%H:%M",
                attrs={"type": "datetime-local"},
            ),
            "cities": forms.SelectMultiple(attrs={"size": 4}),
            "products": forms.SelectMultiple(attrs={"size": 4}),
            "stores": forms.SelectMultiple(attrs={"size": 4}),
            "extra_hashtags": forms.TextInput(attrs={"placeholder": "#foydali #vodiy"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["scheduled_at"].input_formats = ["%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"]
        choices = [
            (Post.Status.DRAFT, Post.Status.DRAFT.label),
            (Post.Status.SCHEDULED, Post.Status.SCHEDULED.label),
        ]
        if self.instance and self.instance.pk:
            if self.instance.status == Post.Status.FAILED:
                choices.append((Post.Status.FAILED, Post.Status.FAILED.label))
            elif self.instance.status == Post.Status.PUBLISHED:
                choices.append((Post.Status.PUBLISHED, Post.Status.PUBLISHED.label))
        self.fields["status"].choices = choices
        self._apply_widget_styles()

    def clean(self):
        cleaned = super().clean()
        status = cleaned.get("status")
        scheduled_at = cleaned.get("scheduled_at")
        rubric = cleaned.get("rubric")
        text = cleaned.get("text")
        cities = cleaned.get("cities") or []
        extra_hashtags = cleaned.get("extra_hashtags") or ""

        if status == Post.Status.SCHEDULED and not scheduled_at:
            self.add_error(
                "scheduled_at",
                _("Rejalashtirilgan post uchun sana va vaqtni (Asia/Tashkent) kiriting."),
            )

        photo_val = cleaned.get("photo")
        # In ModelForm, False means user checked "Clear" on existing ImageField.
        if photo_val is False:
            has_photo = False
        elif photo_val is not None:
            has_photo = True
        else:
            has_photo = bool(self.instance and self.instance.pk and self.instance.photo)

        if rubric and text is not None:
            hashtags = build_hashtags(rubric, list(cities), extra_hashtags)
            full_text = format_telegram_post_text(text, hashtags)
            try:
                validate_telegram_message(full_text, has_photo=has_photo)
            except ValidationError as exc:
                self.add_error("text", exc)

        return cleaned


class PromoGeneratorForm(StyledFormMixin, forms.Form):
    language = forms.ChoiceField(label=_("Til"), choices=Post.Language.choices, initial=Post.Language.UZ)
    city = forms.ModelChoiceField(
        label=_("Shahar (ixtiyoriy)"), queryset=City.objects.all(), required=False
    )
    store = forms.ModelChoiceField(
        label=_("Do'kon (ixtiyoriy)"),
        queryset=Store.objects.filter(is_active=True).select_related("city"),
        required=False,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_widget_styles()


class PriceGeneratorForm(StyledFormMixin, forms.Form):
    language = forms.ChoiceField(label=_("Til"), choices=Post.Language.choices, initial=Post.Language.UZ)
    product = forms.ModelChoiceField(
        label=_("Mahsulot"),
        queryset=Product.objects.select_related("category").order_by("name_uz"),
    )
    attach_chart = forms.BooleanField(
        label=_("Narx dinamikasi grafigini (PNG rasm) biriktirish"),
        required=False,
        initial=True,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_widget_styles()


class BasketGeneratorForm(StyledFormMixin, forms.Form):
    language = forms.ChoiceField(label=_("Til"), choices=Post.Language.choices, initial=Post.Language.UZ)
    basket = forms.ModelChoiceField(label=_("Savat"), queryset=Basket.objects.all())
    city = forms.ModelChoiceField(
        label=_("Shahar (ixtiyoriy)"), queryset=City.objects.all(), required=False
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_widget_styles()


class NewStoreGeneratorForm(StyledFormMixin, forms.Form):
    language = forms.ChoiceField(label=_("Til"), choices=Post.Language.choices, initial=Post.Language.UZ)
    store = forms.ModelChoiceField(
        label=_("Yangi do'kon"),
        queryset=Store.objects.filter(is_new=True).select_related("city"),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.fields["store"].queryset.exists():
            self.fields["store"].queryset = Store.objects.filter(is_active=True).select_related("city")
        self._apply_widget_styles()

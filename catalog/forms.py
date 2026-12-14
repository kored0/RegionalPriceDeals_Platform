"""Forms for managing products, stores, fast price entry, and baskets."""
from django import forms
from django.forms import inlineformset_factory
from django.utils.translation import gettext_lazy as _

from .models import Basket, BasketItem, Price, Product, Store

INPUT_CLASS = (
    "w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 "
    "shadow-sm focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500/20"
)
CHECKBOX_CLASS = "h-4 w-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500"


class StyledFormMixin:
    """Apply consistent Tailwind styling to Django form widgets."""

    def _apply_widget_styles(self):
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, forms.CheckboxInput):
                widget.attrs.setdefault("class", CHECKBOX_CLASS)
            elif isinstance(widget, forms.FileInput):
                widget.attrs.setdefault(
                    "class",
                    "block w-full text-sm text-slate-600 file:mr-4 file:rounded-lg "
                    "file:border-0 file:bg-blue-50 file:px-4 file:py-2 file:text-sm "
                    "file:font-semibold file:text-blue-700 hover:file:bg-blue-100",
                )
            else:
                existing = widget.attrs.get("class", "")
                widget.attrs["class"] = f"{INPUT_CLASS} {existing}".strip()


class ProductForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Product
        fields = ["name_uz", "name_ru", "category", "unit", "brand", "description", "photo"]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_widget_styles()


class StoreForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Store
        fields = [
            "name",
            "city",
            "address",
            "map_url",
            "latitude",
            "longitude",
            "opening_date",
            "is_new",
            "is_active",
        ]
        widgets = {
            "opening_date": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_widget_styles()


class FastPriceEntryForm(StyledFormMixin, forms.ModelForm):
    """Optimized price-entry form for high-frequency daily price logging."""

    class Meta:
        model = Price
        fields = [
            "store",
            "product",
            "price",
            "is_promo",
            "old_price",
            "promo_start",
            "promo_end",
        ]
        widgets = {
            "price": forms.NumberInput(attrs={"min": 1, "step": 100, "placeholder": "12500"}),
            "old_price": forms.NumberInput(attrs={"min": 1, "step": 100, "placeholder": "15000"}),
            "promo_start": forms.DateInput(attrs={"type": "date"}),
            "promo_end": forms.DateInput(attrs={"type": "date"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["store"].queryset = Store.objects.filter(is_active=True).select_related("city")
        self.fields["product"].queryset = Product.objects.select_related("category")
        self._apply_widget_styles()
        self.fields["price"].widget.attrs["autofocus"] = "autofocus"

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("is_promo"):
            cleaned["old_price"] = None
            cleaned["promo_start"] = None
            cleaned["promo_end"] = None
        return cleaned


class BasketForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Basket
        fields = ["name_uz", "name_ru", "description"]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._apply_widget_styles()


class BasketItemForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = BasketItem
        fields = ["product", "quantity"]
        widgets = {
            "quantity": forms.NumberInput(attrs={"step": "0.01", "min": "0.01"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["product"].queryset = Product.objects.select_related("category")
        self._apply_widget_styles()


BasketItemFormSet = inlineformset_factory(
    Basket,
    BasketItem,
    form=BasketItemForm,
    extra=3,
    can_delete=True,
)

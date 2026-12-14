"""Views for operator dashboard, products, stores, fast price entry, and baskets."""
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _

from publishing.models import Post

from .forms import BasketForm, BasketItemFormSet, FastPriceEntryForm, ProductForm, StoreForm
from .models import Basket, Category, City, Price, Product, Store
from .services import (
    build_product_price_chart_data,
    compare_basket,
    get_latest_prices_for_product,
)


def staff_required(view_func):
    """Restrict access to authenticated staff users only."""
    decorated = user_passes_test(lambda u: u.is_active and u.is_staff)(view_func)
    return login_required(decorated)


@staff_required
def dashboard(request):
    now = timezone.now()
    week_ago = now - timedelta(days=7)

    context = {
        "products_count": Product.objects.count(),
        "stores_count": Store.objects.filter(is_active=True).count(),
        "prices_this_week_count": Price.objects.filter(recorded_at__gte=week_ago).count(),
        "baskets_count": Basket.objects.count(),
        "upcoming_posts": Post.objects.filter(status=Post.Status.SCHEDULED)
        .select_related("rubric")
        .order_by("scheduled_at")[:8],
        "failed_posts": Post.objects.filter(status=Post.Status.FAILED)
        .select_related("rubric")
        .order_by("-updated_at")[:8],
        "recent_prices": Price.objects.select_related("product", "store", "store__city")
        .order_by("-recorded_at", "-id")[:8],
    }
    return render(request, "catalog/dashboard.html", context)


@staff_required
def product_list(request):
    q = request.GET.get("q", "").strip()
    category_id = request.GET.get("category", "").strip()

    products = Product.objects.select_related("category").order_by("name_uz")
    if q:
        products = products.filter(
            Q(name_uz__icontains=q) | Q(name_ru__icontains=q) | Q(brand__icontains=q)
        )
    if category_id:
        products = products.filter(category_id=category_id)

    return render(
        request,
        "catalog/product_list.html",
        {
            "products": products,
            "categories": Category.objects.all(),
            "q": q,
            "selected_category": category_id,
        },
    )


@staff_required
def product_create(request):
    if request.method == "POST":
        form = ProductForm(request.POST, request.FILES)
        if form.is_valid():
            product = form.save()
            messages.success(request, _("Mahsulot muvaffaqiyatli qo'shildi."))
            return redirect("catalog:product_detail", pk=product.pk)
    else:
        form = ProductForm()
    return render(
        request,
        "catalog/product_form.html",
        {"form": form, "is_create": True},
    )


@staff_required
def product_edit(request, pk: int):
    product = get_object_or_404(Product, pk=pk)
    if request.method == "POST":
        form = ProductForm(request.POST, request.FILES, instance=product)
        if form.is_valid():
            form.save()
            messages.success(request, _("Mahsulot ma'lumotlari yangilandi."))
            return redirect("catalog:product_detail", pk=product.pk)
    else:
        form = ProductForm(instance=product)
    return render(
        request,
        "catalog/product_form.html",
        {"form": form, "product": product, "is_create": False},
    )


@staff_required
def product_detail(request, pk: int):
    product = get_object_or_404(Product.objects.select_related("category"), pk=pk)
    current_prices, cheapest_price = get_latest_prices_for_product(product, active_stores_only=False)
    price_history = (
        product.prices.select_related("store", "store__city")
        .order_by("-recorded_at", "-id")[:100]
    )
    chart_data = build_product_price_chart_data(product)

    return render(
        request,
        "catalog/product_detail.html",
        {
            "product": product,
            "current_prices": current_prices,
            "cheapest_price": cheapest_price,
            "price_history": price_history,
            "chart_data": chart_data,
        },
    )


@staff_required
def store_list(request):
    city_id = request.GET.get("city", "").strip()
    stores = Store.objects.select_related("city").order_by("city__name_uz", "name")
    if city_id:
        stores = stores.filter(city_id=city_id)

    return render(
        request,
        "catalog/store_list.html",
        {
            "stores": stores,
            "cities": City.objects.all(),
            "selected_city": city_id,
        },
    )


@staff_required
def store_create(request):
    if request.method == "POST":
        form = StoreForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, _("Do'kon muvaffaqiyatli qo'shildi."))
            return redirect("catalog:store_list")
    else:
        form = StoreForm()
    return render(
        request,
        "catalog/store_form.html",
        {"form": form, "is_create": True},
    )


@staff_required
def store_edit(request, pk: int):
    store = get_object_or_404(Store, pk=pk)
    if request.method == "POST":
        form = StoreForm(request.POST, instance=store)
        if form.is_valid():
            form.save()
            messages.success(request, _("Do'kon ma'lumotlari yangilandi."))
            return redirect("catalog:store_list")
    else:
        form = StoreForm(instance=store)
    return render(
        request,
        "catalog/store_form.html",
        {"form": form, "store": store, "is_create": False},
    )


@staff_required
def price_entry(request):
    """Fast daily price entry form preserving selected store across rapid entries."""
    initial = {}
    if request.GET.get("store"):
        initial["store"] = request.GET.get("store")
    if request.GET.get("product"):
        initial["product"] = request.GET.get("product")

    if request.method == "POST":
        form = FastPriceEntryForm(request.POST)
        if form.is_valid():
            price_obj = form.save()
            messages.success(
                request,
                _("%(product)s — %(store)s: %(price)s so'm saqlandi.")
                % {
                    "product": price_obj.product.get_name(),
                    "store": price_obj.store.name,
                    "price": f"{price_obj.price:,}".replace(",", " "),
                },
            )
            if "save_and_add" in request.POST:
                url = reverse("catalog:price_entry") + f"?store={price_obj.store_id}"
                return redirect(url)
            return redirect("catalog:price_entry")
    else:
        form = FastPriceEntryForm(initial=initial)

    recent_prices = Price.objects.select_related("product", "store", "store__city").order_by(
        "-recorded_at", "-id"
    )[:15]
    return render(
        request,
        "catalog/price_entry.html",
        {"form": form, "recent_prices": recent_prices},
    )


@staff_required
def basket_list(request):
    baskets = Basket.objects.prefetch_related("items__product").order_by("name_uz")
    return render(request, "catalog/basket_list.html", {"baskets": baskets})


@staff_required
def basket_create(request):
    if request.method == "POST":
        form = BasketForm(request.POST)
        formset = BasketItemFormSet(request.POST)
        if form.is_valid() and formset.is_valid():
            with transaction.atomic():
                basket = form.save()
                formset.instance = basket
                formset.save()
            messages.success(request, _("Savat muvaffaqiyatli yaratildi."))
            return redirect("catalog:basket_compare", pk=basket.pk)
    else:
        form = BasketForm()
        formset = BasketItemFormSet()
    return render(
        request,
        "catalog/basket_form.html",
        {"form": form, "formset": formset, "is_create": True},
    )


@staff_required
def basket_edit(request, pk: int):
    basket = get_object_or_404(Basket, pk=pk)
    if request.method == "POST":
        form = BasketForm(request.POST, instance=basket)
        formset = BasketItemFormSet(request.POST, instance=basket)
        if form.is_valid() and formset.is_valid():
            with transaction.atomic():
                form.save()
                formset.save()
            messages.success(request, _("Savat yangilandi."))
            return redirect("catalog:basket_compare", pk=basket.pk)
    else:
        form = BasketForm(instance=basket)
        formset = BasketItemFormSet(instance=basket)
    return render(
        request,
        "catalog/basket_form.html",
        {"form": form, "formset": formset, "basket": basket, "is_create": False},
    )


@staff_required
def basket_compare(request, pk: int):
    basket = get_object_or_404(Basket, pk=pk)
    city_id = request.GET.get("city", "").strip()
    selected_city = City.objects.filter(pk=city_id).first() if city_id else None

    comparisons = compare_basket(basket, city=selected_city)
    items = list(basket.items.select_related("product").order_by("product__name_uz"))

    return render(
        request,
        "catalog/basket_compare.html",
        {
            "basket": basket,
            "items": items,
            "comparisons": comparisons,
            "cities": City.objects.all(),
            "selected_city": selected_city,
        },
    )

"""Views for managing, previewing, and generating Telegram posts."""
import json

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from catalog.models import Basket, City, Product, Store
from catalog.views import staff_required

from .forms import (
    BasketGeneratorForm,
    NewStoreGeneratorForm,
    PostForm,
    PriceGeneratorForm,
    PromoGeneratorForm,
)
from .models import Post, Rubric
from .services import (
    TELEGRAM_CAPTION_LIMIT,
    TELEGRAM_TEXT_LIMIT,
    generate_basket_draft,
    generate_new_store_draft,
    generate_price_draft,
    generate_promo_draft,
)


def _build_preview_context():
    rubric_hashtags = {str(r.pk): r.hashtag for r in Rubric.objects.all()}
    city_hashtags = {str(c.pk): c.hashtag for c in City.objects.all()}
    return {
        "rubric_hashtags_json": json.dumps(rubric_hashtags),
        "city_hashtags_json": json.dumps(city_hashtags),
        "text_limit": TELEGRAM_TEXT_LIMIT,
        "caption_limit": TELEGRAM_CAPTION_LIMIT,
    }


@staff_required
def post_list(request):
    status = request.GET.get("status", "").strip()
    posts = Post.objects.select_related("rubric").prefetch_related("cities").order_by(
        "-created_at", "-id"
    )
    if status:
        posts = posts.filter(status=status)

    return render(
        request,
        "publishing/post_list.html",
        {
            "posts": posts,
            "selected_status": status,
            "status_choices": Post.Status.choices,
        },
    )


@staff_required
def post_create(request):
    if request.method == "POST":
        form = PostForm(request.POST, request.FILES)
        if form.is_valid():
            post = form.save()
            messages.success(request, _("Post saqlandi."))
            return redirect("publishing:post_edit", pk=post.pk)
    else:
        form = PostForm()

    context = {
        "form": form,
        "is_create": True,
        **_build_preview_context(),
    }
    return render(request, "publishing/post_form.html", context)


@staff_required
def post_edit(request, pk: int):
    post = get_object_or_404(Post.objects.select_related("rubric").prefetch_related("cities"), pk=pk)
    if request.method == "POST":
        form = PostForm(request.POST, request.FILES, instance=post)
        if form.is_valid():
            post = form.save()
            messages.success(request, _("Post yangilandi."))
            return redirect("publishing:post_edit", pk=post.pk)
    else:
        form = PostForm(instance=post)

    context = {
        "form": form,
        "post": post,
        "is_create": False,
        "rendered_message": post.render_telegram_message(),
        "hashtags": post.get_hashtags(),
        **_build_preview_context(),
    }
    return render(request, "publishing/post_form.html", context)


@staff_required
def post_generators(request):
    """Hub for automatically generating draft posts from catalog data."""
    return render(
        request,
        "publishing/post_generators.html",
        {
            "promo_form": PromoGeneratorForm(),
            "price_form": PriceGeneratorForm(),
            "basket_form": BasketGeneratorForm(),
            "new_store_form": NewStoreGeneratorForm(),
        },
    )


@staff_required
@require_POST
def generate_promo_post(request):
    form = PromoGeneratorForm(request.POST)
    if form.is_valid():
        post = generate_promo_draft(
            language=form.cleaned_data["language"],
            city=form.cleaned_data["city"],
            store=form.cleaned_data["store"],
        )
        messages.success(request, _("Chegirmalar bo'yicha qoralama post yaratildi."))
        return redirect("publishing:post_edit", pk=post.pk)
    messages.error(request, _("Post yaratishda xatolik yuz berdi."))
    return redirect("publishing:post_generators")


@staff_required
@require_POST
def generate_price_post(request):
    # Support both generator hub form and direct one-click button from Product detail page
    if "product" in request.POST:
        form = PriceGeneratorForm(request.POST)
        if form.is_valid():
            post = generate_price_draft(
                product=form.cleaned_data["product"],
                language=form.cleaned_data["language"],
                attach_chart=form.cleaned_data["attach_chart"],
            )
            messages.success(request, _("Narxlar bo'yicha qoralama post yaratildi."))
            return redirect("publishing:post_edit", pk=post.pk)
    messages.error(request, _("Mahsulotni tanlashda xatolik yuz berdi."))
    return redirect("publishing:post_generators")


@staff_required
@require_POST
def generate_basket_post(request):
    form = BasketGeneratorForm(request.POST)
    if form.is_valid():
        post = generate_basket_draft(
            basket=form.cleaned_data["basket"],
            language=form.cleaned_data["language"],
            city=form.cleaned_data["city"],
        )
        messages.success(request, _("Savat taqqoslash posti yaratildi."))
        return redirect("publishing:post_edit", pk=post.pk)
    messages.error(request, _("Savatni tanlashda xatolik yuz berdi."))
    return redirect("publishing:post_generators")


@staff_required
@require_POST
def generate_new_store_post(request):
    form = NewStoreGeneratorForm(request.POST)
    if form.is_valid():
        post = generate_new_store_draft(
            store=form.cleaned_data["store"],
            language=form.cleaned_data["language"],
        )
        messages.success(request, _("Yangi do'kon haqida qoralama post yaratildi."))
        return redirect("publishing:post_edit", pk=post.pk)
    messages.error(request, _("Do'konni tanlashda xatolik yuz berdi."))
    return redirect("publishing:post_generators")

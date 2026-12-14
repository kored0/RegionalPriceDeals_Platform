"""Publishing services: hashtags, Telegram validation, atomic claiming, and post generators."""
from datetime import timedelta
from html.parser import HTMLParser
import re

from django.core.exceptions import ValidationError
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import override

from catalog.models import Basket, City, Product, Store, normalize_hashtag
from catalog.services import (
    compare_basket,
    generate_price_chart_image,
    get_active_promotions,
    get_latest_prices_for_product,
)

from .models import Post, Rubric

TELEGRAM_TEXT_LIMIT = 4096
TELEGRAM_CAPTION_LIMIT = 1024

ALLOWED_TELEGRAM_TAGS = {
    "b",
    "strong",
    "i",
    "em",
    "u",
    "ins",
    "s",
    "strike",
    "del",
    "code",
    "pre",
    "a",
    "tg-spoiler",
    "blockquote",
}


class _TelegramHTMLValidator(HTMLParser):
    """Validate Telegram-supported HTML tags and count visible text characters."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.visible_chunks: list[str] = []
        self.errors: list[str] = []

    def handle_starttag(self, tag, attrs):
        tag_l = tag.lower()
        if tag_l not in ALLOWED_TELEGRAM_TAGS:
            self.errors.append(
                _("Telegram HTML da ruxsat etilmagan teg: <%(tag)s>.") % {"tag": tag}
            )
        self.stack.append(tag_l)

    def handle_endtag(self, tag):
        tag_l = tag.lower()
        if not self.stack:
            self.errors.append(
                _("Ochilmagan yopuvchi teg: </%(tag)s>.") % {"tag": tag}
            )
            return
        top = self.stack.pop()
        if top != tag_l:
            self.errors.append(
                _("Noto'g'ri yopilgan HTML teg: <%(open)s> va </%(close)s>.")
                % {"open": top, "close": tag}
            )

    def handle_data(self, data):
        self.visible_chunks.append(data)

    def validate_finished(self):
        if self.stack:
            unclosed = ", ".join(f"<{t}>" for t in self.stack)
            self.errors.append(_("Yopilmagan HTML teglar: %(tags)s") % {"tags": unclosed})
        if self.errors:
            raise ValidationError(self.errors)
        return len("".join(self.visible_chunks))


def build_hashtags(
    rubric: Rubric | None,
    cities: list[City] | tuple[City, ...] = (),
    extra_hashtags: str = "",
) -> list[str]:
    """Build ordered, deduplicated hashtags from rubric, selected cities, and extra tags."""
    ordered: list[str] = []
    seen: set[str] = set()

    def _add(raw: str):
        tag = normalize_hashtag(raw)
        if len(tag) > 1 and tag not in seen:
            seen.add(tag)
            ordered.append(tag)

    if rubric is not None and rubric.hashtag:
        _add(rubric.hashtag)

    for city in sorted(cities, key=lambda c: c.slug or c.name_uz.lower()):
        if city.hashtag:
            _add(city.hashtag)

    if extra_hashtags:
        tokens = re.split(r"[\s,;]+", extra_hashtags.strip())
        for token in tokens:
            if token:
                _add(token)

    return ordered


def format_telegram_post_text(text: str, hashtags: list[str]) -> str:
    """Combine post body and hashtags into final Telegram HTML payload."""
    body = (text or "").strip()
    if not hashtags:
        return body
    tags_line = " ".join(hashtags)
    if not body:
        return tags_line
    return f"{body}\n\n{tags_line}"


def validate_telegram_message(full_text: str, has_photo: bool) -> int:
    """Validate Telegram HTML tags and enforce 4096 (text) / 1024 (caption) char limits."""
    parser = _TelegramHTMLValidator()
    parser.feed(full_text or "")
    parser.close()
    visible_length = parser.validate_finished()

    if visible_length == 0:
        raise ValidationError(_("Post matni bo'sh bo'lishi mumkin emas."))

    limit = TELEGRAM_CAPTION_LIMIT if has_photo else TELEGRAM_TEXT_LIMIT
    if visible_length > limit:
        raise ValidationError(
            _("Telegram limiti oshib ketdi: %(count)d / %(limit)d belgi.")
            % {"count": visible_length, "limit": limit}
        )
    return visible_length


def select_due_posts(now=None):
    """Return scheduled posts whose publish time in UTC/Asia-Tashkent has arrived."""
    cutoff = now or timezone.now()
    return (
        Post.objects.filter(status=Post.Status.SCHEDULED, scheduled_at__lte=cutoff)
        .select_related("rubric")
        .order_by("scheduled_at", "id")
    )


def claim_post_for_publishing(post_id: int, now=None) -> Post | None:
    """Atomically transition a scheduled post to publishing so it is never sent twice."""
    claim_time = now or timezone.now()
    with transaction.atomic():
        updated = Post.objects.filter(
            pk=post_id,
            status=Post.Status.SCHEDULED,
            scheduled_at__lte=claim_time,
        ).update(
            status=Post.Status.PUBLISHING,
            claimed_at=claim_time,
            error_message="",
        )
        if updated != 1:
            return None
        return (
            Post.objects.select_related("rubric")
            .prefetch_related("cities")
            .get(pk=post_id)
        )


def recover_stale_publishing_posts(stale_seconds: int = 120) -> int:
    """Mark interrupted publishing jobs as failed instead of risking duplicate delivery."""
    cutoff = timezone.now() - timedelta(seconds=stale_seconds)
    return Post.objects.filter(
        status=Post.Status.PUBLISHING,
        claimed_at__lte=cutoff,
    ).update(
        status=Post.Status.FAILED,
        error_message=_(
            "Worker chop etish jarayonida to'xtab qoldi. Qayta rejalashtirishdan oldin kanalni tekshiring."
        ),
    )


def _format_som(value: int) -> str:
    return f"{int(value):,}".replace(",", " ")


def _render_generator_template(template_name: str, context: dict, language: str) -> str:
    with override(language):
        return render_to_string(template_name, context).strip()


def generate_promo_draft(
    language: str = "uz",
    city: City | None = None,
    store: Store | None = None,
) -> Post:
    """Create a draft promotion post from currently active promotions."""
    rubric = Rubric.objects.get(code="promotions")
    promos = get_active_promotions(city=city, store=store)[:12]

    rows = [
        {
            "product_name": p.product.get_name(language),
            "unit": p.product.get_unit_display(),
            "store_name": p.store.name,
            "city_name": p.store.city.get_name(language),
            "price": _format_som(p.price),
            "old_price": _format_som(p.old_price) if p.old_price else None,
            "discount": p.discount_percent,
            "promo_end": p.promo_end,
        }
        for p in promos
    ]

    scope_label = None
    if store is not None:
        scope_label = f"{store.name} ({store.city.get_name(language)})"
    elif city is not None:
        scope_label = city.get_name(language)

    text = _render_generator_template(
        "publishing/generators/promo_post.html",
        {"rows": rows, "scope_label": scope_label},
        language,
    )

    with transaction.atomic():
        post = Post.objects.create(
            rubric=rubric,
            language=language,
            text=text,
            status=Post.Status.DRAFT,
        )
        city_set = set()
        if store is not None:
            post.stores.add(store)
            city_set.add(store.city)
        elif city is not None:
            city_set.add(city)
        for p in promos:
            post.products.add(p.product)
            post.stores.add(p.store)
            city_set.add(p.store.city)
        if city_set:
            post.cities.add(*city_set)
    return post


def generate_price_draft(
    product: Product,
    language: str = "uz",
    attach_chart: bool = False,
) -> Post:
    """Create a draft price comparison post for a single product across stores."""
    rubric = Rubric.objects.get(code="prices")
    prices, cheapest = get_latest_prices_for_product(product, active_stores_only=True)

    # Keep caption within 1024 chars when attaching a matplotlib chart image.
    max_rows = 10 if attach_chart else 25
    selected_prices = prices[:max_rows]

    rows = [
        {
            "store_name": p.store.name,
            "city_name": p.store.city.get_name(language),
            "price": _format_som(p.price),
            "is_cheapest": cheapest is not None and p.price == cheapest,
            "is_promo": p.is_active_promo(),
        }
        for p in selected_prices
    ]

    text = _render_generator_template(
        "publishing/generators/price_post.html",
        {
            "product_name": product.get_name(language),
            "brand": product.brand,
            "unit": product.get_unit_display(),
            "rows": rows,
        },
        language,
    )

    with transaction.atomic():
        post = Post.objects.create(
            rubric=rubric,
            language=language,
            text=text,
            status=Post.Status.DRAFT,
        )
        if attach_chart:
            chart_result = generate_price_chart_image(product, language=language)
            if chart_result is not None:
                filename, content_file = chart_result
                post.photo.save(filename, content_file, save=True)
        post.products.add(product)
        stores = [p.store for p in selected_prices]
        if stores:
            post.stores.add(*stores)
            post.cities.add(*{s.city for s in stores})
    return post


def generate_basket_draft(
    basket: Basket,
    language: str = "uz",
    city: City | None = None,
) -> Post:
    """Create a draft basket comparison post ranking stores from cheapest to priciest."""
    rubric = Rubric.objects.get(code="price_comparison")
    comparisons = compare_basket(basket, city=city)
    complete_rows = [
        {
            "rank": comp.rank,
            "store_name": comp.store.name,
            "city_name": comp.store.city.get_name(language),
            "total_cost": _format_som(comp.total_cost),
        }
        for comp in comparisons
        if comp.is_complete and comp.total_cost is not None
    ]
    incomplete_rows = [
        {
            "store_name": comp.store.name,
            "available_count": comp.available_count,
            "total_items": comp.total_items,
            "total_cost": _format_som(comp.total_cost) if comp.total_cost is not None else "—",
        }
        for comp in comparisons
        if not comp.is_complete and comp.available_count > 0
    ]

    basket_items = [
        {
            "name": item.product.get_name(language),
            "quantity": item.quantity.normalize(),
            "unit": item.product.get_unit_display(),
        }
        for item in basket.items.select_related("product").order_by("product__name_uz")
    ]

    text = _render_generator_template(
        "publishing/generators/basket_post.html",
        {
            "basket_name": basket.get_name(language),
            "city_name": city.get_name(language) if city else None,
            "basket_items": basket_items,
            "complete_rows": complete_rows,
            "incomplete_rows": incomplete_rows,
        },
        language,
    )

    with transaction.atomic():
        post = Post.objects.create(
            rubric=rubric,
            language=language,
            text=text,
            status=Post.Status.DRAFT,
        )
        post.products.add(*[item.product for item in basket.items.all()])
        ranked_stores = [c.store for c in comparisons if c.available_count > 0]
        if ranked_stores:
            post.stores.add(*ranked_stores)
        if city is not None:
            post.cities.add(city)
        elif ranked_stores:
            post.cities.add(*{s.city for s in ranked_stores})
    return post


def generate_new_store_draft(store: Store, language: str = "uz") -> Post:
    """Create a draft news post announcing a new store opening."""
    rubric = Rubric.objects.get(code="news")
    text = _render_generator_template(
        "publishing/generators/new_store_post.html",
        {
            "store_name": store.name,
            "city_name": store.city.get_name(language),
            "address": store.address,
            "opening_date": store.opening_date,
            "maps_link": store.maps_link,
        },
        language,
    )

    with transaction.atomic():
        post = Post.objects.create(
            rubric=rubric,
            language=language,
            text=text,
            status=Post.Status.DRAFT,
        )
        post.stores.add(store)
        post.cities.add(store.city)
    return post

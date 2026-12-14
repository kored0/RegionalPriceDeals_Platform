"""Domain services for price lookups, basket comparison, and price charts."""
from dataclasses import dataclass
from decimal import Decimal
from io import BytesIO
import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
from django.core.files.base import ContentFile
from django.utils import timezone
from django.utils.translation import override

from .models import Basket, BasketItem, City, Price, Product, Store


@dataclass
class StoreBasketItemResult:
    item: BasketItem
    latest_price: Price | None
    line_total: int | None
    is_missing: bool


@dataclass
class StoreBasketComparison:
    store: Store
    item_rows: list[StoreBasketItemResult]
    missing_items: list[BasketItem]
    available_count: int
    total_items: int
    is_complete: bool
    total_cost: int | None
    rank: int | None = None


def get_latest_prices_map(
    product_ids: list[int],
    store_ids: list[int],
) -> dict[tuple[int, int], Price]:
    """Return latest Price record per (product_id, store_id) without overwriting history."""
    if not product_ids or not store_ids:
        return {}

    latest_map: dict[tuple[int, int], Price] = {}
    qs = (
        Price.objects.filter(product_id__in=product_ids, store_id__in=store_ids)
        .select_related("store", "store__city", "product")
        .order_by("product_id", "store_id", "-recorded_at", "-id")
    )
    for price_obj in qs.iterator(chunk_size=500):
        key = (price_obj.product_id, price_obj.store_id)
        if key not in latest_map:
            latest_map[key] = price_obj
    return latest_map


def get_latest_prices_for_product(
    product: Product,
    active_stores_only: bool = True,
    city: City | None = None,
) -> tuple[list[Price], int | None]:
    """Return latest price per store for a product, sorted cheapest first."""
    stores_qs = Store.objects.all()
    if active_stores_only:
        stores_qs = stores_qs.filter(is_active=True)
    if city is not None:
        stores_qs = stores_qs.filter(city=city)
    store_ids = list(stores_qs.values_list("id", flat=True))

    latest_map = get_latest_prices_map([product.id], store_ids)
    prices = sorted(
        latest_map.values(),
        key=lambda p: (p.price, p.store.name.lower()),
    )
    cheapest_price = prices[0].price if prices else None
    return prices, cheapest_price


def compare_basket(
    basket: Basket,
    city: City | None = None,
) -> list[StoreBasketComparison]:
    """Calculate basket cost per store from latest prices and rank cheapest first.

    Missing products at a store are explicitly flagged in ``missing_items`` and never
    silently counted as zero. Complete stores are ranked before incomplete stores.
    """
    items = list(
        basket.items.select_related("product", "product__category").order_by(
            "product__name_uz"
        )
    )
    stores_qs = Store.objects.filter(is_active=True).select_related("city")
    if city is not None:
        stores_qs = stores_qs.filter(city=city)
    stores = list(stores_qs.order_by("city__name_uz", "name"))

    if not stores:
        return []

    product_ids = [item.product_id for item in items]
    store_ids = [store.id for store in stores]
    latest_map = get_latest_prices_map(product_ids, store_ids)

    results: list[StoreBasketComparison] = []
    for store in stores:
        item_rows: list[StoreBasketItemResult] = []
        missing_items: list[BasketItem] = []
        total_decimal = Decimal("0")
        available_count = 0

        for item in items:
            latest_price = latest_map.get((item.product_id, store.id))
            if latest_price is None:
                missing_items.append(item)
                item_rows.append(
                    StoreBasketItemResult(
                        item=item,
                        latest_price=None,
                        line_total=None,
                        is_missing=True,
                    )
                )
            else:
                line_decimal = Decimal(latest_price.price) * item.quantity
                line_total = int(round(line_decimal))
                total_decimal += line_decimal
                available_count += 1
                item_rows.append(
                    StoreBasketItemResult(
                        item=item,
                        latest_price=latest_price,
                        line_total=line_total,
                        is_missing=False,
                    )
                )

        total_items = len(items)
        is_complete = total_items > 0 and len(missing_items) == 0
        total_cost = int(round(total_decimal)) if available_count > 0 else None

        results.append(
            StoreBasketComparison(
                store=store,
                item_rows=item_rows,
                missing_items=missing_items,
                available_count=available_count,
                total_items=total_items,
                is_complete=is_complete,
                total_cost=total_cost,
            )
        )

    results.sort(
        key=lambda r: (
            0 if r.is_complete else (1 if r.available_count > 0 else 2),
            -r.available_count,
            r.total_cost if r.total_cost is not None else 10**12,
            r.store.name.lower(),
        )
    )

    rank = 1
    for res in results:
        if res.is_complete:
            res.rank = rank
            rank += 1

    return results


def get_active_promotions(city: City | None = None, store: Store | None = None) -> list[Price]:
    """Return latest prices that are currently active promotions."""
    stores_qs = Store.objects.filter(is_active=True)
    if city is not None:
        stores_qs = stores_qs.filter(city=city)
    if store is not None:
        stores_qs = stores_qs.filter(pk=store.pk)

    store_ids = list(stores_qs.values_list("id", flat=True))
    product_ids = list(Product.objects.values_list("id", flat=True))
    latest_map = get_latest_prices_map(product_ids, store_ids)

    today = timezone.localdate()
    promos = [p for p in latest_map.values() if p.is_active_promo(on_date=today)]
    promos.sort(key=lambda p: (-(p.discount_percent or 0), p.price, p.product.name_uz.lower()))
    return promos


CHART_PALETTE = [
    "#2563eb",
    "#16a34a",
    "#dc2626",
    "#d97706",
    "#7c3aed",
    "#0891b2",
    "#db2777",
    "#4f46e5",
]


def build_product_price_chart_data(product: Product) -> dict:
    """Build Chart.js labels and per-store price datasets for a product."""
    history = list(
        product.prices.select_related("store", "store__city").order_by("recorded_at", "id")
    )
    if not history:
        return {"labels": [], "datasets": []}

    timestamps: list[str] = []
    seen_ts: set[str] = set()
    store_points: dict[int, dict[str, int]] = {}
    store_labels: dict[int, str] = {}

    for entry in history:
        local_dt = timezone.localtime(entry.recorded_at)
        ts_label = local_dt.strftime("%Y-%m-%d %H:%M")
        if ts_label not in seen_ts:
            seen_ts.add(ts_label)
            timestamps.append(ts_label)
        store_labels[entry.store_id] = f"{entry.store.name} ({entry.store.city.get_name()})"
        store_points.setdefault(entry.store_id, {})[ts_label] = entry.price

    datasets = []
    for idx, (store_id, label) in enumerate(store_labels.items()):
        color = CHART_PALETTE[idx % len(CHART_PALETTE)]
        points_map = store_points[store_id]
        datasets.append(
            {
                "label": label,
                "data": [points_map.get(ts) for ts in timestamps],
                "borderColor": color,
                "backgroundColor": color,
                "spanGaps": True,
                "tension": 0.2,
                "pointRadius": 4,
            }
        )

    return {"labels": timestamps, "datasets": datasets}


def generate_price_chart_image(
    product: Product,
    language: str = "uz",
) -> tuple[str, ContentFile] | None:
    """Render a matplotlib PNG price-history chart for attaching to Telegram posts."""
    history = list(
        product.prices.select_related("store", "store__city").order_by("recorded_at", "id")
    )
    if not history:
        return None

    by_store: dict[str, tuple[list, list[int]]] = {}
    for entry in history:
        store_key = f"{entry.store.name} ({entry.store.city.get_name(language)})"
        dates, values = by_store.setdefault(store_key, ([], []))
        dates.append(timezone.localtime(entry.recorded_at))
        values.append(entry.price)

    with override(language):
        product_name = product.get_name(language)
        if language.startswith("ru"):
            title = f"{product_name} — динамика цен"
            ylabel = "Цена (сум)"
            xlabel = "Дата"
        else:
            title = f"{product_name} — narxlar dinamikasi"
            ylabel = "Narx (so'm)"
            xlabel = "Sana"

    fig, ax = plt.subplots(figsize=(9, 4.8), dpi=150)
    fig.patch.set_facecolor("#ffffff")
    ax.set_facecolor("#f8fafc")

    for idx, (store_label, (dates, values)) in enumerate(by_store.items()):
        color = CHART_PALETTE[idx % len(CHART_PALETTE)]
        ax.plot(
            dates,
            values,
            marker="o",
            linewidth=2.2,
            markersize=5,
            label=store_label,
            color=color,
        )

    ax.set_title(title, fontsize=13, fontweight="bold", pad=12, color="#0f172a")
    ax.set_ylabel(ylabel, fontsize=10, color="#334155")
    ax.set_xlabel(xlabel, fontsize=10, color="#334155")
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda x, _: f"{int(x):,}".replace(",", " ")))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d.%m"))
    fig.autofmt_xdate(rotation=25)
    ax.grid(True, linestyle="--", alpha=0.5, color="#cbd5e1")
    ax.legend(loc="upper left", fontsize=8.5, frameon=True, facecolor="#ffffff", framealpha=0.9)

    plt.tight_layout()
    buf = BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)

    filename = f"price_chart_{product.id}_{timezone.now().strftime('%Y%m%d%H%M%S')}.png"
    return filename, ContentFile(buf.read(), name=filename)

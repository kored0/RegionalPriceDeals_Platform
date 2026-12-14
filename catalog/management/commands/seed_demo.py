"""Management command to populate realistic Fergana Valley demo data."""
from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from catalog.models import Basket, BasketItem, Category, City, Price, Product, Store
from publishing.models import Post, Rubric


RUBRICS_DATA = [
    ("promotions", "Chegirmalar", "Скидки и акции", "#chegirma", 1),
    ("prices", "Narxlar", "Цены", "#narxlar", 2),
    ("price_comparison", "Narxlarni taqqoslash", "Сравнение цен", "#arzon_savat", 3),
    ("product_review", "Mahsulot sharhi", "Обзор товара", "#obzor", 4),
    ("life_hacks", "Foydali maslahatlar", "Лайфхаки", "#maslahat", 5),
    ("news", "Yangiliklar / Yangi do'konlar", "Новости / Новые магазины", "#yangilik", 6),
]

CITIES_DATA = [
    ("Qo'qon", "Коканд", "qoqon", "#qoqon"),
    ("Farg'ona", "Фергана", "fargona", "#fargona"),
    ("Andijon", "Андижан", "andijon", "#andijon"),
    ("Namangan", "Наманган", "namangan", "#namangan"),
]

STORES_DATA = [
    ("Korzinka Qo'qon", "qoqon", "Turon ko'chasi 45", False, True),
    ("Havas Qo'qon", "qoqon", "Navoiy shoh ko'chasi 12", False, True),
    ("Baraka Market Qo'qon", "qoqon", "Shohruxobod ko'chasi 88", True, True),
    ("Korzinka Farg'ona", "fargona", "Al-Farg'oniy ko'chasi 30", False, True),
    ("Makro Farg'ona", "fargona", "Mustaqillik ko'chasi 14", False, True),
    ("Havas Andijon", "andijon", "Bobur shoh ko'chasi 71", False, True),
    ("Andijon Mega Savdo", "andijon", "O'zbekiston ko'chasi 105", True, True),
    ("Korzinka Namangan", "namangan", "Chorsu maydoni 5", False, True),
    ("Namangan Fresh", "namangan", "Lola ko'chasi 19", False, True),
]

CATEGORIES_DATA = [
    ("Oziq-ovqat", "Продукты питания", "oziq-ovqat"),
    ("Sut mahsulotlari", "Молочные продукты", "sut-mahsulotlari"),
    ("Go'sht va tuxum", "Мясо и яйца", "gosht-va-tuxum"),
    ("Ichimliklar", "Напитки", "ichimliklar"),
    ("Xo'jalik mollari", "Хозяйственные товары", "xojalik-mollari"),
]

PRODUCTS_DATA = [
    ("Shakar", "Сахар", "oziq-ovqat", Product.Unit.KG, "", 13500),
    ("Kungaboqar yog'i 5L", "Подсолнечное масло 5л", "oziq-ovqat", Product.Unit.LITRE, "Oila Tanlovi", 82000),
    ("Lazer guruch", "Рис Лазер", "oziq-ovqat", Product.Unit.KG, "Xorazm", 24000),
    ("Un 1-nav", "Мука 1-сорт", "oziq-ovqat", Product.Unit.KG, "Qozog'iston", 7500),
    ("Makaron spagetti", "Макароны спагетти", "oziq-ovqat", Product.Unit.PACK, "Makfa", 11500),
    ("Grechka", "Гречка", "oziq-ovqat", Product.Unit.KG, "Altyn", 14500),
    ("Tuz osh tuzi", "Соль пищевая", "oziq-ovqat", Product.Unit.KG, "Buxoro", 3000),
    ("Qora choy", "Чёрный чай", "ichimliklar", Product.Unit.PACK, "Beta Tea", 18000),
    ("Ko'k choy", "Зелёный чай", "ichimliklar", Product.Unit.PACK, "Ahmad", 19500),
    ("Sut 2.5%", "Молоко 2.5%", "sut-mahsulotlari", Product.Unit.LITRE, "Musaffo", 12500),
    ("Qatiq 1L", "Кефир 1л", "sut-mahsulotlari", Product.Unit.LITRE, "Pure Milky", 11000),
    ("Sariyog' 200g", "Сливочное масло 200г", "sut-mahsulotlari", Product.Unit.PACK, "President", 28000),
    ("Tvorog 9%", "Творог 9%", "sut-mahsulotlari", Product.Unit.PACK, "Kamilka", 16000),
    ("Pishloq Golland", "Сыр Голландский", "sut-mahsulotlari", Product.Unit.KG, "Lactel", 98000),
    ("Smetana 20%", "Сметана 20%", "sut-mahsulotlari", Product.Unit.PACK, "Sutli", 13000),
    ("Tovuq tuxumi", "Яйцо куриное", "gosht-va-tuxum", Product.Unit.PIECE, "Farg'ona", 1400),
    ("Mol go'shti lahm", "Говядина мякоть", "gosht-va-tuxum", Product.Unit.KG, "", 96000),
    ("Tovuq filesi", "Куриное филе", "gosht-va-tuxum", Product.Unit.KG, "Saxovat", 46000),
    ("Qo'y go'shti", "Баранина", "gosht-va-tuxum", Product.Unit.KG, "", 102000),
    ("Kolbasa doktor", "Колбаса докторская", "gosht-va-tuxum", Product.Unit.KG, "Rozmetov", 64000),
    ("Gazsiz suv 1.5L", "Вода без газа 1.5л", "ichimliklar", Product.Unit.LITRE, "Hydrolife", 4000),
    ("Olma sharbati 1L", "Яблочный сок 1л", "ichimliklar", Product.Unit.LITRE, "Dena", 13500),
    ("Coca-Cola 1.5L", "Coca-Cola 1.5л", "ichimliklar", Product.Unit.LITRE, "Coca-Cola", 14000),
    ("Kofe eruvchan", "Кофе растворимый", "ichimliklar", Product.Unit.PACK, "Nescafe", 32000),
    ("Kir yuvish kukuni 3kg", "Стиральный порошок 3кг", "xojalik-mollari", Product.Unit.PACK, "Ariel", 78000),
    ("Idish yuvish geli", "Гель для посуды", "xojalik-mollari", Product.Unit.LITRE, "Fairy", 21000),
    ("Ho'l salfetka", "Влажные салфетки", "xojalik-mollari", Product.Unit.PACK, "Sleepy", 11000),
    ("Tish pastasi", "Зубная паста", "xojalik-mollari", Product.Unit.PACK, "Colgate", 18500),
    ("Sovun qo'l uchun", "Мыло туалетное", "xojalik-mollari", Product.Unit.PIECE, "Dove", 13500),
    ("Tualet qog'ozi 4 dona", "Туалетная бумага 4 шт", "xojalik-mollari", Product.Unit.PACK, "Zewa", 22000),
    ("Qizil olma", "Яблоки красные", "oziq-ovqat", Product.Unit.KG, "Quva", 11000),
    ("Kartoshka", "Картофель", "oziq-ovqat", Product.Unit.KG, "", 5500),
]


class Command(BaseCommand):
    help = "Seed realistic Fergana Valley demo data for cities, stores, products, prices, baskets, and rubrics."

    @transaction.atomic
    def handle(self, *args, **options):
        for code, name_uz, name_ru, hashtag, sort_order in RUBRICS_DATA:
            Rubric.objects.update_or_create(
                code=code,
                defaults={
                    "name_uz": name_uz,
                    "name_ru": name_ru,
                    "hashtag": hashtag,
                    "sort_order": sort_order,
                },
            )

        cities = {}
        for name_uz, name_ru, slug, hashtag in CITIES_DATA:
            city, _ = City.objects.update_or_create(
                slug=slug,
                defaults={"name_uz": name_uz, "name_ru": name_ru, "hashtag": hashtag},
            )
            cities[slug] = city

        stores = []
        for idx, (name, city_slug, address, is_new, is_active) in enumerate(STORES_DATA):
            store, _ = Store.objects.update_or_create(
                name=name,
                city=cities[city_slug],
                defaults={
                    "address": address,
                    "is_new": is_new,
                    "is_active": is_active,
                    "opening_date": timezone.localdate() - timedelta(days=10 if is_new else 365 + idx * 30),
                },
            )
            stores.append(store)

        categories = {}
        for name_uz, name_ru, slug in CATEGORIES_DATA:
            cat, _ = Category.objects.update_or_create(
                slug=slug,
                defaults={"name_uz": name_uz, "name_ru": name_ru},
            )
            categories[slug] = cat

        products = []
        base_prices = {}
        for name_uz, name_ru, cat_slug, unit, brand, base_price in PRODUCTS_DATA:
            product, _ = Product.objects.update_or_create(
                name_uz=name_uz,
                brand=brand,
                defaults={
                    "name_ru": name_ru,
                    "category": categories[cat_slug],
                    "unit": unit,
                    "description": f"{name_uz} ({unit})",
                },
            )
            products.append(product)
            base_prices[product.pk] = base_price

        # Seed multi-week price history if not already populated
        if Price.objects.count() < 100:
            now = timezone.now()
            today = timezone.localdate()
            price_rows = []
            # 5 weekly snapshots over 4 weeks
            for week_idx in range(5):
                recorded_at = now - timedelta(days=(4 - week_idx) * 7)
                for p_idx, product in enumerate(products):
                    base = base_prices[product.pk]
                    for s_idx, store in enumerate(stores):
                        # Leave a couple of non-essential items missing at store 2 & 6 to demonstrate missing handling
                        if s_idx in (2, 6) and p_idx in (2, 4, 14):
                            continue
                        # Deterministic store & week variation
                        factor = 1 + (((s_idx * 3 + p_idx + week_idx) % 7) - 3) * 0.025
                        raw_price = int(round(base * factor / 100.0) * 100)
                        raw_price = max(500, raw_price)

                        is_promo = week_idx == 4 and (p_idx + s_idx) % 9 == 0
                        old_price = int(round(raw_price * 1.18 / 100.0) * 100) if is_promo else None
                        price_rows.append(
                            Price(
                                product=product,
                                store=store,
                                price=raw_price,
                                recorded_at=recorded_at,
                                is_promo=is_promo,
                                old_price=old_price,
                                promo_start=today - timedelta(days=1) if is_promo else None,
                                promo_end=today + timedelta(days=6) if is_promo else None,
                            )
                        )
            Price.objects.bulk_create(price_rows)

        # Seed baskets
        weekly_basket, _ = Basket.objects.update_or_create(
            name_uz="Haftalik savat",
            defaults={
                "name_ru": "Недельная корзина",
                "description": "Kundalik oilaviy xaridlar uchun asosiy savat",
            },
        )
        weekly_items = [
            (products[0], Decimal("1.00")),  # Shakar 1 kg
            (products[1], Decimal("1.00")),  # Kungaboqar yog'i 5L (1 dona)
            (products[2], Decimal("1.00")),  # Lazer guruch 1 kg
            (products[9], Decimal("2.00")),  # Sut 2 L
            (products[15], Decimal("10.00")),  # Tovuq tuxumi 10 dona
            (products[31], Decimal("2.00")),  # Kartoshka 2 kg
        ]
        for prod, qty in weekly_items:
            BasketItem.objects.update_or_create(
                basket=weekly_basket,
                product=prod,
                defaults={"quantity": qty},
            )

        breakfast_basket, _ = Basket.objects.update_or_create(
            name_uz="Nonushta savati",
            defaults={
                "name_ru": "Корзина для завтрака",
                "description": "Ertalabki nonushta uchun mahsulotlar",
            },
        )
        for prod, qty in [
            (products[9], Decimal("1.00")),
            (products[11], Decimal("1.00")),
            (products[15], Decimal("10.00")),
            (products[7], Decimal("1.00")),
        ]:
            BasketItem.objects.update_or_create(
                basket=breakfast_basket,
                product=prod,
                defaults={"quantity": qty},
            )

        # Seed initial sample draft post if none exists
        if not Post.objects.exists():
            promo_rubric = Rubric.objects.get(code="promotions")
            sample_post = Post.objects.create(
                rubric=promo_rubric,
                language="uz",
                text="<b>Farg'ona vodiysi do'konlarida haftalik chegirmalar!</b>\n\nEng arzon narxlarni kanalimizda kuzatib boring.",
                extra_hashtags="#foydali #vodiy",
                status=Post.Status.DRAFT,
                comments_enabled=True,
            )
            sample_post.cities.add(cities["qoqon"], cities["fargona"])

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {City.objects.count()} cities, {Store.objects.count()} stores, "
                f"{Category.objects.count()} categories, {Product.objects.count()} products, "
                f"{Price.objects.count()} price records, {Basket.objects.count()} baskets."
            )
        )

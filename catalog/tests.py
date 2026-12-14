"""Automated tests for catalog models, basket comparison, charts, and operator views."""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Basket, BasketItem, Category, City, Price, Product, Store
from .services import (
    build_product_price_chart_data,
    compare_basket,
    generate_price_chart_image,
    get_latest_prices_for_product,
)

User = get_user_model()


class CatalogServicesTests(TestCase):
    def setUp(self):
        self.qoqon = City.objects.create(name_uz="Qo'qon", name_ru="Коканд", hashtag="#qoqon")
        self.fargona = City.objects.create(name_uz="Farg'ona", name_ru="Фергана", hashtag="#fargona")

        self.store_a = Store.objects.create(name="Store A", city=self.qoqon, address="Street 1")
        self.store_b = Store.objects.create(name="Store B", city=self.qoqon, address="Street 2")
        self.store_c = Store.objects.create(name="Store C", city=self.fargona, address="Street 3")

        self.cat = Category.objects.create(name_uz="Oziq-ovqat", name_ru="Продукты")
        self.sugar = Product.objects.create(
            name_uz="Shakar", name_ru="Сахар", category=self.cat, unit=Product.Unit.KG
        )
        self.oil = Product.objects.create(
            name_uz="Yog'", name_ru="Масло", category=self.cat, unit=Product.Unit.LITRE
        )

    def test_price_history_is_append_only_and_latest_is_selected(self):
        now = timezone.now()
        Price.objects.create(
            product=self.sugar,
            store=self.store_a,
            price=14000,
            recorded_at=now - timedelta(days=7),
        )
        Price.objects.create(
            product=self.sugar,
            store=self.store_a,
            price=12500,
            recorded_at=now,
        )
        Price.objects.create(
            product=self.sugar,
            store=self.store_b,
            price=13000,
            recorded_at=now,
        )

        self.assertEqual(Price.objects.filter(product=self.sugar, store=self.store_a).count(), 2)
        latest, cheapest = get_latest_prices_for_product(self.sugar)
        self.assertEqual(len(latest), 2)
        self.assertEqual(cheapest, 12500)
        self.assertEqual(latest[0].store, self.store_a)
        self.assertEqual(latest[0].price, 12500)

    def test_price_promo_validation(self):
        invalid = Price(
            product=self.sugar,
            store=self.store_a,
            price=12000,
            is_promo=True,
            old_price=10000,
        )
        with self.assertRaises(ValidationError):
            invalid.full_clean()

    def test_basket_comparison_ranks_cheapest_and_flags_missing(self):
        now = timezone.now()
        # Store A: Shakar 12000, Yog' 20000 -> 1*12000 + 2*20000 = 52000 (complete)
        Price.objects.create(product=self.sugar, store=self.store_a, price=12000, recorded_at=now)
        Price.objects.create(product=self.oil, store=self.store_a, price=20000, recorded_at=now)

        # Store B: Shakar 10000, Yog' MISSING -> incomplete, must NOT beat Store A
        Price.objects.create(product=self.sugar, store=self.store_b, price=10000, recorded_at=now)

        # Store C (Farg'ona): Shakar 11000, Yog' 18000 -> 47000 (cheapest overall)
        Price.objects.create(product=self.sugar, store=self.store_c, price=11000, recorded_at=now)
        Price.objects.create(product=self.oil, store=self.store_c, price=18000, recorded_at=now)

        basket = Basket.objects.create(name_uz="Haftalik savat")
        BasketItem.objects.create(basket=basket, product=self.sugar, quantity=Decimal("1.00"))
        BasketItem.objects.create(basket=basket, product=self.oil, quantity=Decimal("2.00"))

        all_results = compare_basket(basket)
        self.assertEqual(len(all_results), 3)
        self.assertEqual(all_results[0].store, self.store_c)
        self.assertEqual(all_results[0].rank, 1)
        self.assertEqual(all_results[0].total_cost, 47000)
        self.assertTrue(all_results[0].is_complete)

        self.assertEqual(all_results[1].store, self.store_a)
        self.assertEqual(all_results[1].rank, 2)
        self.assertEqual(all_results[1].total_cost, 52000)

        self.assertEqual(all_results[2].store, self.store_b)
        self.assertIsNone(all_results[2].rank)
        self.assertFalse(all_results[2].is_complete)
        self.assertEqual(len(all_results[2].missing_items), 1)
        self.assertEqual(all_results[2].missing_items[0].product, self.oil)
        self.assertEqual(all_results[2].total_cost, 10000)

        # City filter restricts to Qo'qon stores
        qoqon_results = compare_basket(basket, city=self.qoqon)
        self.assertEqual([r.store for r in qoqon_results], [self.store_a, self.store_b])

    def test_price_chart_data_and_matplotlib_png(self):
        self.assertIsNone(generate_price_chart_image(self.sugar))

        now = timezone.now()
        Price.objects.create(product=self.sugar, store=self.store_a, price=13000, recorded_at=now - timedelta(days=7))
        Price.objects.create(product=self.sugar, store=self.store_a, price=12500, recorded_at=now)

        chart_data = build_product_price_chart_data(self.sugar)
        self.assertEqual(len(chart_data["labels"]), 2)
        self.assertEqual(len(chart_data["datasets"]), 1)

        chart_file = generate_price_chart_image(self.sugar, language="ru")
        self.assertIsNotNone(chart_file)
        filename, content = chart_file
        self.assertTrue(filename.endswith(".png"))
        raw = content.read()
        self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"))


class CatalogViewsTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user(
            username="operator", password="secret123", is_staff=True
        )
        self.regular = User.objects.create_user(
            username="viewer", password="secret123", is_staff=False
        )
        self.city = City.objects.create(name_uz="Qo'qon", hashtag="#qoqon")
        self.store = Store.objects.create(name="Korzinka", city=self.city, address="Turon 1")
        self.cat = Category.objects.create(name_uz="Sut mahsulotlari")
        self.product = Product.objects.create(
            name_uz="Sut", category=self.cat, unit=Product.Unit.LITRE
        )

    def test_staff_access_control(self):
        resp = self.client.get(reverse("catalog:dashboard"))
        self.assertEqual(resp.status_code, 302)

        self.client.force_login(self.regular)
        resp = self.client.get(reverse("catalog:dashboard"))
        self.assertEqual(resp.status_code, 302)

        self.client.force_login(self.staff)
        resp = self.client.get(reverse("catalog:dashboard"))
        self.assertEqual(resp.status_code, 200)

    def test_fast_price_entry_creates_record_and_redirects_with_store(self):
        self.client.force_login(self.staff)
        resp = self.client.post(
            reverse("catalog:price_entry"),
            {
                "store": self.store.pk,
                "product": self.product.pk,
                "price": 12000,
                "save_and_add": "1",
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.assertIn(f"store={self.store.pk}", resp.url)
        self.assertEqual(Price.objects.count(), 1)

    def test_all_catalog_pages_render_for_staff(self):
        self.client.force_login(self.staff)
        Price.objects.create(product=self.product, store=self.store, price=11500)
        basket = Basket.objects.create(name_uz="Test savat")
        BasketItem.objects.create(basket=basket, product=self.product, quantity=Decimal("1.00"))

        urls = [
            reverse("catalog:dashboard"),
            reverse("catalog:product_list"),
            reverse("catalog:product_create"),
            reverse("catalog:product_detail", args=[self.product.pk]),
            reverse("catalog:product_edit", args=[self.product.pk]),
            reverse("catalog:store_list"),
            reverse("catalog:store_create"),
            reverse("catalog:store_edit", args=[self.store.pk]),
            reverse("catalog:price_entry"),
            reverse("catalog:basket_list"),
            reverse("catalog:basket_create"),
            reverse("catalog:basket_edit", args=[basket.pk]),
            reverse("catalog:basket_compare", args=[basket.pk]),
        ]
        for url in urls:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, f"Failed GET {url}")

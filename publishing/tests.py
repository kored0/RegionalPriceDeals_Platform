"""Automated tests for hashtag building, validation, scheduling, duplicate prevention, and worker."""
import asyncio
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from catalog.models import Basket, BasketItem, Category, City, Price, Product, Store

from .forms import PostForm
from .management.commands.run_worker import (
    handle_discussion_auto_forward,
    publish_single_post,
    run_scheduler_tick,
)
from .models import Post, Rubric
from .services import (
    TELEGRAM_CAPTION_LIMIT,
    TELEGRAM_TEXT_LIMIT,
    build_hashtags,
    claim_post_for_publishing,
    generate_basket_draft,
    generate_new_store_draft,
    generate_price_draft,
    generate_promo_draft,
    recover_stale_publishing_posts,
    select_due_posts,
    validate_telegram_message,
)

User = get_user_model()


class PublishingLogicTests(TestCase):
    def setUp(self):
        self.rubric_promo = Rubric.objects.get(code="promotions")
        self.rubric_prices = Rubric.objects.get(code="prices")
        self.qoqon = City.objects.create(name_uz="Qo'qon", name_ru="Коканд", hashtag="Qoqon")
        self.fargona = City.objects.create(name_uz="Farg'ona", name_ru="Фергана", hashtag="#fargona")

    def test_build_hashtags_order_normalization_and_deduplication(self):
        tags = build_hashtags(
            self.rubric_promo,
            [self.qoqon, self.fargona],
            extra_hashtags="chegirma, #foydali #QOQON savdo",
        )
        self.assertEqual(
            tags,
            ["#chegirma", "#fargona", "#qoqon", "#foydali", "#savdo"],
        )

    def test_telegram_length_and_html_validation(self):
        # Within text limit
        self.assertEqual(validate_telegram_message("<b>Salom</b> dunyo", has_photo=False), 11)

        # Exceeds text limit (4096)
        with self.assertRaises(ValidationError):
            validate_telegram_message("a" * (TELEGRAM_TEXT_LIMIT + 1), has_photo=False)

        # Exceeds photo caption limit (1024)
        with self.assertRaises(ValidationError):
            validate_telegram_message("a" * (TELEGRAM_CAPTION_LIMIT + 1), has_photo=True)

        # Unsupported tag
        with self.assertRaises(ValidationError):
            validate_telegram_message("<script>alert(1)</script>", has_photo=False)

        # Unclosed tag
        with self.assertRaises(ValidationError):
            validate_telegram_message("<b>Unclosed", has_photo=False)

    def test_post_form_enforces_caption_limit_with_photo_and_schedule_time(self):
        tiny_png = (
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
            b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc```\x00\x00"
            b"\x00\x04\x00\x01\xf6\x178U\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        form = PostForm(
            data={
                "rubric": self.rubric_prices.pk,
                "language": "uz",
                "text": "x" * 1020,  # + "#narxlar" pushes total > 1024
                "status": Post.Status.SCHEDULED,
                "comments_enabled": True,
            },
            files={
                "photo": SimpleUploadedFile("test.png", tiny_png, content_type="image/png"),
            },
        )
        self.assertFalse(form.is_valid())
        self.assertIn("text", form.errors)
        self.assertIn("scheduled_at", form.errors)

    def test_select_due_posts_and_atomic_claim_prevent_duplicates(self):
        now = timezone.now()
        due_post = Post.objects.create(
            rubric=self.rubric_promo,
            text="Due post",
            status=Post.Status.SCHEDULED,
            scheduled_at=now - timedelta(minutes=2),
        )
        Post.objects.create(
            rubric=self.rubric_promo,
            text="Future post",
            status=Post.Status.SCHEDULED,
            scheduled_at=now + timedelta(minutes=10),
        )
        Post.objects.create(
            rubric=self.rubric_promo,
            text="Draft post",
            status=Post.Status.DRAFT,
            scheduled_at=now - timedelta(minutes=5),
        )

        due = list(select_due_posts(now=now))
        self.assertEqual([p.pk for p in due], [due_post.pk])

        # First atomic claim succeeds
        claimed = claim_post_for_publishing(due_post.pk, now=now)
        self.assertIsNotNone(claimed)
        self.assertEqual(claimed.status, Post.Status.PUBLISHING)

        # Second claim on same post returns None (duplicate prevented)
        second_claim = claim_post_for_publishing(due_post.pk, now=now)
        self.assertIsNone(second_claim)

        # No longer returned by select_due_posts
        self.assertEqual(list(select_due_posts(now=now)), [])

    def test_stale_publishing_recovery_marks_failed(self):
        stale_post = Post.objects.create(
            rubric=self.rubric_promo,
            text="Interrupted post",
            status=Post.Status.PUBLISHING,
            claimed_at=timezone.now() - timedelta(minutes=10),
        )
        count = recover_stale_publishing_posts(stale_seconds=120)
        self.assertEqual(count, 1)
        stale_post.refresh_from_db()
        self.assertEqual(stale_post.status, Post.Status.FAILED)
        self.assertTrue(stale_post.error_message)


class PostGeneratorAndI18nTests(TestCase):
    def setUp(self):
        self.city = City.objects.create(name_uz="Qo'qon", name_ru="Коканд", hashtag="#qoqon")
        self.store = Store.objects.create(
            name="Super <Market> & Co",
            city=self.city,
            address="Navoiy 10",
            is_new=True,
        )
        self.cat = Category.objects.create(name_uz="Oziq-ovqat", name_ru="Продукты")
        self.product = Product.objects.create(
            name_uz="M&M's <Choco>",
            name_ru="M&M's <Шоколад>",
            category=self.cat,
            unit=Product.Unit.PACK,
        )
        now = timezone.now()
        today = timezone.localdate()
        Price.objects.create(
            product=self.product,
            store=self.store,
            price=12000,
            recorded_at=now - timedelta(days=5),
        )
        Price.objects.create(
            product=self.product,
            store=self.store,
            price=9500,
            recorded_at=now,
            is_promo=True,
            old_price=12000,
            promo_start=today - timedelta(days=1),
            promo_end=today + timedelta(days=3),
        )
        self.basket = Basket.objects.create(name_uz="Haftalik savat", name_ru="Недельная корзина")
        BasketItem.objects.create(basket=self.basket, product=self.product, quantity=Decimal("2.00"))

    def test_generators_escape_html_and_support_russian_and_chart_image(self):
        promo_uz = generate_promo_draft(language="uz", city=self.city)
        self.assertIn("M&amp;M&#x27;s &lt;Choco&gt;", promo_uz.text)
        self.assertIn("Super &lt;Market&gt; &amp; Co", promo_uz.text)
        self.assertEqual(promo_uz.status, Post.Status.DRAFT)

        price_ru = generate_price_draft(self.product, language="ru", attach_chart=True)
        self.assertEqual(price_ru.language, "ru")
        self.assertTrue(bool(price_ru.photo))
        self.assertIn("цены в магазинах", price_ru.text)
        self.assertIn("сум", price_ru.text)
        # Must remain valid within photo caption limit (1024)
        price_ru.full_clean()

        basket_ru = generate_basket_draft(self.basket, language="ru", city=self.city)
        self.assertIn("Где в Коканд дешевле", basket_ru.text)

        new_store_ru = generate_new_store_draft(self.store, language="ru")
        self.assertIn("открылся новый магазин", new_store_ru.text)

        # Clean up generated test chart file
        if price_ru.photo:
            price_ru.photo.delete(save=False)

    def test_russian_ui_translation_renders(self):
        staff = User.objects.create_user(username="staff", password="pw", is_staff=True)
        self.client.force_login(staff)
        self.client.post(reverse("set_language"), {"language": "ru"})
        resp = self.client.get(reverse("catalog:dashboard"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Панель оператора")

    def test_publishing_pages_and_generator_endpoints(self):
        staff = User.objects.create_user(username="staff2", password="pw", is_staff=True)
        self.client.force_login(staff)
        post = Post.objects.create(
            rubric=Rubric.objects.get(code="promotions"),
            text="<b>Demo</b>",
        )
        for url in [
            reverse("publishing:post_list"),
            reverse("publishing:post_create"),
            reverse("publishing:post_edit", args=[post.pk]),
            reverse("publishing:post_generators"),
        ]:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, f"Failed GET {url}")

        resp = self.client.post(
            reverse("publishing:generate_price"),
            {"product": self.product.pk, "language": "uz", "attach_chart": "on"},
        )
        self.assertEqual(resp.status_code, 302)
        created_post = Post.objects.order_by("-id").first()
        self.assertTrue(bool(created_post.photo))
        created_post.photo.delete(save=False)


class WorkerAsyncTests(TransactionTestCase):
    def setUp(self):
        self.rubric, _ = Rubric.objects.get_or_create(
            code="news",
            defaults={"name_uz": "Yangiliklar", "name_ru": "Новости", "hashtag": "#yangilik"},
        )

    def test_worker_publishes_once_handles_failure_and_deletes_disabled_comments(self):
        now = timezone.now()
        post_comments_off = Post.objects.create(
            rubric=self.rubric,
            text="<b>No comments post</b>",
            status=Post.Status.SCHEDULED,
            scheduled_at=now - timedelta(minutes=1),
            comments_enabled=False,
        )
        post_comments_on = Post.objects.create(
            rubric=self.rubric,
            text="<b>Comments on post</b>",
            status=Post.Status.SCHEDULED,
            scheduled_at=now - timedelta(minutes=1),
            comments_enabled=True,
        )

        mock_bot = AsyncMock()
        mock_bot.send_message.side_effect = [
            SimpleNamespace(message_id=501),
            SimpleNamespace(message_id=502),
        ]

        pending_map: dict[int, bool] = {}

        async def _scenario():
            count = await run_scheduler_tick(mock_bot, "-100111", pending_comments_map=pending_map)
            self.assertEqual(count, 2)
            # Second tick must publish 0 posts (duplicate prevention)
            second_count = await run_scheduler_tick(
                mock_bot, "-100111", pending_comments_map=pending_map
            )
            self.assertEqual(second_count, 0)

            # Simulate auto-forward for comments_enabled=False -> should call delete_message
            msg_off = SimpleNamespace(
                is_automatic_forward=True,
                chat=SimpleNamespace(id=-100222),
                message_id=9001,
                forward_origin=SimpleNamespace(
                    type="channel",
                    chat=SimpleNamespace(id=-100111),
                    message_id=501,
                ),
            )
            await handle_discussion_auto_forward(
                msg_off,
                mock_bot,
                channel_id="-100111",
                discussion_group_id="-100222",
                pending_comments_map=pending_map,
            )
            mock_bot.delete_message.assert_awaited_once_with(chat_id=-100222, message_id=9001)

            # Simulate auto-forward for comments_enabled=True -> should NOT delete, should save discussion_message_id
            msg_on = SimpleNamespace(
                is_automatic_forward=True,
                chat=SimpleNamespace(id=-100222),
                message_id=9002,
                forward_origin=SimpleNamespace(
                    type="channel",
                    chat=SimpleNamespace(id=-100111),
                    message_id=502,
                ),
            )
            await handle_discussion_auto_forward(
                msg_on,
                mock_bot,
                channel_id="-100111",
                discussion_group_id="-100222",
                pending_comments_map=pending_map,
            )
            # Still only 1 delete_message call total
            mock_bot.delete_message.assert_awaited_once()

            # Simulate failure on another post
            failing_post = await asyncio.to_thread(
                Post.objects.create,
                rubric=self.rubric,
                text="Will fail",
                status=Post.Status.PUBLISHING,
                claimed_at=now,
            )
            mock_bot.send_message.side_effect = RuntimeError("Telegram API 400 Bad Request")
            ok = await publish_single_post(mock_bot, failing_post, "-100111")
            self.assertFalse(ok)
            await asyncio.to_thread(failing_post.refresh_from_db)
            self.assertEqual(failing_post.status, Post.Status.FAILED)
            self.assertIn("Telegram API 400", failing_post.error_message)

        asyncio.run(_scenario())

        post_comments_off.refresh_from_db()
        post_comments_on.refresh_from_db()
        self.assertEqual(post_comments_off.status, Post.Status.PUBLISHED)
        self.assertEqual(post_comments_off.telegram_message_id, 501)
        self.assertEqual(post_comments_on.status, Post.Status.PUBLISHED)
        self.assertEqual(post_comments_on.telegram_message_id, 502)
        self.assertEqual(post_comments_on.discussion_message_id, 9002)

"""Async Telegram Bot worker: publishes scheduled posts once and manages post comments."""
import asyncio
import logging
import signal

from aiogram import Bot, Dispatcher, F, types
from aiogram.types import FSInputFile
from asgiref.sync import sync_to_async
from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from publishing.models import Post
from publishing.services import (
    claim_post_for_publishing,
    recover_stale_publishing_posts,
    select_due_posts,
)

logger = logging.getLogger(__name__)


def _mark_published(post_id: int, telegram_message_id: int) -> None:
    Post.objects.filter(pk=post_id).update(
        status=Post.Status.PUBLISHED,
        telegram_message_id=telegram_message_id,
        published_at=timezone.now(),
        error_message="",
    )


def _mark_failed(post_id: int, error_message: str) -> None:
    Post.objects.filter(pk=post_id).update(
        status=Post.Status.FAILED,
        error_message=error_message[:2000],
    )


def _render_post_payload(post: Post) -> tuple[str, str | None, bool]:
    full_text = post.render_telegram_message(cities=post.cities.all())
    photo_path = post.photo.path if post.photo else None
    return full_text, photo_path, post.comments_enabled


async def publish_single_post(
    bot: Bot,
    post: Post,
    channel_id: str | int,
    pending_comments_map: dict[int, bool] | None = None,
) -> bool:
    """Publish a claimed post to the Telegram channel and persist outcome."""
    try:
        full_text, photo_path, comments_enabled = await sync_to_async(_render_post_payload)(post)
        if photo_path:
            sent_msg = await bot.send_photo(
                chat_id=channel_id,
                photo=FSInputFile(photo_path),
                caption=full_text,
                parse_mode="HTML",
            )
        else:
            sent_msg = await bot.send_message(
                chat_id=channel_id,
                text=full_text,
                parse_mode="HTML",
            )

        if pending_comments_map is not None:
            pending_comments_map[sent_msg.message_id] = comments_enabled

        await sync_to_async(_mark_published)(post.id, sent_msg.message_id)
        logger.info("Published Post #%s -> Telegram msg #%s", post.id, sent_msg.message_id)
        return True
    except Exception as exc:
        logger.exception("Failed publishing Post #%s: %s", post.id, exc)
        await sync_to_async(_mark_failed)(post.id, str(exc))
        return False


def _lookup_post_comments_setting(channel_message_id: int) -> tuple[int, bool] | None:
    post = Post.objects.filter(telegram_message_id=channel_message_id).values(
        "id", "comments_enabled"
    ).first()
    if post is None:
        return None
    return post["id"], post["comments_enabled"]


def _save_discussion_message_id(post_id: int, discussion_message_id: int) -> None:
    Post.objects.filter(pk=post_id).update(discussion_message_id=discussion_message_id)


async def handle_discussion_auto_forward(
    message: types.Message,
    bot: Bot,
    channel_id: str | int,
    discussion_group_id: str | int,
    pending_comments_map: dict[int, bool] | None = None,
) -> None:
    """Delete auto-forwarded thread in discussion group when comments are disabled."""
    if not message.is_automatic_forward:
        return
    if str(message.chat.id) != str(discussion_group_id):
        return

    origin = message.forward_origin
    if not origin or getattr(origin, "type", None) != "channel":
        return
    if str(origin.chat.id) != str(channel_id):
        return

    channel_msg_id = origin.message_id
    comments_enabled: bool | None = None
    post_id: int | None = None

    if pending_comments_map is not None and channel_msg_id in pending_comments_map:
        comments_enabled = pending_comments_map.pop(channel_msg_id)

    for _attempt in range(5):
        found = await sync_to_async(_lookup_post_comments_setting)(channel_msg_id)
        if found is not None:
            post_id, db_comments_enabled = found
            if comments_enabled is None:
                comments_enabled = db_comments_enabled
            break
        await asyncio.sleep(0.2)

    if comments_enabled is False:
        try:
            await bot.delete_message(chat_id=message.chat.id, message_id=message.message_id)
            logger.info(
                "Deleted auto-forward msg #%s in discussion group (comments disabled for channel msg #%s)",
                message.message_id,
                channel_msg_id,
            )
        except Exception as exc:
            logger.warning(
                "Could not delete discussion msg #%s for channel msg #%s: %s",
                message.message_id,
                channel_msg_id,
                exc,
            )
    elif post_id is not None:
        await sync_to_async(_save_discussion_message_id)(post_id, message.message_id)


async def run_scheduler_tick(
    bot: Bot,
    channel_id: str | int,
    pending_comments_map: dict[int, bool] | None = None,
) -> int:
    """Claim and publish all currently due scheduled posts once."""
    due_ids = await sync_to_async(
        lambda: list(select_due_posts().values_list("id", flat=True))
    )()
    published_count = 0
    for post_id in due_ids:
        claimed_post = await sync_to_async(claim_post_for_publishing)(post_id)
        if claimed_post is None:
            continue
        ok = await publish_single_post(
            bot, claimed_post, channel_id, pending_comments_map=pending_comments_map
        )
        if ok:
            published_count += 1
    return published_count


async def scheduler_loop(
    bot: Bot,
    channel_id: str | int,
    poll_interval: int,
    stop_event: asyncio.Event,
    pending_comments_map: dict[int, bool],
) -> None:
    recovered = await sync_to_async(recover_stale_publishing_posts)()
    if recovered:
        logger.warning("Marked %s stale publishing post(s) as failed on startup.", recovered)

    while not stop_event.is_set():
        try:
            await run_scheduler_tick(
                bot, channel_id, pending_comments_map=pending_comments_map
            )
        except Exception:
            logger.exception("Unexpected error in scheduler loop")

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=poll_interval)
        except asyncio.TimeoutError:
            continue


class Command(BaseCommand):
    help = "Run the Telegram scheduled post publisher and discussion-group comment manager."

    def handle(self, *args, **options):
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        )
        token = settings.TELEGRAM_BOT_TOKEN
        channel_id = settings.TELEGRAM_CHANNEL_ID
        discussion_group_id = settings.TELEGRAM_DISCUSSION_GROUP_ID
        poll_interval = settings.WORKER_POLL_INTERVAL

        if not token or not channel_id:
            self.stderr.write(
                self.style.ERROR(
                    "TELEGRAM_BOT_TOKEN and TELEGRAM_CHANNEL_ID must be set in .env"
                )
            )
            return

        asyncio.run(
            self._run_async(token, channel_id, discussion_group_id, poll_interval)
        )

    async def _run_async(
        self,
        token: str,
        channel_id: str,
        discussion_group_id: str,
        poll_interval: int,
    ) -> None:
        bot = Bot(token=token)
        dp = Dispatcher()
        stop_event = asyncio.Event()
        pending_comments_map: dict[int, bool] = {}

        if discussion_group_id:
            @dp.message(F.is_automatic_forward == True)  # noqa: E712
            async def _on_auto_forward(message: types.Message):
                await handle_discussion_auto_forward(
                    message=message,
                    bot=bot,
                    channel_id=channel_id,
                    discussion_group_id=discussion_group_id,
                    pending_comments_map=pending_comments_map,
                )

        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, stop_event.set)
            except NotImplementedError:
                pass

        logger.info(
            "Worker started (channel=%s, discussion_group=%s, interval=%ss)",
            channel_id,
            discussion_group_id or "not configured",
            poll_interval,
        )

        tasks = [
            asyncio.create_task(
                scheduler_loop(
                    bot=bot,
                    channel_id=channel_id,
                    poll_interval=poll_interval,
                    stop_event=stop_event,
                    pending_comments_map=pending_comments_map,
                )
            )
        ]

        if discussion_group_id:
            async def _run_polling():
                try:
                    await dp.start_polling(
                        bot,
                        allowed_updates=["message"],
                        handle_signals=False,
                    )
                finally:
                    stop_event.set()

            tasks.append(asyncio.create_task(_run_polling()))

        try:
            await asyncio.gather(*tasks)
        except asyncio.CancelledError:
            pass
        finally:
            stop_event.set()
            await bot.session.close()

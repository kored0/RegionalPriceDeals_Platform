# Regional Price & Deals Channel Platform (Vodiy Narxlari)

A Django 5.x + `aiogram 3.x` platform for tracking retail prices across the Fergana Valley (Qo'qon, Farg'ona, Andijon, Namangan) and publishing scheduled, formatted posts to a read-only Telegram channel.

---

## 1. Architecture Overview

```mermaid
flowchart LR
    OP["Operator (Browser)"] -->|HTTP :8000| WEB["web service\nDjango 5.x + Gunicorn\nCustom UI + Admin + i18n"]
    WEB <-->|WAL SQLite\n/app/data/db.sqlite3| VOL[("Shared Docker Volume\nsqlite_data + media_data")]
    VOL <-->|WAL SQLite + Media| WRK["worker service\naiogram 3.x + Async Scheduler"]
    WRK -->|sendMessage / sendPhoto| CH["Telegram Channel\n(Read-Only)"]
    CH -->|Auto-forward| GRP["Linked Discussion Group"]
    GRP -->|Updates: is_automatic_forward| WRK
    WRK -->|deleteMessage if comments off| GRP
```

### Services
- **`web`**: Django 5.x web application served by Gunicorn with Whitenoise. Runs database migrations automatically on startup and serves custom operator pages, live Telegram post previews, Chart.js price history graphs, and `/admin/`.
- **`worker`**: Long-running management command (`python manage.py run_worker`) using `aiogram 3.x`. Runs an async scheduler loop alongside Telegram Bot API polling for discussion group updates.
- **Shared Storage**: Both containers mount `sqlite_data` (`/app/data/db.sqlite3`) and `media_data` (`/app/media`). Both enable SQLite `WAL` mode (`PRAGMA journal_mode=WAL;`, `PRAGMA synchronous=NORMAL;`, `PRAGMA busy_timeout=5000;`) via Django's `connection_created` signal in `catalog/apps.py`.

---

## 2. Data Model Diagram

```mermaid
erDiagram
    City ||--o{ Store : has
    City }o--o{ Post : tagged_in
    Category ||--o{ Product : categorizes
    Product ||--o{ Price : has_history
    Store ||--o{ Price : records
    Product ||--o{ BasketItem : included_in
    Basket ||--o{ BasketItem : contains
    Rubric ||--o{ Post : classifies
    Product }o--o{ Post : linked_to
    Store }o--o{ Post : linked_to
```

### Key Design Highlights
- **Append-only price history (`catalog.Price`)**: Every price submission creates a new `Price` row with `recorded_at`, never overwriting older records. Current prices and cross-store comparisons resolve the latest record ordered by `(-recorded_at, -id)`.
- **Basket comparison (`catalog.services.compare_basket`)**: Uses latest prices per store, multiplies by `BasketItem.quantity`, and ranks complete stores cheapest-first. Stores missing any item are flagged explicitly in `missing_items` and never silently counted as zero.
- **Translatable templates & dual-language catalog**: `Product`, `Category`, `City`, `Basket`, and `Rubric` store Uzbek (required) and Russian (optional) names. Post generators render Django HTML templates under `templates/publishing/generators/` with `translation.override(language)` and Django autoescaping.

---

## 3. Technical Decisions

### Why `aiogram 3.x`?
- Native `asyncio` architecture lets the worker run the scheduled-post loop and `Dispatcher.start_polling()` concurrently inside one lightweight event loop without extra threads or broker processes.
- Clean filter syntax (`F.is_automatic_forward == True`) and strongly typed Bot API 7+ objects (`message.forward_origin`) simplify handling linked discussion group auto-forwards.

### Why a custom scheduler loop instead of Celery?
- Scheduled posts require checking SQLite every ~10 seconds (`WORKER_POLL_INTERVAL`), not distributed task queues or high-throughput fan-out.
- Avoiding Celery removes Redis/RabbitMQ containers, cuts memory overhead, and keeps `docker compose up --build` simple and reliable from a fresh clone.

### Duplicate Publishing Prevention (At-Most-Once Guarantee)
1. **Atomic Conditional Claim**: Before calling Telegram, the worker executes a single atomic SQL update inside `transaction.atomic()`:
   ```python
   updated = Post.objects.filter(
       pk=post_id,
       status=Post.Status.SCHEDULED,
       scheduled_at__lte=now,
   ).update(status=Post.Status.PUBLISHING, claimed_at=now)
   ```
   Only when `updated == 1` does the worker send the post.
2. **Crash / Restart Recovery**: If the worker stops or crashes while a post is in `publishing`, `recover_stale_publishing_posts()` runs on startup and transitions any `publishing` row older than 120 seconds to `failed` with a warning asking the operator to verify the channel before rescheduling—guaranteeing a post is never sent twice automatically.

### Per-Post Comments On/Off Mechanism & Known Limitations
- **Telegram Bot API constraint**: `sendMessage` and `sendPhoto` do not provide a per-post `disable_comments` flag. When a channel is linked to a discussion group, Telegram automatically forwards every published channel post into the discussion group (`is_automatic_forward=True`, `forward_origin.type == "channel"`).
- **Implementation**: The bot must be an administrator in **both** the channel (post messages) and the linked discussion group (delete messages). When `run_worker` receives the auto-forward update in `TELEGRAM_DISCUSSION_GROUP_ID`, it matches `forward_origin.message_id` to `Post.telegram_message_id` (using both an in-memory map and SQLite lookup).
  - If `post.comments_enabled` is `False`, the bot calls `delete_message` on that forwarded thread message in the discussion group. Telegram immediately removes the comment thread and hides the "Leave a comment" button on that specific channel post while leaving comments intact on other posts.
  - If `post.comments_enabled` is `True`, the worker stores `discussion_message_id` on `Post`.
- **Known Limitations**:
  - Comments can be disabled before publishing (or turned off post-publish if `discussion_message_id` was captured), **but cannot be re-enabled** after the auto-forward message has been deleted, because Telegram creates the automatic forward only once when the post is published.
  - Note also that Telegram suppresses the native "Leave a comment" button if a channel post includes a custom inline keyboard (`reply_markup`); our posts intentionally omit custom inline keyboards so native comments work cleanly.

---

## 4. Setup & Running with Docker Compose

1. **Create `.env` from the example template** (never commit `.env`):
   ```bash
   cp .env.example .env
   ```
   Fill in `DJANGO_SECRET_KEY`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHANNEL_ID`, and `TELEGRAM_DISCUSSION_GROUP_ID`.

2. **Build and start `web` + `worker`**:
   ```bash
   docker compose up --build
   ```
   The web interface is available at `http://localhost:8000/`.
   If `DJANGO_SUPERUSER_USERNAME` and `DJANGO_SUPERUSER_PASSWORD` are set in `.env`, an initial superuser is created automatically on first startup. Otherwise run:
   ```bash
   docker compose exec web python manage.py createsuperuser
   ```

3. **Seed realistic demo data** (4 cities, 9 stores, 5 categories, 32 products, 5 weeks of price history, 2 baskets, active promotions, and 6 rubrics):
   ```bash
   docker compose exec web python manage.py seed_demo
   ```

---

## 5. Implemented Bonus Features
1. **Working Russian translation (`uz` + `ru`)**: Full `locale/ru/LC_MESSAGES/django.po` & compiled `.mo` translations covering all operator pages, validation errors, and post generator templates, plus a live language switcher in the header.
2. **Chart image in posts (`matplotlib`)**: Price posts can automatically render and attach a multi-store price-history PNG chart via `catalog.services.generate_price_chart_image` while respecting Telegram's 1024-character photo caption limit.

---

## 6. Running Automated Tests

```bash
docker compose run --rm web python manage.py test -v 2
```
Or locally inside a virtual environment:
```bash
python manage.py test -v 2
```
Tests cover append-only price history, basket comparison & missing-product flagging, `matplotlib` PNG generation, hashtag normalization/deduplication, Telegram HTML & length validation (4096/1024), due-post selection (`Asia/Tashkent`), atomic duplicate-prevention claiming, Russian translations, and async worker publishing/comment deletion.

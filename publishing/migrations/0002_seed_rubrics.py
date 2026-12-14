"""Data migration seeding the 6 default Telegram rubrics."""
from django.db import migrations


DEFAULT_RUBRICS = [
    ("promotions", "Chegirmalar", "Скидки и акции", "#chegirma", 1),
    ("prices", "Narxlar", "Цены", "#narxlar", 2),
    ("price_comparison", "Narxlarni taqqoslash", "Сравнение цен", "#arzon_savat", 3),
    ("product_review", "Mahsulot sharhi", "Обзор товара", "#obzor", 4),
    ("life_hacks", "Foydali maslahatlar", "Лайфхаки", "#maslahat", 5),
    ("news", "Yangiliklar / Yangi do'konlar", "Новости / Новые магазины", "#yangilik", 6),
]


def seed_rubrics(apps, schema_editor):
    Rubric = apps.get_model("publishing", "Rubric")
    for code, name_uz, name_ru, hashtag, sort_order in DEFAULT_RUBRICS:
        Rubric.objects.get_or_create(
            code=code,
            defaults={
                "name_uz": name_uz,
                "name_ru": name_ru,
                "hashtag": hashtag,
                "sort_order": sort_order,
            },
        )


def reverse_noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("publishing", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(seed_rubrics, reverse_noop),
    ]

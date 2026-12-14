#!/bin/sh
set -e

mkdir -p /app/data /app/media

if [ "$1" = "web" ]; then
    python manage.py migrate --noinput
    if [ -n "$DJANGO_SUPERUSER_USERNAME" ] && [ -n "$DJANGO_SUPERUSER_PASSWORD" ]; then
        python manage.py shell -c "
from django.contrib.auth import get_user_model
import os
User = get_user_model()
username = os.environ['DJANGO_SUPERUSER_USERNAME']
if not User.objects.filter(username=username).exists():
    User.objects.create_superuser(
        username=username,
        email=os.environ.get('DJANGO_SUPERUSER_EMAIL', ''),
        password=os.environ['DJANGO_SUPERUSER_PASSWORD'],
    )
"
    fi
    exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 2 --threads 4
elif [ "$1" = "worker" ]; then
    exec python manage.py run_worker
else
    exec "$@"
fi

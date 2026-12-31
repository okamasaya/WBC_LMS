#!/bin/sh
# For hosts where commands cannot be run inside a container, such as Lightsail.
set -e
python manage.py setup_demo
exec gunicorn config.wsgi --bind 0.0.0.0:8000 --workers 2 --threads 4 \
    --access-logfile - --worker-tmp-dir /dev/shm --no-control-socket --preload

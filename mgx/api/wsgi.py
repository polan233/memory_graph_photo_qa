"""WSGI entry for gunicorn: `gunicorn mgx.api.wsgi:app`."""

from mgx.api.app import create_app

app = create_app()

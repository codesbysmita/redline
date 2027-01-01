"""ASGI entry point.

The factory lives in app/api.py so tests can build an app with their own
database and storage directory without a module import connecting to Postgres.
"""

from .api import create_app

app = create_app()

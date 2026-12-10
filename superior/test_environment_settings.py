"""Local, disposable PostgreSQL. Use explicitly via --settings or Compose."""
import os

from .settings import *  # noqa: F403

DEBUG = True
ALLOW_DEMO_WRITES = False
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "testserver"]
SECRET_KEY = "superior-isolated-test-environment-only"
TEST_ENVIRONMENT = True
TEST_DATABASE_NAME = "superior_ticket_experiment"
TEST_DATABASE_ROLE = "superior_experiment"
TEST_API_BASE_URL = f"http://127.0.0.1:{int(os.getenv('SUPERIOR_TEST_HTTP_PORT', '18080'))}/api/v1"
TEST_INTERNAL_API_BASE_URL = (
    "http://127.0.0.1:8000/api/v1" if os.getenv("SUPERIOR_TEST_DB_HOST") == "db" else TEST_API_BASE_URL
)
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": TEST_DATABASE_NAME,
        "USER": TEST_DATABASE_ROLE,
        "PASSWORD": os.getenv("SUPERIOR_TEST_DB_PASSWORD", "experiment-compose-local"),
        "HOST": os.getenv("SUPERIOR_TEST_DB_HOST", "127.0.0.1"),
        "PORT": int(os.getenv("SUPERIOR_TEST_DB_PORT", "55432")),
    },
}

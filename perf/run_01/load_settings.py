"""Only for the disposable Compose load lab."""
from superior.test_environment_settings import *  # noqa: F403

DEBUG = False
DATABASES["default"]["CONN_MAX_AGE"] = 60
ALLOWED_HOSTS = ["localhost", "127.0.0.1", "app"]
MIDDLEWARE = ["perf.run_01.load_wsgi.Trace"] + MIDDLEWARE

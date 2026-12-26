import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _parse_env_line(line):
    stripped = line.strip()
    if not stripped or stripped.startswith('#'):
        return None
    if stripped.startswith('export '):
        stripped = stripped[7:].strip()
    if '=' not in stripped:
        return None
    key, value = stripped.split('=', 1)
    key = key.strip()
    if not key:
        return None
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        value = value[1:-1]
    elif ' #' in value:
        value = value.split(' #', 1)[0].rstrip()
    return key, value


def _load_env_file():
    env_file = os.environ.get('SUPERIOR_ENV_FILE', '').strip()
    if not env_file:
        return
    path = Path(env_file)
    if not path.is_absolute():
        path = BASE_DIR / path
    for line in path.read_text(encoding='utf-8').splitlines():
        parsed = _parse_env_line(line)
        if parsed is not None:
            key, value = parsed
            os.environ.setdefault(key, value)


_load_env_file()


def _env_str(name, default=''):
    raw = os.environ.get(name)
    if raw is None or raw == '':
        return default
    return raw


def _env_bool(name, default):
    raw = os.environ.get(name)
    if raw is None or raw.strip() == '':
        return default
    normalized = raw.strip().lower()
    if normalized in {'1', 'true', 'yes', 'on'}:
        return True
    if normalized in {'0', 'false', 'no', 'off'}:
        return False
    raise ValueError(f'Invalid boolean value for {name}: {raw!r}')


def _env_int(name, default):
    raw = os.environ.get(name)
    if raw is None or raw.strip() == '':
        return default
    return int(raw.strip())


def _env_optional_int(name, default=None):
    raw = os.environ.get(name)
    if raw is None or raw.strip() == '':
        return default
    return int(raw.strip())


def _env_list(name, default):
    raw = os.environ.get(name)
    if raw is None:
        return list(default)
    return [item.strip() for item in raw.split(',') if item.strip()]


def _env_pair(name, default=None):
    raw = os.environ.get(name)
    if raw is None or raw.strip() == '':
        return default
    parts = [part.strip() for part in raw.split(',')]
    if len(parts) != 2 or not all(parts):
        raise ValueError(f'Expected two comma-separated values for {name}: {raw!r}')
    return (parts[0], parts[1])


def _env_samesite(name, default):
    raw = os.environ.get(name)
    if raw is None or raw.strip() == '':
        return default
    normalized = raw.strip().lower()
    if normalized in {'lax', 'strict', 'none'}:
        return normalized.capitalize()
    if normalized in {'false', '0', 'off'}:
        return False
    return raw.strip()


# Core & security
SECRET_KEY = _env_str(
    'SUPERIOR_SECRET_KEY',
    'local-development-only-superior-ticket-change-for-production',
)
DEBUG = _env_bool('SUPERIOR_DEBUG', True)
BATCH_SEAT_LOOKUP = _env_bool('SUPERIOR_BATCH_SEAT_LOOKUP', False)
CHECKOUT_IN_FLIGHT = _env_int('SUPERIOR_CHECKOUT_IN_FLIGHT', 0)
if CHECKOUT_IN_FLIGHT < 0:
    raise ValueError('SUPERIOR_CHECKOUT_IN_FLIGHT must be non-negative')
ALLOW_DEMO_WRITES = DEBUG and _env_bool('SUPERIOR_ALLOW_DEMOS', False)
ALLOWED_HOSTS = _env_list('SUPERIOR_ALLOWED_HOSTS', ['localhost', '127.0.0.1', 'testserver'])
CSRF_TRUSTED_ORIGINS = _env_list('SUPERIOR_CSRF_TRUSTED_ORIGINS', [])

INSTALLED_APPS = [
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'tickets',
]
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'tickets.locale.PreferredLocaleMiddleware',
    'tickets.admission.CheckoutAdmission',
    'tickets.views.LoginFlowMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]
ROOT_URLCONF = 'superior.urls'
TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.messages.context_processors.messages',
                'tickets.views.context',
            ],
        },
    },
]

# Database
_db_options = {}
if _sslmode := _env_str('PGSSLMODE', ''):
    _db_options['sslmode'] = _sslmode
if (_connect_timeout := _env_optional_int('SUPERIOR_DB_CONNECT_TIMEOUT')) is not None:
    _db_options['connect_timeout'] = _connect_timeout

_conn_max_age = _env_int('SUPERIOR_DB_CONN_MAX_AGE', 0)
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': _env_str('PGDATABASE', 'superior_ticket'),
        'USER': _env_str('PGUSER', 'ubuntu'),
        'PASSWORD': os.environ.get('PGPASSWORD', ''),
        'HOST': os.environ.get('PGHOST', ''),
        'PORT': _env_str('PGPORT', '5432'),
        'CONN_MAX_AGE': _conn_max_age,
        'CONN_HEALTH_CHECKS': _env_bool('SUPERIOR_DB_CONN_HEALTH_CHECKS', _conn_max_age > 0),
        'OPTIONS': _db_options,
    },
}

# Internationalization & timezone
TIME_ZONE = _env_str('SUPERIOR_TIME_ZONE', 'Asia/Taipei')
USE_TZ = _env_bool('SUPERIOR_USE_TZ', True)
LANGUAGE_CODE = _env_str('SUPERIOR_LANGUAGE_CODE', 'zh-hant')
LANGUAGES = [('zh-hant', '繁體中文'), ('en', 'English')]
USE_I18N = _env_bool('SUPERIOR_USE_I18N', True)
LOCALE_PATHS = [BASE_DIR / 'locale']

# Cookies & sessions
SESSION_COOKIE_NAME = _env_str('SUPERIOR_SESSION_COOKIE_NAME', 'sessionid')
SESSION_COOKIE_AGE = _env_int('SUPERIOR_SESSION_COOKIE_AGE', 60 * 60 * 24 * 14)
SESSION_COOKIE_SECURE = _env_bool('SUPERIOR_SESSION_COOKIE_SECURE', False)
SESSION_COOKIE_HTTPONLY = _env_bool('SUPERIOR_SESSION_COOKIE_HTTPONLY', True)
SESSION_COOKIE_SAMESITE = _env_samesite('SUPERIOR_SESSION_COOKIE_SAMESITE', 'Lax')
SESSION_EXPIRE_AT_BROWSER_CLOSE = _env_bool('SUPERIOR_SESSION_EXPIRE_AT_BROWSER_CLOSE', False)

CSRF_COOKIE_NAME = _env_str('SUPERIOR_CSRF_COOKIE_NAME', 'csrftoken')
CSRF_COOKIE_SECURE = _env_bool('SUPERIOR_CSRF_COOKIE_SECURE', False)
CSRF_COOKIE_HTTPONLY = _env_bool('SUPERIOR_CSRF_COOKIE_HTTPONLY', False)
CSRF_COOKIE_SAMESITE = _env_samesite('SUPERIOR_CSRF_COOKIE_SAMESITE', 'Lax')

LANGUAGE_COOKIE_NAME = _env_str('SUPERIOR_LANGUAGE_COOKIE_NAME', 'django_language')
LANGUAGE_COOKIE_AGE = _env_int('SUPERIOR_LANGUAGE_COOKIE_AGE', 60 * 60 * 24 * 365)
LANGUAGE_COOKIE_SECURE = _env_bool('SUPERIOR_LANGUAGE_COOKIE_SECURE', False)
LANGUAGE_COOKIE_HTTPONLY = _env_bool('SUPERIOR_LANGUAGE_COOKIE_HTTPONLY', True)
LANGUAGE_COOKIE_SAMESITE = _env_samesite('SUPERIOR_LANGUAGE_COOKIE_SAMESITE', 'Lax')

# HTTPS, proxy, and security headers
SECURE_SSL_REDIRECT = _env_bool('SUPERIOR_SECURE_SSL_REDIRECT', False)
SECURE_REDIRECT_EXEMPT = _env_list('SUPERIOR_SECURE_REDIRECT_EXEMPT', [])
SECURE_HSTS_SECONDS = _env_int('SUPERIOR_SECURE_HSTS_SECONDS', 0)
SECURE_HSTS_INCLUDE_SUBDOMAINS = _env_bool('SUPERIOR_SECURE_HSTS_INCLUDE_SUBDOMAINS', False)
SECURE_HSTS_PRELOAD = _env_bool('SUPERIOR_SECURE_HSTS_PRELOAD', False)
SECURE_PROXY_SSL_HEADER = _env_pair('SUPERIOR_SECURE_PROXY_SSL_HEADER')
USE_X_FORWARDED_HOST = _env_bool('SUPERIOR_USE_X_FORWARDED_HOST', False)
USE_X_FORWARDED_PORT = _env_bool('SUPERIOR_USE_X_FORWARDED_PORT', False)
SECURE_CONTENT_TYPE_NOSNIFF = _env_bool('SUPERIOR_SECURE_CONTENT_TYPE_NOSNIFF', True)
SECURE_REFERRER_POLICY = _env_str('SUPERIOR_SECURE_REFERRER_POLICY', 'same-origin')
X_FRAME_OPTIONS = _env_str('SUPERIOR_X_FRAME_OPTIONS', 'DENY')

# Static files
STATIC_URL = _env_str('SUPERIOR_STATIC_URL', '/static/')
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = Path(_env_str('SUPERIOR_STATIC_ROOT', str(BASE_DIR / 'staticfiles')))
STORAGES = {
    'default': {
        'BACKEND': 'django.core.files.storage.FileSystemStorage',
    },
    'staticfiles': {
        'BACKEND': _env_str(
            'SUPERIOR_STATICFILES_STORAGE',
            'whitenoise.storage.CompressedStaticFilesStorage',
        ),
    },
}

# Request limits & application settings
DATA_UPLOAD_MAX_MEMORY_SIZE = _env_int('SUPERIOR_DATA_UPLOAD_MAX_MEMORY_SIZE', 2_621_440)
DATA_UPLOAD_MAX_NUMBER_FIELDS = _env_int('SUPERIOR_DATA_UPLOAD_MAX_NUMBER_FIELDS', 1000)
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
API_TOKEN_MAX_AGE = _env_int('SUPERIOR_API_TOKEN_MAX_AGE', 60 * 60 * 24)

# Logging
LOG_LEVEL = _env_str('SUPERIOR_LOG_LEVEL', 'INFO').upper()
DJANGO_LOG_LEVEL = _env_str('SUPERIOR_DJANGO_LOG_LEVEL', LOG_LEVEL).upper()
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'standard': {
            'format': '%(asctime)s %(levelname)s %(name)s %(message)s',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'standard',
        },
    },
    'root': {
        'handlers': ['console'],
        'level': LOG_LEVEL,
    },
    'loggers': {
        'django': {
            'handlers': ['console'],
            'level': DJANGO_LOG_LEVEL,
            'propagate': False,
        },
    },
}

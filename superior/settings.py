import os
from pathlib import Path
BASE_DIR = Path(__file__).resolve().parent.parent
SECRET_KEY = os.environ.get('SUPERIOR_SECRET_KEY', 'local-development-only-superior-ticket-change-for-production')
DEBUG = os.environ.get('SUPERIOR_DEBUG', '1') == '1'
ALLOW_DEMO_WRITES = DEBUG and os.environ.get('SUPERIOR_ALLOW_DEMOS', '0') == '1'
ALLOWED_HOSTS = os.environ.get('SUPERIOR_ALLOWED_HOSTS', 'localhost,127.0.0.1,testserver').split(',')
INSTALLED_APPS = ['django.contrib.contenttypes', 'django.contrib.sessions', 'django.contrib.messages', 'django.contrib.staticfiles', 'tickets']
MIDDLEWARE = ['django.middleware.security.SecurityMiddleware', 'django.contrib.sessions.middleware.SessionMiddleware', 'tickets.locale.PreferredLocaleMiddleware', 'tickets.views.LoginFlowMiddleware', 'django.middleware.common.CommonMiddleware', 'django.middleware.csrf.CsrfViewMiddleware', 'django.contrib.messages.middleware.MessageMiddleware']
ROOT_URLCONF = 'superior.urls'
TEMPLATES = [{'BACKEND':'django.template.backends.django.DjangoTemplates','DIRS':[BASE_DIR / 'templates'],'APP_DIRS':True,'OPTIONS':{'context_processors':['django.template.context_processors.request','django.contrib.messages.context_processors.messages','tickets.views.context']}}]
DATABASES = {'default': {'ENGINE':'django.db.backends.postgresql', 'NAME':os.environ.get('PGDATABASE','superior_ticket'), 'USER':os.environ.get('PGUSER','ubuntu'), 'PASSWORD':os.environ.get('PGPASSWORD',''), 'HOST':os.environ.get('PGHOST',''), 'PORT':os.environ.get('PGPORT','5432')}}
TIME_ZONE = 'Asia/Taipei'
USE_TZ = True
LANGUAGE_CODE = 'zh-hant'
LANGUAGES = [('zh-hant', '繁體中文'), ('en', 'English')]
USE_I18N = True
LOCALE_PATHS = [BASE_DIR / 'locale']
LANGUAGE_COOKIE_AGE = 60 * 60 * 24 * 365
LANGUAGE_COOKIE_HTTPONLY = True
LANGUAGE_COOKIE_SAMESITE = 'Lax'
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = 'Lax'
SECURE_CONTENT_TYPE_NOSNIFF = True
API_TOKEN_MAX_AGE = int(os.environ.get('SUPERIOR_API_TOKEN_MAX_AGE', 60 * 60 * 24))

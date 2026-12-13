"""The local app must not inherit unrelated tools' DEBUG settings."""
import json
import os
import subprocess
import sys
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parent.parent


def _read_settings(names, overrides=None, remove=()):
    env = dict(os.environ, DEBUG='release')
    for key in remove:
        env.pop(key, None)
    if overrides:
        env.update(overrides)
    script = (
        'import json; from pathlib import Path; import superior.settings as s; '
        f'names = {names!r}; '
        'out = {n: (str(getattr(s, n)) if isinstance(getattr(s, n), Path) else getattr(s, n)) for n in names}; '
        'print(json.dumps(out))'
    )
    output = subprocess.check_output([sys.executable, '-c', script], cwd=ROOT, env=env, text=True).strip()
    return json.loads(output)


def debug_setting(value=None):
    env = dict(os.environ, DEBUG='release')
    if value is None:
        env.pop('SUPERIOR_DEBUG', None)
    else:
        env['SUPERIOR_DEBUG'] = value
    return subprocess.check_output(
        [sys.executable, '-c', 'from superior.settings import DEBUG; print(DEBUG)'],
        cwd=ROOT,
        env=env,
        text=True,
    ).strip()


def test_local_configuration_ignores_unrelated_debug_environment():
    assert debug_setting() == 'True'


def test_explicit_app_debug_can_be_disabled():
    assert debug_setting('0') == 'False'


def test_django_settings_configurable_from_environment():
    values = _read_settings(
        [
            'SECRET_KEY',
            'DEBUG',
            'ALLOWED_HOSTS',
            'CSRF_TRUSTED_ORIGINS',
            'TIME_ZONE',
            'LANGUAGE_CODE',
            'SESSION_COOKIE_NAME',
            'SESSION_COOKIE_AGE',
            'SESSION_COOKIE_SECURE',
            'SESSION_COOKIE_SAMESITE',
            'SESSION_EXPIRE_AT_BROWSER_CLOSE',
            'CSRF_COOKIE_NAME',
            'CSRF_COOKIE_SECURE',
            'CSRF_COOKIE_HTTPONLY',
            'LANGUAGE_COOKIE_SECURE',
            'SECURE_SSL_REDIRECT',
            'SECURE_HSTS_SECONDS',
            'SECURE_HSTS_INCLUDE_SUBDOMAINS',
            'SECURE_HSTS_PRELOAD',
            'SECURE_PROXY_SSL_HEADER',
            'USE_X_FORWARDED_HOST',
            'USE_X_FORWARDED_PORT',
            'SECURE_REFERRER_POLICY',
            'X_FRAME_OPTIONS',
            'STATIC_URL',
            'DATA_UPLOAD_MAX_MEMORY_SIZE',
            'API_TOKEN_MAX_AGE',
            'LOG_LEVEL',
            'DATABASES',
        ],
        overrides={
            'SUPERIOR_SECRET_KEY': 'custom-prod-secret-key',
            'SUPERIOR_DEBUG': 'false',
            'SUPERIOR_ALLOWED_HOSTS': ' tickets.example.com , .example.org ',
            'SUPERIOR_CSRF_TRUSTED_ORIGINS': 'https://tickets.example.com, https://admin.example.com',
            'SUPERIOR_TIME_ZONE': 'UTC',
            'SUPERIOR_LANGUAGE_CODE': 'en',
            'SUPERIOR_SESSION_COOKIE_NAME': 'sup_session',
            'SUPERIOR_SESSION_COOKIE_AGE': '3600',
            'SUPERIOR_SESSION_COOKIE_SECURE': 'true',
            'SUPERIOR_SESSION_COOKIE_SAMESITE': 'strict',
            'SUPERIOR_SESSION_EXPIRE_AT_BROWSER_CLOSE': '1',
            'SUPERIOR_CSRF_COOKIE_NAME': 'sup_csrf',
            'SUPERIOR_CSRF_COOKIE_SECURE': 'yes',
            'SUPERIOR_CSRF_COOKIE_HTTPONLY': 'on',
            'SUPERIOR_LANGUAGE_COOKIE_SECURE': '1',
            'SUPERIOR_SECURE_SSL_REDIRECT': '1',
            'SUPERIOR_SECURE_HSTS_SECONDS': '31536000',
            'SUPERIOR_SECURE_HSTS_INCLUDE_SUBDOMAINS': '1',
            'SUPERIOR_SECURE_HSTS_PRELOAD': '1',
            'SUPERIOR_SECURE_PROXY_SSL_HEADER': 'HTTP_X_FORWARDED_PROTO,https',
            'SUPERIOR_USE_X_FORWARDED_HOST': '1',
            'SUPERIOR_USE_X_FORWARDED_PORT': '1',
            'SUPERIOR_SECURE_REFERRER_POLICY': 'strict-origin-when-cross-origin',
            'SUPERIOR_X_FRAME_OPTIONS': 'SAMEORIGIN',
            'SUPERIOR_STATIC_URL': '/assets/',
            'SUPERIOR_DATA_UPLOAD_MAX_MEMORY_SIZE': '5242880',
            'SUPERIOR_API_TOKEN_MAX_AGE': '7200',
            'SUPERIOR_LOG_LEVEL': 'warning',
            'SUPERIOR_DB_CONN_MAX_AGE': '120',
            'PGSSLMODE': 'require',
            'SUPERIOR_DB_CONNECT_TIMEOUT': '15',
        },
        remove=('SUPERIOR_ENV_FILE',),
    )
    assert values['SECRET_KEY'] == 'custom-prod-secret-key'
    assert values['DEBUG'] is False
    assert values['ALLOWED_HOSTS'] == ['tickets.example.com', '.example.org']
    assert values['CSRF_TRUSTED_ORIGINS'] == ['https://tickets.example.com', 'https://admin.example.com']
    assert values['TIME_ZONE'] == 'UTC'
    assert values['LANGUAGE_CODE'] == 'en'
    assert values['SESSION_COOKIE_NAME'] == 'sup_session'
    assert values['SESSION_COOKIE_AGE'] == 3600
    assert values['SESSION_COOKIE_SECURE'] is True
    assert values['SESSION_COOKIE_SAMESITE'] == 'Strict'
    assert values['SESSION_EXPIRE_AT_BROWSER_CLOSE'] is True
    assert values['CSRF_COOKIE_NAME'] == 'sup_csrf'
    assert values['CSRF_COOKIE_SECURE'] is True
    assert values['CSRF_COOKIE_HTTPONLY'] is True
    assert values['LANGUAGE_COOKIE_SECURE'] is True
    assert values['SECURE_SSL_REDIRECT'] is True
    assert values['SECURE_HSTS_SECONDS'] == 31536000
    assert values['SECURE_HSTS_INCLUDE_SUBDOMAINS'] is True
    assert values['SECURE_HSTS_PRELOAD'] is True
    assert values['SECURE_PROXY_SSL_HEADER'] == ['HTTP_X_FORWARDED_PROTO', 'https']
    assert values['USE_X_FORWARDED_HOST'] is True
    assert values['USE_X_FORWARDED_PORT'] is True
    assert values['SECURE_REFERRER_POLICY'] == 'strict-origin-when-cross-origin'
    assert values['X_FRAME_OPTIONS'] == 'SAMEORIGIN'
    assert values['STATIC_URL'] == '/assets/'
    assert values['DATA_UPLOAD_MAX_MEMORY_SIZE'] == 5242880
    assert values['API_TOKEN_MAX_AGE'] == 7200
    assert values['LOG_LEVEL'] == 'WARNING'
    db = values['DATABASES']['default']
    assert db['CONN_MAX_AGE'] == 120
    assert db['CONN_HEALTH_CHECKS'] is True
    assert db['OPTIONS'] == {'sslmode': 'require', 'connect_timeout': 15}


def test_env_file_can_be_sourced_without_overriding_explicit_env(tmp_path):
    env_file = tmp_path / 'prod.env'
    env_file.write_text(
        '\n'.join([
            '# Production settings sample',
            'SUPERIOR_DEBUG=0',
            'export SUPERIOR_SECRET_KEY="from-env-file"',
            "SUPERIOR_ALLOWED_HOSTS='app.example.com,www.example.com'",
            'SUPERIOR_TIME_ZONE=Asia/Tokyo # inline comment',
            'SUPERIOR_SESSION_COOKIE_SECURE=1',
        ]) + '\n',
        encoding='utf-8',
    )
    values = _read_settings(
        ['DEBUG', 'SECRET_KEY', 'ALLOWED_HOSTS', 'TIME_ZONE', 'SESSION_COOKIE_SECURE'],
        overrides={
            'SUPERIOR_ENV_FILE': str(env_file),
            'SUPERIOR_TIME_ZONE': 'UTC',
        },
        remove=('SUPERIOR_DEBUG', 'SUPERIOR_SECRET_KEY', 'SUPERIOR_ALLOWED_HOSTS', 'SUPERIOR_SESSION_COOKIE_SECURE'),
    )
    assert values['DEBUG'] is False
    assert values['SECRET_KEY'] == 'from-env-file'
    assert values['ALLOWED_HOSTS'] == ['app.example.com', 'www.example.com']
    assert values['TIME_ZONE'] == 'UTC'
    assert values['SESSION_COOKIE_SECURE'] is True


def test_invalid_boolean_setting_fails_loudly():
    env = dict(os.environ, SUPERIOR_DEBUG='maybe')
    result = subprocess.run(
        [sys.executable, '-c', 'import superior.settings'],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert 'Invalid boolean value for SUPERIOR_DEBUG' in result.stderr

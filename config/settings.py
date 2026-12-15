from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
env = environ.Env()
env.read_env(BASE_DIR / ".env")
SECRET_KEY = env("SECRET_KEY")
DEBUG = env.bool("DEBUG", default=False)
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1"])
AUTH_USER_MODEL = "accounts.User"

INSTALLED_APPS = [
    'apps.accounts',
    'apps.core',
    'apps.tenants',
    'apps.menu',
    'apps.billing',
    'apps.reports',
    'apps.subscriptions',
    'apps.api',
    'apps.audit',
    'rest_framework',
    'drf_spectacular',
    'drf_spectacular_sidecar',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'apps.accounts.throttle.LoginThrottle',
    'apps.tenants.middleware.TenantMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'


# Compose supplies separate credentials so passwords need no URL escaping.
if env.bool("USE_SUPABASE", default=False):
    from django.db.backends.signals import connection_created
    from .supabase import database, select_private_schema

    DATABASES = database(env("SUPABASE_DB_URL"))
    connection_created.connect(select_private_schema)
elif env.bool("USE_POSTGRES", default=False):
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": "db",
        "NAME": "pos",
        "USER": env("POSTGRES_USER", default="pos"),
        "PASSWORD": env("POSTGRES_PASSWORD"),
    }}
else:
    DATABASES = {"default": env.db("DATABASE_URL")}

if DATABASES["default"]["ENGINE"] not in (
    "django.db.backends.postgresql", "django.db.backends.sqlite3"
):
    raise ImproperlyConfigured("Choose PostgreSQL or SQLite")


# Password validation
# https://docs.djangoproject.com/en/5.2/ref/settings/#auth-password-validators

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]


# Internationalization
# https://docs.djangoproject.com/en/5.2/topics/i18n/

LANGUAGE_CODE = 'en-us'

TIME_ZONE = 'Asia/Kolkata'

USE_I18N = True

USE_TZ = True


# Static files (CSS, JavaScript, Images)
# https://docs.djangoproject.com/en/5.2/howto/static-files/

STATIC_URL = 'static/'
WHITENOISE_USE_FINDERS = True

# Default primary key field type
# https://docs.djangoproject.com/en/5.2/ref/settings/#default-auto-field

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

EMAIL_BACKEND = env("EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = env("EMAIL_HOST", default="localhost")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="pos@localhost")

# Percentage above which saving or reviewing a POS discount requires a PIN.
POS_DISCOUNT_LIMIT = env.int("POS_DISCOUNT_LIMIT", default=10)
if not 0 <= POS_DISCOUNT_LIMIT <= 100:
    raise ImproperlyConfigured("POS_DISCOUNT_LIMIT must be between 0 and 100")

CELERY_BROKER_URL = env("CELERY_BROKER_URL", default="redis://127.0.0.1:6379/1")
CELERY_TASK_IGNORE_RESULT = True
CELERY_TASK_PUBLISH_RETRY = False
CELERY_BROKER_TRANSPORT_OPTIONS = {"socket_connect_timeout": 3, "socket_timeout": 5}
EMAIL_TIMEOUT = 15
RAZORPAY_MOCK = env.bool("RAZORPAY_MOCK", default=False)

REST_FRAMEWORK = {
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_AUTHENTICATION_CLASSES": ["apps.api.authentication.CafeToken"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
}
SPECTACULAR_SETTINGS = {
    "ENUM_NAME_OVERRIDES": {"DiscountKind": ["fixed", "percent"]},
    "TITLE": "Cafe POS API", "VERSION": "1.0", "SERVE_INCLUDE_SCHEMA": False,
    "DESCRIPTION": "Generate a token under API access in your cafe workspace. Use the same cafe slug.",
    "SWAGGER_UI_DIST": "SIDECAR", "SWAGGER_UI_FAVICON_HREF": "SIDECAR",
    "SWAGGER_UI_SETTINGS": {"validatorUrl": None, "persistAuthorization": False},
}

# Enable only behind a working HTTPS endpoint.
HTTPS_ONLY = env.bool("HTTPS_ONLY", default=False)
if HTTPS_ONLY and DEBUG:
    raise ImproperlyConfigured("Disable DEBUG before enabling HTTPS_ONLY.")
SECURE_SSL_REDIRECT = HTTPS_ONLY
SESSION_COOKIE_SECURE = HTTPS_ONLY
CSRF_COOKIE_SECURE = HTTPS_ONLY
SECURE_HSTS_SECONDS = env.int("HSTS_SECONDS", default=3600) if HTTPS_ONLY else 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = HTTPS_ONLY and env.bool("HSTS_INCLUDE_SUBDOMAINS", default=False)
SECURE_HSTS_PRELOAD = HTTPS_ONLY and env.bool("HSTS_PRELOAD", default=False)
if SECURE_HSTS_PRELOAD and (not SECURE_HSTS_INCLUDE_SUBDOMAINS or SECURE_HSTS_SECONDS < 31536000):
    raise ImproperlyConfigured("HSTS preload requires all subdomains and at least one year.")

PRODUCTION = env.bool("PRODUCTION", default=False)
if PRODUCTION:
    from .production import validate

    validate(globals())
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_REFERRER_POLICY = "same-origin"
    SESSION_COOKIE_NAME = "__Host-cafe_session"
    CSRF_COOKIE_NAME = "__Host-cafe_csrf"
    SESSION_COOKIE_AGE = 8 * 3600
    DATABASES["default"].update(CONN_HEALTH_CHECKS=True, CONN_MAX_AGE=60)
    CELERY_ACCEPT_CONTENT = ["json"]
    CELERY_TASK_TIME_LIMIT = 300

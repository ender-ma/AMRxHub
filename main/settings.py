import os
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

import cloudinary

import dj_database_url
from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv

from urllib.parse import urlparse, parse_qsl

BASE_DIR = Path(__file__).resolve().parent.parent

# Explicitly load .env from the project root
load_dotenv(BASE_DIR / ".env")


def env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def env_number(name: str, default, kind=float):
    return kind(os.environ.get(name, "").strip() or default)


def env_list(name: str, default: list[str]) -> list[str]:
    raw = os.environ.get(name, "")
    if not raw.strip():
        return default
    return [item.strip() for item in raw.split(",") if item.strip()]


# -----------------------------------------------------------------------------
# Core
# -----------------------------------------------------------------------------
DEBUG = env_bool("DEBUG", False)
ENVIRONMENT = os.environ.get("ENVIRONMENT", "development").strip().lower()

if ENVIRONMENT == "production" and DEBUG:
    raise ImproperlyConfigured("DEBUG must be False when ENVIRONMENT is production.")

# `python manage.py test` runs offline: see the overrides at the end of this file
TESTING = len(sys.argv) > 1 and sys.argv[1] == "test"

SECRET_KEY = os.environ.get("SECRET_KEY") or ("dev-only-insecure-key" if DEBUG or TESTING else "")
if not SECRET_KEY:
    raise ImproperlyConfigured("SECRET_KEY environment variable is required when DEBUG=False")


# -----------------------------------------------------------------------------
# Hosts / CSRF
# -----------------------------------------------------------------------------
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", [])

CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS", [])
CSRF_FAILURE_VIEW = "main.errors.csrf_failure"

# Number of reverse proxies in front of Django that append to X-Forwarded-For.
# Railway has one. See main/net.py.
TRUSTED_PROXY_COUNT = int(os.environ.get("TRUSTED_PROXY_COUNT", "1"))

# Path of the Django admin, without a leading slash
ADMIN_URL = os.environ.get("ADMIN_URL", "admin/").strip().strip("/") + "/"


# -----------------------------------------------------------------------------
# Apps / Middleware
# -----------------------------------------------------------------------------
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.sites",
    "django.contrib.sitemaps",
    "main",
    "authentication",
    "tools",
    "profil",
    "notifications",
    "history",
    "resources",
    "cookie_consent",
    "allauth",
    "allauth.account",
    "allauth.socialaccount",
    "allauth.socialaccount.providers.google",
    "anymail",
    "axes",
    "csp",
    "rest_framework",
    "django_filters",
    "corsheaders",
    "drf_spectacular",
    "linkcheck",
    "feedback",
    "platform_stats",
    "drf_spectacular_sidecar",  # Swagger UI and ReDoc files, served locally rather than from a CDN
    "api",
]

AUTH_USER_MODEL = "authentication.CustomUser"

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    # Adds CORS headers to /api/v1/ only (CORS_URLS_REGEX); must sit above CommonMiddleware
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "main.errors.ErrorPageMiddleware",
]

if not DEBUG:
    MIDDLEWARE.append("django.middleware.http.ConditionalGetMiddleware")

# Content-Security-Policy, report-only for now (see "Content-Security-Policy" below)
MIDDLEWARE.append("csp.middleware.CSPMiddleware")

# django-axes must be the last middleware
MIDDLEWARE.append("axes.middleware.AxesMiddleware")

AUTHENTICATION_BACKENDS = [
    # django-axes must be the first backend
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]


# -----------------------------------------------------------------------------
# URLs / WSGI / ASGI / Templates
# -----------------------------------------------------------------------------
ROOT_URLCONF = "main.urls"
WSGI_APPLICATION = "main.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [
            BASE_DIR / "templates",
            BASE_DIR / "authentication" / "templates",
        ],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "main.context_processors.legal",
                "cookie_consent.context_processors.consent",
            ],
        },
    },
]


# -----------------------------------------------------------------------------
# Database (unified db URL parsing for both development and production using Neon PostgreSQL)
# -----------------------------------------------------------------------------
database_url = os.getenv("DATABASE_URL", "").strip().strip("'\"")
if not database_url:
    if DEBUG or TESTING:
        # Build-time fallback so collectstatic can import settings
        database_url = "postgresql://placeholder:placeholder@localhost:5432/placeholder"
    else:
        raise ImproperlyConfigured("DATABASE_URL is required.")

DATABASES = {
    'default': dj_database_url.config(
        default=database_url,
        conn_max_age=600,
        conn_health_checks=True,
    )
}

# Neon's pooled endpoint (host contains "-pooler") runs PgBouncer in
# transaction mode, which can't keep server-side cursors open.
if "-pooler" in (urlparse(database_url).hostname or ""):
    DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"] = True

# -----------------------------------------------------------------------------
# Cloudinary Configuration
# -----------------------------------------------------------------------------

if os.getenv("CLOUDINARY_URL"):
    cloudinary.reset_config()  # cloudinary reads CLOUDINARY_URL on import, before .env was loaded
    cloudinary.config(secure=True)


# -----------------------------------------------------------------------------
# Password Validation
# -----------------------------------------------------------------------------
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 8},
    },
    {"NAME": "authentication.validators.CustomPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]


# -----------------------------------------------------------------------------
# Allauth
# -----------------------------------------------------------------------------
SITE_ID = int(os.environ.get("SITE_ID", "1"))

ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*", "password1*", "password2*"]
ACCOUNT_EMAIL_VERIFICATION = "none"
ACCOUNT_UNIQUE_EMAIL = True
ACCOUNT_USER_MODEL_USERNAME_FIELD = None
ACCOUNT_USER_DISPLAY = lambda user: user.email
ACCOUNT_DEFAULT_HTTP_PROTOCOL = "http" if DEBUG else "https"

GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()

SOCIALACCOUNT_PROVIDERS = {
    "google": {
        "SCOPE": ["profile", "email"],
        "AUTH_PARAMS": {"access_type": "online"},
        "EMAIL_AUTHENTICATION": True,
        "EMAIL_AUTHENTICATION_AUTO_CONNECT": True,
    }
}

if GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET:
    SOCIALACCOUNT_PROVIDERS["google"]["APP"] = {
        "client_id": GOOGLE_CLIENT_ID,
        "secret": GOOGLE_CLIENT_SECRET,
    }
elif DEBUG:
    # This helps you see why it's failing in your terminal
    import warnings
    warnings.warn("GOOGLE_CLIENT_ID or GOOGLE_CLIENT_SECRET missing from environment. Google login will fail.")

SOCIALACCOUNT_STORE_TOKENS = False
SOCIALACCOUNT_EMAIL_VERIFICATION = "none"
SOCIALACCOUNT_AUTO_SIGNUP = True
SOCIALACCOUNT_LOGIN_ON_GET = False  # the Google buttons POST, with a CSRF token
SOCIALACCOUNT_ADAPTER = "authentication.adapters.CustomSocialAccountAdapter"

TOOL_FLAG_EMAIL = os.environ.get("TOOL_FLAG_EMAIL", "")

# Public submissions ("Suggest a tool or resource", docs/SUBMISSIONS.md).
# The official inbox gets every new submission; the triage addresses (comma
# separated) are copied in: organism-specific tools go to one curator,
# general-use tools and resources to another. Empty values send nothing.
SUBMISSIONS_INBOX_EMAIL = os.environ.get("SUBMISSIONS_INBOX_EMAIL", "").strip()
SUBMISSIONS_CC_ORGANISM_TOOLS = env_list("SUBMISSIONS_CC_ORGANISM_TOOLS", [])
SUBMISSIONS_CC_OTHER = env_list("SUBMISSIONS_CC_OTHER", [])
# Storage limits for files uploaded with suggestions (feedback/uploads.py)
SUBMISSION_UPLOAD_USER_DAILY_MB = int(os.getenv("SUBMISSION_UPLOAD_USER_DAILY_MB", "20"))
SUBMISSION_UPLOAD_TOTAL_MB = int(os.getenv("SUBMISSION_UPLOAD_TOTAL_MB", "500"))


# -----------------------------------------------------------------------------
# Legal pages, consent and analytics
# -----------------------------------------------------------------------------
# Version of the Terms a user accepts at sign-up (stored on the user)
LEGAL_TERMS_VERSION = "0.6"
# Changing this shows the cookie dialog again to everyone
COOKIE_POLICY_VERSION = "1.0"

LEGAL_ENTITY_NAME = os.environ.get("LEGAL_ENTITY_NAME", "").strip() or "Helix Biogen Institute"
LEGAL_ADDRESS = os.environ.get("LEGAL_ADDRESS", "").strip()  # street part; "Ogbomoso, ..." is always shown
CONTACT_EMAIL = os.environ.get("CONTACT_EMAIL", "").strip() or "amrtool344@gmail.com"
HOSTING_REGION = os.environ.get("HOSTING_REGION", "").strip()
DATABASE_REGION = os.environ.get("DATABASE_REGION", "").strip()
ANALYTICS_REGION = os.environ.get("ANALYTICS_REGION", "").strip()
LEGAL_LAST_UPDATED = os.environ.get("LEGAL_LAST_UPDATED", "").strip()

# Umami analytics (free Umami Cloud plan, no API key) loads only after a
# visitor accepts analytics. Unset uses AMRx Hub's site; set either variable to
# an empty value to turn analytics off and show the essential-cookies-only notice.
UMAMI_WEBSITE_ID = os.environ.get("UMAMI_WEBSITE_ID", "b75272af-3a89-407e-a48a-e776fa875521").strip()
UMAMI_SCRIPT_URL = os.environ.get("UMAMI_SCRIPT_URL", "https://cloud.umami.is/script.js").strip()

# -----------------------------------------------------------------------------
# Content-Security-Policy (django-csp), REPORT-ONLY
# -----------------------------------------------------------------------------
# Browsers block nothing yet: they report what this policy *would* block to
# /csp-report/, which logs each report (search Railway's logs for "CSP
# violation"). Once a week of reports shows only expected sources, rename the
# setting to CONTENT_SECURITY_POLICY to enforce it.
_umami = urlparse(UMAMI_SCRIPT_URL)
UMAMI_ORIGIN = f"{_umami.scheme}://{_umami.netloc}" if _umami.scheme and _umami.netloc else None
_analytics = [UMAMI_ORIGIN] if UMAMI_ORIGIN else []
# Umami Cloud loads its script from cloud.umami.is but sends events to gateway.umami.is
_analytics_connect = _analytics + (["https://gateway.umami.is"] if _umami.netloc == "cloud.umami.is" else [])

CONTENT_SECURITY_POLICY_REPORT_ONLY = {
    "DIRECTIVES": {
        "default-src": ["'self'"],
        # 'unsafe-inline' until the inline <script>/<style> blocks move into files
        "script-src": ["'self'", "'unsafe-inline'", *_analytics],
        "style-src": ["'self'", "'unsafe-inline'"],
        "img-src": ["'self'", "data:", "https://res.cloudinary.com"],
        "font-src": ["'self'", "data:"],
        "connect-src": ["'self'", *_analytics_connect],
        "frame-src": ["https://www.youtube.com", "https://www.youtube-nocookie.com"],
        "form-action": ["'self'", "https://accounts.google.com"],
        "frame-ancestors": ["'none'"],
        "base-uri": ["'self'"],
        "object-src": ["'none'"],
        "report-uri": ["/csp-report/"],
    },
}


# -----------------------------------------------------------------------------
# I18N / TZ
# -----------------------------------------------------------------------------
LANGUAGE_CODE = "en-ng"
TIME_ZONE = "Africa/Lagos"
USE_I18N = True
USE_TZ = True


# ---------------------------------------------------------------------------
# Static / Media
# ---------------------------------------------------------------------------
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]

if os.getenv("CLOUDINARY_URL"):
    STORAGES = {
        "default": {
            "BACKEND": "cloudinary_storage.storage.MediaCloudinaryStorage",
        },
        "staticfiles": {
            "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
        },
    }
else:
    STORAGES = {
        "default": {
            "BACKEND": "django.core.files.storage.FileSystemStorage",
        },
        "staticfiles": {
            "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
        },
    }

MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"


# -----------------------------------------------------------------------------
# Session / Security
# -----------------------------------------------------------------------------
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGIN_REDIRECT_URL = "/"
LOGIN_URL = "/auth/"
LOGOUT_REDIRECT_URL = "/auth/"

PASSWORD_RESET_TIMEOUT = 1500
EMAIL_VERIFICATION_TIMEOUT = 60 * 60 * 24

SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# Tool owners still see that visitors came from AMRx Hub, but not the full URL
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"

SESSION_COOKIE_SAMESITE = "Lax"
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
# Not cached_db: the default cache is private to each Gunicorn worker, so a
# worker could read an old copy of a session that another worker had changed
SESSION_ENGINE = "django.contrib.sessions.backends.db"
SESSION_COOKIE_DOMAIN = os.environ.get("SESSION_COOKIE_DOMAIN", None)

CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = True

if not DEBUG:
    SECURE_SSL_REDIRECT = True
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # Start low. Raise to 31536000 (one year) once HTTPS is confirmed working.
    SECURE_HSTS_SECONDS = int(os.environ.get("SECURE_HSTS_SECONDS", "3600"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = False
    SECURE_HSTS_PRELOAD = False


# -----------------------------------------------------------------------------
# Login attempt limits (django-axes)
# -----------------------------------------------------------------------------
# Lock an email + IP pair for 30 minutes after 5 failed logins. Covers the
# site's login forms, allauth and the admin.
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = timedelta(minutes=30)
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_USERNAME_FORM_FIELD = "email"
# The admin login form names the field "username"; this reads either
AXES_USERNAME_CALLABLE = "authentication.utils.axes_username"
AXES_RESET_ON_SUCCESS = True
AXES_CLIENT_IP_CALLABLE = "main.net.client_ip"  # trusts TRUSTED_PROXY_COUNT proxies
AXES_LOCKOUT_CALLABLE = "main.errors.lockout"


# -----------------------------------------------------------------------------
# Email
# -----------------------------------------------------------------------------
USE_SMTP_IN_DEV = env_bool("USE_SMTP_IN_DEV", False)
BREVO_API_KEY = os.environ.get("BREVO_API_KEY", "").strip()

if not TESTING and (USE_SMTP_IN_DEV or ENVIRONMENT == "production"):
    if not BREVO_API_KEY:
        raise ImproperlyConfigured("BREVO_API_KEY is required when using the Brevo email backend.")
    EMAIL_BACKEND = "anymail.backends.brevo.EmailBackend"
else:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

ANYMAIL = {
    "BREVO_API_KEY": os.environ.get("BREVO_API_KEY"),
}

DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "")
EMAIL_TIMEOUT = int(os.environ.get("EMAIL_TIMEOUT", "5"))
# main/mail.py sends after the response, in a background thread
SEND_EMAIL_IN_BACKGROUND = True

# -----------------------------------------------------------------------------
# Celery / Cache
# -----------------------------------------------------------------------------
CELERY_BROKER_URL = os.environ.get("CELERY_BROKER_URL", "memory://")
CELERY_RESULT_BACKEND = os.environ.get("CELERY_RESULT_BACKEND", "cache")
CELERY_CACHE_BACKEND = os.environ.get("CELERY_CACHE_BACKEND", "memory")
CELERY_TASK_ALWAYS_EAGER = env_bool("CELERY_TASK_ALWAYS_EAGER", True)
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = TIME_ZONE

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
    }
}
# Data every Gunicorn worker must see: rate limits and de-duplication.
# The table is created by migration main/0010 (or `python manage.py createcachetable`).
CACHES["shared"] = {
    "BACKEND": "django.core.cache.backends.db.DatabaseCache",
    "LOCATION": "amrx_shared_cache",
    # The default (300) makes Django cull a third of the rows when full, which
    # would drop today's click salt and live rate-limit counters.
    "OPTIONS": {"MAX_ENTRIES": 100000},
}
# The public API's throttle counters and cached responses. Kept apart from
# "shared" so a flood of cached API pages can never make Django cull the site's
# rate-limit counters or click salt. The table is created by migration
# api/0001 (or `python manage.py createcachetable`).
CACHES["api"] = {
    "BACKEND": "django.core.cache.backends.db.DatabaseCache",
    "LOCATION": "amrx_api_cache",
    "OPTIONS": {"MAX_ENTRIES": 50000},
}


# -----------------------------------------------------------------------------
# Public API (/api/v1/, the `api` app)
# -----------------------------------------------------------------------------
# Public address of the site, used for each record's `page_url` in the API and
# the catalogue export. Set it on staging so links point at staging.
SITE_BASE_URL = (
    os.environ.get("SITE_BASE_URL", "").strip().rstrip("/")
    or "https://amrxhub.helixbiogeninstitute.org"
)

API_CACHE_ALIAS = "api"
API_CACHE_SECONDS = 600
EXPORT_CACHE_SECONDS = 60 * 60  # /api/v1/export/latest.*

REST_FRAMEWORK = {
    # Rates for the API's throttles (api/throttling.py), per client IP
    "DEFAULT_THROTTLE_RATES": {
        "api_burst": os.environ.get("API_THROTTLE_BURST", "").strip() or "60/minute",
        "api_sustained": os.environ.get("API_THROTTLE_SUSTAINED", "").strip() or "5000/day",
    },
    # The throttles identify clients by X-Real-IP, which Railway's edge sets.
    # Without that header DRF falls back to REMOTE_ADDR; 0 stops it ever
    # trusting the client-supplied X-Forwarded-For.
    "NUM_PROXIES": 0,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
}

# Licence of the catalogue metadata served by the API and the bulk export.
# Not decided yet (CC0 or CC BY 4.0). The schema, docs/API.md (checked by a
# test) and the export all read it from here, so change it only here. It is
# deliberately not an environment variable: the committed openapi.yaml, docs
# and export files must match what the live site says.
METADATA_LICENCE = "To be confirmed"

API_VERSION = "v1"

# OpenAPI schema (drf-spectacular). openapi.yaml at the repository root is
# generated from this; api/tests_schema.py fails if it is out of date.
SPECTACULAR_SETTINGS = {
    "TITLE": "AMRx Hub API",
    "DESCRIPTION": (
        "Read-only access to the AMRx Hub catalogue of antimicrobial resistance (AMR) "
        "tools and resources. No key is needed. Requests are rate limited per IP address; "
        "see docs/API.md for limits, examples and the licence for the metadata."
    ),
    "VERSION": API_VERSION,
    # Fixed values, not CONTACT_EMAIL / SITE_BASE_URL, so openapi.yaml is the same everywhere
    "CONTACT": {"name": "AMRx Hub", "email": "amrtool344@gmail.com", "url": "https://amrxhub.helixbiogeninstitute.org"},
    "LICENSE": {"name": f"Metadata licence: {METADATA_LICENCE}"},
    "SCHEMA_PATH_PREFIX": r"/api/v1",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": False,
    "SWAGGER_UI_DIST": "SIDECAR",
    "SWAGGER_UI_FAVICON_HREF": "SIDECAR",
    "REDOC_DIST": "SIDECAR",
}

# CORS (django-cors-headers): any site may read the API from a browser, without
# cookies. No other path gets CORS headers.
CORS_URLS_REGEX = r"^/api/v1/.*$"
CORS_ALLOW_ALL_ORIGINS = True
CORS_ALLOW_METHODS = ["GET", "OPTIONS"]
CORS_ALLOW_CREDENTIALS = False


# -----------------------------------------------------------------------------
# Link checker (`manage.py check_links`, docs/LINK_CHECKER.md)
# -----------------------------------------------------------------------------
# The About page tells site owners who is checking their links, so it is always
# the live site's, even when the checker runs elsewhere
LINK_CHECK_USER_AGENT = (
    os.environ.get("LINK_CHECK_USER_AGENT", "").strip()
    or "AMRxHub-LinkChecker/1.0 (+https://amrxhub.helixbiogeninstitute.org/about/)"
)
LINK_CHECK_CONNECT_TIMEOUT = env_number("LINK_CHECK_CONNECT_TIMEOUT", 10)  # seconds
LINK_CHECK_READ_TIMEOUT = env_number("LINK_CHECK_READ_TIMEOUT", 20)  # seconds
LINK_CHECK_WORKERS = env_number("LINK_CHECK_WORKERS", 4, int)  # sites checked in parallel
LINK_CHECK_HOST_DELAY = env_number("LINK_CHECK_HOST_DELAY", 2)  # seconds between links on one site
LINK_CHECK_RETRY_DELAY = env_number("LINK_CHECK_RETRY_DELAY", 60)  # seconds before trying broken links again
LINK_CHECK_RETENTION_DAYS = env_number("LINK_CHECK_RETENTION_DAYS", 180, int)
# Change nothing if more than this share of links is broken: the fault is probably ours
LINK_CHECK_ABORT_RATIO = env_number("LINK_CHECK_ABORT_RATIO", 0.2)
LINK_CHECK_STRIKES = max(1, env_number("LINK_CHECK_STRIKES", 2, int))  # weekly failures before a record is flagged
LINK_CHECK_REPORT_EMAILS = env_list("LINK_CHECK_REPORT_EMAILS", [])


# -----------------------------------------------------------------------------
# Logging
# -----------------------------------------------------------------------------
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "console": {"class": "logging.StreamHandler"},
    },
    "loggers": {
        "django.request": {
            "handlers": ["console"],
            "level": "ERROR",
            "propagate": True,
        },
        "django.mail": {
            "handlers": ["console"],
            "level": "DEBUG",
            "propagate": True,
        },
        "django.security": {
            "handlers": ["console"],
            "level": "DEBUG",
            "propagate": True,
        },
        "csp": {
            "handlers": ["console"],
            "level": "WARNING",
            "propagate": False,
        },
    },
}


# -----------------------------------------------------------------------------
# Tests: never touch Neon, Cloudinary or Brevo
# -----------------------------------------------------------------------------
if TESTING:
    if env_bool("TEST_USE_DATABASE_URL"):
        # CI runs tests on a throwaway Postgres container. Tests create and drop
        # databases, so refuse any host that isn't local before connecting.
        # RuntimeError because manage.py swallows ImproperlyConfigured at startup.
        if DATABASES["default"].get("HOST") not in {"localhost", "127.0.0.1"}:
            raise RuntimeError("TEST_USE_DATABASE_URL only allows a local database.")
    else:
        DATABASES = {
            "default": {
                "ENGINE": "django.db.backends.sqlite3",
                "NAME": BASE_DIR / "test_db.sqlite3",  # tests use an in-memory copy
            }
        }
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
    }
    MEDIA_ROOT = Path(tempfile.gettempdir()) / "amrxhub-test-media"
    EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    LINK_CHECK_HOST_DELAY = LINK_CHECK_RETRY_DELAY = 0
    LINK_CHECK_REPORT_EMAILS = []  # whatever .env says
    SUBMISSIONS_INBOX_EMAIL, SUBMISSIONS_CC_ORGANISM_TOOLS, SUBMISSIONS_CC_OTHER = "", [], []
    LINK_CHECK_ABORT_RATIO, LINK_CHECK_STRIKES = 0.2, 2
    SEND_EMAIL_IN_BACKGROUND = False  # so tests can read mail.outbox
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    SECURE_SSL_REDIRECT = False
    SESSION_COOKIE_SECURE = False
    CSRF_COOKIE_SECURE = False

# I miss when i built this manually it was so fun to mess with code and debug for hours now its just me being asked to ship features for users who don't exist yet
# Anyway, this is the settings file for the Django project. It configures various aspects of the application, including environment variables, database connections, installed apps, middleware, authentication, email settings, caching, API settings, logging, and test configurations.
# Most of the early code mas been rewritten to be optimized and readable, anyway if you ever take you rtime to read this email me.
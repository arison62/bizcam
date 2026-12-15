# config/settings/base.py
"""
Configuration globale Django pour BizCam (Modular Monolith).
"""

import os
import re
from datetime import timedelta
from pathlib import Path

import environ
from inertia.settings import settings as inertia_settings

# ==============================================================================
# PATHS & ENVIRON
# ==============================================================================
BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env()
env.read_env(BASE_DIR / '.env')

DEBUG = env.bool('DEBUG', default=False)
SECRET_KEY = env.str('SECRET_KEY', default='dummy-key-for-dev')

# ==============================================================================
# CORE APPLICATIONS
# ==============================================================================
INSTALLED_APPS = [
    # Django Built-ins
    'daphne',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.postgres',
    
    # Third-party
    'channels',
    'pgtrigger',
    'huey.contrib.djhuey',
    'django_vite',
    'inertia',
    'ninja',
    'ninja_extra',
    'ninja_jwt',

    # BizCam Domains
    'apps.core',
    'apps.iam',
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "apps.core.middleware.CorrelationIdMiddleware",      
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "inertia.middleware.InertiaMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",

    # BizCam Context & Security
    "apps.iam.middleware.IAMSessionMiddleware",
    "apps.iam.middleware.UserContextMiddleware",
    "apps.iam.middleware.OrganizationContextMiddleware",
]

ROOT_URLCONF = 'configs.urls'
WSGI_APPLICATION = 'configs.wsgi.application'
ASGI_APPLICATION = 'configs.asgi.application'

INTERNAL_IPS = ["127.0.0.1", "localhost"]

# ==============================================================================
# DATABASE & CACHE
# ==============================================================================
if 'DATABASE_URL' in env:
    DATABASES = {'default': env.db()}
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }

CACHES = {
    'default': {
        'BACKEND': 'django.core.cache.backends.redis.RedisCache',
        'LOCATION': env.str('REDIS_URL_CACHE'),
    }
}

SESSION_ENGINE = env.str(
    "SESSION_ENGINE",
    default="django.contrib.sessions.backends.db",
)

IAM_SESSION_LIMITS = {
    "MAX_SESSIONS_PER_USER": env.int("IAM_MAX_SESSIONS_PER_USER", default=10),
    "MAX_SESSIONS_PER_DEVICE": env.int("IAM_MAX_SESSIONS_PER_DEVICE", default=3),
    "MAX_DEVICES_PER_USER": env.int("IAM_MAX_DEVICES_PER_USER", default=5),
    "OVERFLOW_STRATEGY": env.str("IAM_SESSION_OVERFLOW_STRATEGY", default="EVICT_OLDEST"),
}

IAM_ORG_CACHE = {
    "POSITIVE_TTL": env.int("SESSION_CACHE_POSITIVE_TTL", default=300),
    "VERSION": env.str("SESSION_CACHE_VERSION", default="v1"),
}

SILENCED_SYSTEM_CHECKS = ["auth.W004"]

# ==============================================================================
# AUTHENTICATION & IAM
# ==============================================================================
AUTH_USER_MODEL = 'iam.User'

AUTHENTICATION_BACKENDS = [
    'apps.iam.auth_backend.EmailOrPhoneModelBackend',
    'django.contrib.auth.backends.ModelBackend',
]

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

NINJA_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=30),
    'REFRESH_TOKEN_LIFETIME': timedelta(days=7),
    'ROTATE_REFRESH_TOKENS': False,
    'BLACKLIST_AFTER_ROTATION': False,
    "AUTH_HEADER_TYPES": ("Bearer",),
    "AUTH_HEADER_NAME": "HTTP_AUTHORIZATION",
    'USER_ID_FIELD': 'id',
    'USER_ID_CLAIM': 'user_id',
    'USER_AUTHENTICATION_RULE': 'ninja_jwt.authentication.default_user_authentication_rule',
    'AUTH_TOKEN_CLASSES': ('ninja_jwt.tokens.AccessToken',),
    'TOKEN_TYPE_CLAIM': 'token_type',
    'JTI_CLAIM': 'jti',
}

# ==============================================================================
# BACKGROUND TASKS & WEBSOCKETS (HUEY & CHANNELS)
# ==============================================================================
HUEY = {
    'huey_class': 'huey.RedisHuey',
    'name': 'huey',
    'results': True,
    'store_none': False,
    'immediate': False,
    'utc': True,
    'blocking': True,
    'url': env.str('REDIS_URL_HUEY'),
}

CHANNEL_LAYERS = {
    'default': {
        'BACKEND': 'channels_redis.core.RedisChannelLayer',
        'CONFIG': {
            "hosts": [env.str('REDIS_URL_CHANNELS', default='redis://127.0.0.1:6379/0')],
        },
    },
}

# ==============================================================================
# INTERNATIONALIZATION
# ==============================================================================
LANGUAGE_CODE = 'fr-FR'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

# ==============================================================================
# STATIC, MEDIA & VITE / INERTIA
# ==============================================================================
STATIC_URL = 'static/'
STATIC_ROOT = BASE_DIR / 'staticfiles'

MEDIA_URL = '/media/'
MEDIA_ROOT = BASE_DIR / "media"

DJANGO_VITE_ASSETS_PATH = BASE_DIR / "frontend" / "dist"
STATICFILES_DIRS = [
    DJANGO_VITE_ASSETS_PATH,
    BASE_DIR / "static"
]

INERTIA_LAYOUT = "inertia_base.html"
INERTIA_SSR_URL = inertia_settings.INERTIA_SSR_URL
INERTIA_SSR_ENABLED = inertia_settings.INERTIA_SSR_ENABLED
INERTIA_JSON_ENCODER = inertia_settings.INERTIA_JSON_ENCODER

def immutable_file_test(path, url):
    return re.match(r"^.+[.-][0-9a-zA-Z_-]{8,12}\..+$", url)

WHITENOISE_IMMUTABLE_FILE_TEST = immutable_file_test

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

# ==============================================================================
# FILE STORAGE & PROFILES
# ==============================================================================
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {
            "location": MEDIA_ROOT,
            "base_url": MEDIA_URL,
        },
    },
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
    },
    "avatars": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {
            "location": MEDIA_ROOT / "avatars",
            "base_url": f"{MEDIA_URL}avatars/",
        },
    },
    "documents": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {
            "location": MEDIA_ROOT / "documents",
            "base_url": f"{MEDIA_URL}documents/",
        },
    },
}

BIZCAM_FILE_PROFILES = {
    "avatars": {
        "STORAGE": "avatars",
        "MAX_SIZE": 2 * 1024 * 1024,
        "ALLOWED_MIME_TYPES": {"image/jpeg", "image/png", "image/webp"},
        "IS_PUBLIC": True,
        "URL_MODE": "direct",
    },
    "documents": {
        "STORAGE": "documents",
        "MAX_SIZE": 10 * 1024 * 1024,
        "ALLOWED_MIME_TYPES": None,
        "IS_PUBLIC": False,
        "URL_MODE": "proxy",
    },
    "product-photos": {
        "STORAGE": "documents",
        "MAX_SIZE": 5 * 1024 * 1024,
        "ALLOWED_MIME_TYPES": {"image/jpeg", "image/png", "image/webp"},
        "IS_PUBLIC": True,
        "URL_MODE": "direct",
    },
}

BIZCAM_FILE_ANTIVIRUS = {
    "BACKEND": "apps.core.files.security.antivirus.ClamdVirusScanner",
    "OPTIONS": {
        "socket": env.str("BIZCAM_CLAMAV_SOCKET", default="unix"),
        "path": env.str("BIZCAM_CLAMAV_SOCKET_PATH", default="/var/run/clamav/clamd.ctl"),
        "host": env.str("BIZCAM_CLAMAV_HOST", default="127.0.0.1"),
        "port": env.int("BIZCAM_CLAMAV_PORT", default=3310),
        "timeout": env.float("BIZCAM_CLAMAV_TIMEOUT", default=30.0),
    },
}

# ==============================================================================
# LOGGING
# ==============================================================================
LOG_LEVEL = env.str('LOG_LEVEL', default='INFO').upper()
LOG_FILE_PATH = env.str('LOG_FILE_PATH', default=None) # type: ignore

formatter = 'simple' if DEBUG else 'verbose'
handlers = ['console']
if LOG_FILE_PATH:
    handlers.append('file')

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'simple': {
            '()': 'django.utils.log.ServerFormatter',
            'format': '[{server_time}] {levelname} {message}',
            'style': '{',
        },
        'verbose': {
            'format': '{asctime} {levelname} {name} {module}.{funcName}:{lineno} {message}',
            'style': '{',
            'datefmt': '%Y-%m-%d %H:%M:%S',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': formatter,
            'level': LOG_LEVEL,
        },
    },
    'root': {
        'handlers': handlers,
        'level': LOG_LEVEL,
    },
    'loggers': {
        'django': {
            'handlers': handlers,
            'level': LOG_LEVEL,
            'propagate': False,
        },
        'app': {
            'handlers': handlers,
            'level': LOG_LEVEL,
            'propagate': False,
        },
    }
}

if LOG_FILE_PATH:
    LOGGING['handlers']['file'] = {
        'class': 'logging.handlers.RotatingFileHandler',
        'filename': LOG_FILE_PATH,
        'maxBytes': 1024 * 1024 * 5,
        'backupCount': 5,
        'formatter': formatter,
        'level': LOG_LEVEL,
    }
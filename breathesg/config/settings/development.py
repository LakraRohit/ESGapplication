"""
Development settings.

Reads DATABASE_URL from the environment (via .env file loaded by python-dotenv).
"""
import os
from pathlib import Path

from dotenv import load_dotenv

from .base import *  # noqa: F401, F403

# Load .env file from the project root (breathesg/)
BASE_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(BASE_DIR / '.env')

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = True

SECRET_KEY = os.environ.get('SECRET_KEY', 'dev-insecure-secret-key-change-me')

ALLOWED_HOSTS = os.environ.get('ALLOWED_HOSTS', 'localhost,127.0.0.1').split(',')

# Database — parse DATABASE_URL if provided, otherwise fall back to individual vars
DATABASE_URL = os.environ.get('DATABASE_URL')

if DATABASE_URL:
    # Simple DATABASE_URL parser: postgres://user:password@host:port/dbname
    import urllib.parse

    parsed = urllib.parse.urlparse(DATABASE_URL)
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': parsed.path.lstrip('/'),
            'USER': parsed.username or 'postgres',
            'PASSWORD': parsed.password or '',
            'HOST': parsed.hostname or 'localhost',
            'PORT': str(parsed.port or 5432),
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.postgresql',
            'NAME': os.environ.get('DB_NAME', 'breathesg_dev'),
            'USER': os.environ.get('DB_USER', 'postgres'),
            'PASSWORD': os.environ.get('DB_PASSWORD', ''),
            'HOST': os.environ.get('DB_HOST', 'localhost'),
            'PORT': os.environ.get('DB_PORT', '5432'),
        }
    }

# CORS — allow the Vite dev server
CORS_ALLOWED_ORIGINS = [
    'http://localhost:5173',
    'http://127.0.0.1:5173',
]

# Show full error details in development — extend base REST_FRAMEWORK config
from .base import REST_FRAMEWORK as _BASE_RF  # noqa: E402

REST_FRAMEWORK = {
    **_BASE_RF,
    'DEFAULT_RENDERER_CLASSES': [
        'rest_framework.renderers.JSONRenderer',
        'rest_framework.renderers.BrowsableAPIRenderer',
    ],
}

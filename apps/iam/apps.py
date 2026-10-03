# apps/iam/apps.py
"""
Configuration de l'application IAM.
"""

import logging

from django.apps import AppConfig

logger = logging.getLogger(__name__)


class IAMConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.iam"
    label = "iam"
    verbose_name = "Identity & Access Management"

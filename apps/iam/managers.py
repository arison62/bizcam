# apps/iam/managers.py
"""
Manager personnalisé pour le modèle User.
Garantit l'intégrité des données (email ou téléphone requis) lors de la création d'utilisateurs.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from django.contrib.auth.base_user import BaseUserManager
from django.contrib.auth.hashers import make_password

logger = logging.getLogger(__name__)


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(
        self,
        *,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        password: Optional[str] = None,
        **extra_fields: Any,
    ):
        if not email and not phone:
            raise ValueError("Un utilisateur doit posséder au moins un email ou un téléphone.")

        if email:
            email = self.normalize_email(email)
        user = self.model(email=email, phone=phone, **extra_fields)
        user.password = make_password(password)
        user.full_clean(exclude=["password"])
        user.save(using=self._db)
        return user

    def create_user(
        self,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        password: Optional[str] = None,
        **extra_fields: Any,
    ):
        """Crée un utilisateur standard."""
        extra_fields.setdefault("is_active", True)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email=email, phone=phone, password=password, **extra_fields)

    def create_superuser(
        self,
        email: Optional[str] = None,
        password: Optional[str] = None,
        **extra_fields: Any,
    ):
        """Crée un superutilisateur (utilisé par la commande createsuperuser)."""
        if not email:
            raise ValueError("La création d'un superutilisateur nécessite un email.")

        extra_fields.setdefault("is_active", True)
        extra_fields["is_superuser"] = True
        return self._create_user(email=email, password=password, **extra_fields)
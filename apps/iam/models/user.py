# apps/iam/models/user.py
"""Modèle de l'identité globale (User). Ne dépend d'aucun tenant."""

from __future__ import annotations

import logging

from django.contrib.auth.base_user import AbstractBaseUser
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.core.models import BizcamBaseModel
from apps.iam.managers import UserManager

logger = logging.getLogger(__name__)


class User(AbstractBaseUser, BizcamBaseModel):
    """Identité de l'utilisateur. Le RBAC métier remplace PermissionsMixin."""
    
    email = models.EmailField(max_length=255, null=True, blank=True)
    phone = models.CharField(max_length=50, null=True, blank=True)
    password = models.CharField(max_length=255, db_column="password_hash")
    last_login = models.DateTimeField(null=True, blank=True, db_column="last_login_at")

    first_name = models.CharField(max_length=100, null=True, blank=True)
    last_name = models.CharField(max_length=100, null=True, blank=True)
    avatar_file_id = models.UUIDField(null=True, blank=True)

    is_active = models.BooleanField(default=True)
    is_superuser = models.BooleanField(default=False)

    objects = UserManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    class Meta:
        db_table = "users"
        app_label = "iam"
        constraints = [
            models.UniqueConstraint(
                fields=["email"],
                condition=Q(email__isnull=False),
                name="uq_users_email_present",
            ),
            models.UniqueConstraint(
                fields=["phone"],
                condition=Q(phone__isnull=False),
                name="uq_users_phone_present",
            ),
        ]

    def __str__(self) -> str:
        return self.email or self.phone or str(self.id)

    def clean(self) -> None:
        super().clean()
        if not self.email and not self.phone:
            raise ValidationError("Un utilisateur doit posséder au moins un email ou un téléphone.")

    @property
    def full_name(self) -> str:
        return " ".join(p for p in (self.first_name, self.last_name) if p).strip()

    @property
    def is_staff(self) -> bool:
        return self.is_superuser

    def has_perm(self, perm, obj=None) -> bool:
        return self.is_active and self.is_superuser

    def has_perms(self, perm_list, obj=None) -> bool:
        return all(self.has_perm(perm, obj) for perm in perm_list)

    def has_module_perms(self, app_label) -> bool:
        return self.is_active and self.is_superuser
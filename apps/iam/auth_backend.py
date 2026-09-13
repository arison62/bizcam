"""
apps/iam/auth_backends.py — Email OR phone authentication backend.

Registered in AUTHENTICATION_BACKENDS before Django's ModelBackend (fallback).

Called by `django.contrib.auth.authenticate()`. Does not set any ContextVar:
it only verifies credentials. `AuthService.login()` is responsible for
creating Session/Device records and emitting events.
"""

from __future__ import annotations

from typing import Optional

from django.contrib.auth.backends import ModelBackend
from django.db.models import Q
from django.http import HttpRequest

from apps.iam.models import User


class EmailOrPhoneModelBackend(ModelBackend):
    """Authenticate by email or phone.

    `username` is the historical parameter name from ModelBackend; it carries
    any identifier form (email or phone here).
    """

    def authenticate(
        self,
        request: Optional[HttpRequest],
        username: Optional[str] = None,
        password: Optional[str] = None,
        **kwargs,
    ) -> Optional[User]:
        identifier = username or kwargs.get("email") or kwargs.get("phone")
        if identifier is None or password is None:
            return None

        try:
            user = User.objects.get(Q(email__iexact=identifier) | Q(phone=identifier))
        except User.DoesNotExist:
            # Equalize timing to prevent user enumeration.
            User().set_password(password)
            return None
        except User.MultipleObjectsReturned:
            # Can happen: one user's email may equal another user's phone.
            # Fail closed rather than picking arbitrarily.
            User().set_password(password)
            return None

        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
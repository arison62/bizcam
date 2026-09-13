"""
apps/iam/admin.py — Interface d'administration du domaine IAM/Organization.

`UserCreationForm`/`UserChangeForm` inchangés depuis la version précédente
(pas de champ `username`). Le reste est réécrit pour le modèle V2/V3:
`Organization` hiérarchique, `Role` avec `rank`/`is_system`,
`RoleAssignment` (plus de `Membership.role`).

Aucune donnée Highly Sensitive (section 26.4) dans un `list_display` :
`password`, `token_hash`, `secret_encrypted` restent absents des vues
liste, en lecture seule sous forme non exploitable, ou carrément exclus.
"""

from __future__ import annotations

from django import forms
from django.contrib import admin
from django.contrib.auth.forms import ReadOnlyPasswordHashField

from apps.iam.models import (
    Device,
    Membership,
    MFADevice,
    Organization,
    Permission,
    Role,
    RoleAssignment,
    Session,
    User,
)


# =============================================================================
# User — formulaires dédiés (pas de champ `username`)
# =============================================================================

class UserCreationForm(forms.ModelForm):
    password1 = forms.CharField(label="Mot de passe", widget=forms.PasswordInput)
    password2 = forms.CharField(label="Confirmation du mot de passe", widget=forms.PasswordInput)

    class Meta:
        model = User
        fields = ("email", "phone", "first_name", "last_name")

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("email") and not cleaned.get("phone"):
            raise forms.ValidationError("Un email ou un téléphone est requis.")
        p1, p2 = cleaned.get("password1"), cleaned.get("password2")
        if p1 and p2 and p1 != p2:
            raise forms.ValidationError("Les deux mots de passe ne correspondent pas.")
        return cleaned

    def save(self, commit: bool = True) -> User:
        user = super().save(commit=False)
        user.set_password(self.cleaned_data["password1"])
        if commit:
            user.save()
        return user


class UserChangeForm(forms.ModelForm):
    password = ReadOnlyPasswordHashField(
        label="Mot de passe",
        help_text=(
            "Les mots de passe ne sont jamais stockés en clair — utilisez "
            "le lien « changer le mot de passe » de cette page pour le modifier."
        ),
    )

    class Meta:
        model = User
        fields = (
            "email", "phone", "password", "first_name", "last_name",
            "avatar_file_id", "is_active", "is_superuser",
        )

    def clean_password(self):
        return self.initial.get("password")


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    form = UserChangeForm
    add_form = UserCreationForm

    list_display = ("email", "phone", "display_full_name", "is_active", "is_superuser", "created_at")
    list_filter = ("is_active", "is_superuser")
    search_fields = ("email", "phone", "first_name", "last_name")
    ordering = ("-created_at",)
    readonly_fields = ("id", "created_at", "updated_at", "last_login")

    fieldsets = (
        (None, {"fields": ("email", "phone", "password")}),
        ("Identité", {"fields": ("first_name", "last_name", "avatar_file_id")}),
        ("Statut", {"fields": ("is_active", "is_superuser")}),
        ("Horodatage", {"fields": ("last_login", "created_at", "updated_at")}),
    )
    add_fieldsets = (
        (None, {"classes": ("wide",), "fields": ("email", "phone", "first_name", "last_name", "password1", "password2")}),
    )

    @admin.display(description="Nom complet")
    def display_full_name(self, obj: User) -> str:
        return obj.full_name


# =============================================================================
# Organization
# =============================================================================

@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ("name", "kind", "status", "is_root_display", "parent", "root", "created_at")
    list_filter = ("kind", "status", "is_active")
    search_fields = ("name", "code")
    raw_id_fields = ("parent", "root", "created_by")
    readonly_fields = ("id", "root", "created_at", "updated_at")

    @admin.display(description="Racine ?", boolean=True)
    def is_root_display(self, obj: Organization) -> bool:
        return obj.is_root


# =============================================================================
# Permission / Role
# =============================================================================

@admin.register(Permission)
class PermissionAdmin(admin.ModelAdmin):
    list_display = ("code", "resource", "action", "platform_only", "is_active")
    list_filter = ("platform_only", "is_active")
    search_fields = ("code", "resource", "action")
    ordering = ("code",)


class RolePermissionInline(admin.TabularInline):
    model = Role.permissions.through
    extra = 0
    raw_id_fields = ("permission",)


@admin.register(Role)
class RoleAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "rank", "is_system", "is_active")
    list_filter = ("is_system", "is_active")
    search_fields = ("name",)
    raw_id_fields = ("organization", "created_by")
    inlines = [RolePermissionInline]

    def get_readonly_fields(self, request, obj=None):
        # Un rôle système est géré par la plateforme (code +
        # `bootstrap_iam`), jamais édité à la main en admin (section 68) —
        # évite une divergence silencieuse entre le code et la DB.
        base = ["id", "created_at", "updated_at"]
        if obj is not None and obj.is_system:
            return base + ["name", "organization", "rank", "is_system"]
        return base

    def get_inline_instances(self, request, obj=None):
        # Un rôle système : le tableau de permissions reste visible en
        # lecture (utile pour diagnostiquer), mais non éditable en ligne.
        inlines = super().get_inline_instances(request, obj)
        if obj is not None and obj.is_system:
            for inline in inlines:
                inline.max_num = 0
                inline.can_delete = False
        return inlines


# =============================================================================
# Membership / RoleAssignment
# =============================================================================

class RoleAssignmentInline(admin.TabularInline):
    model = RoleAssignment
    fk_name = "membership"
    extra = 0
    raw_id_fields = ("role", "organization", "created_by")
    readonly_fields = ("created_at",)


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = ("user", "organization", "status", "created_at")
    list_filter = ("status",)
    search_fields = ("user__email", "user__phone")
    raw_id_fields = ("user", "organization")
    inlines = [RoleAssignmentInline]


@admin.register(RoleAssignment)
class RoleAssignmentAdmin(admin.ModelAdmin):
    list_display = ("membership", "role", "organization", "propagate", "is_active_display", "expires_at")
    list_filter = ("propagate",)
    raw_id_fields = ("membership", "role", "organization", "created_by")
    readonly_fields = ("created_at",)

    @admin.display(description="Active ?", boolean=True)
    def is_active_display(self, obj: RoleAssignment) -> bool:
        return obj.is_active


# =============================================================================
# Device / Session / MFA — pas de secret en clair
# =============================================================================

@admin.register(Device)
class DeviceAdmin(admin.ModelAdmin):
    list_display = ("device_identifier", "user", "platform", "last_seen_at", "is_revoked")
    search_fields = ("device_identifier", "user__email", "user__phone")
    raw_id_fields = ("user",)


@admin.register(Session)
class SessionAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "device", "ip_address", "expires_at", "is_active")
    search_fields = ("user__email", "user__phone", "ip_address")
    raw_id_fields = ("user", "device")
    readonly_fields = ("token_hash", "created_at", "last_activity_at")


@admin.register(MFADevice)
class MFADeviceAdmin(admin.ModelAdmin):
    list_display = ("user", "is_active", "verified_at", "revoked_at")
    raw_id_fields = ("user",)
    exclude = ("secret_encrypted",)  # jamais affiché, même en lecture seule (section 26.4)

# apps/iam/auth/session_lifecycle.py
"""
Cycle de vie des sessions appuyé conjointement sur `django.contrib.sessions` (`SessionStore`)
et `DjangoSessionMeta` :
1. Aucun état utilisateur figé en session : `user` (`is_active`, `is_superuser`, `password` via
   `HASH_SESSION_KEY`) et `device` (`revoked_at`) sont systématiquement vérifiés à la résolution
   et au renouvellement (`resolve_session` & `verify_session_for_refresh`).
2. Quotas concurrents (`IAM_SESSION_LIMITS`) exécutés sous verrou transactionnel PostgreSQL
   (`pg_advisory_xact_lock`) avec stratégie `EVICT_OLDEST` (LRU) ou `REJECT` (409).
3. Compatible avec tous les moteurs `SESSION_ENGINE` (`db`, `cached_db`, `cache`).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import timedelta
from importlib import import_module
from typing import Optional, Type

from django.conf import settings
from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY
from django.contrib.sessions.backends.base import SessionBase
from django.contrib.sessions.backends.db import SessionStore as DBSessionStore
from django.db import connection, transaction
from django.db.models import Count, Q, QuerySet
from django.utils import timezone
from django.utils.crypto import constant_time_compare

from apps.core.exceptions import ConflictError, PermissionDeniedError
from apps.iam.auth.tokens import hash_refresh
from apps.iam.models.session import Device, DjangoSessionMeta
from apps.iam.models.user import User

ACTIVITY_THROTTLE_SECONDS = 300

DEFAULT_SESSION_LIMITS = {
    "MAX_SESSIONS_PER_USER": 10,
    "MAX_SESSIONS_PER_DEVICE": 3,
    "MAX_DEVICES_PER_USER": 5,
    "OVERFLOW_STRATEGY": "EVICT_OLDEST",
}


def get_session_store_class() -> Type[SessionBase]:
    """Retourne la classe `SessionStore` configurée dans `settings.SESSION_ENGINE`."""
    engine = import_module(settings.SESSION_ENGINE)
    return engine.SessionStore


def get_session_store(session_key: Optional[str] = None) -> SessionBase:
    """Instancie dynamiquement le `SessionStore` configuré dans `settings.SESSION_ENGINE`."""
    store_cls = get_session_store_class()
    return store_cls(session_key=session_key)


def _uses_db_session_table() -> bool:
    """Indique si le moteur de session actif persiste ses entrées dans la table `django_session`."""
    try:
        return issubclass(get_session_store_class(), DBSessionStore)
    except Exception:
        return False


def normalize_sid(raw_sid: str | uuid.UUID) -> str:
    """Normalise un identifiant de session en chaîne hexadécimale de 32 caractères."""
    return uuid.UUID(str(raw_sid)).hex


@dataclass(slots=True)
class ResolvedSession:
    """Objet de session résolu et vérifié (`SessionStore` + `DjangoSessionMeta` + `User` + `Device`)."""

    session_key: str
    user: User
    device_id: Optional[uuid.UUID]
    store: SessionBase

    @property
    def id(self) -> uuid.UUID:
        return uuid.UUID(self.session_key)

    @property
    def session_id(self) -> uuid.UUID:
        return uuid.UUID(self.session_key)

    @property
    def user_id(self) -> uuid.UUID:
        return self.user.id

    @property
    def is_valid(self) -> bool:
        return True


def _session_lifetime() -> timedelta:
    age_seconds = getattr(settings, "SESSION_COOKIE_AGE", 7 * 24 * 3600)
    return timedelta(seconds=age_seconds)


def _acquire_user_session_lock(user_id: uuid.UUID) -> None:
    """Verrou transactionnel PostgreSQL pour sérialiser l'application des quotas par utilisateur."""
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s))",
            [f"iam:session_limit:{user_id}"],
        )


def _enforce_session_limits(user_id: uuid.UUID, device_id: uuid.UUID) -> None:
    """
    Applique les quotas `IAM_SESSION_LIMITS` avant création d'une nouvelle session.
    Stratégies : `EVICT_OLDEST` (évince par `last_activity_at` croissant) ou `REJECT` (409).
    """
    cfg = {**DEFAULT_SESSION_LIMITS, **getattr(settings, "IAM_SESSION_LIMITS", {})}
    max_per_user = cfg.get("MAX_SESSIONS_PER_USER")
    max_per_device = cfg.get("MAX_SESSIONS_PER_DEVICE")
    max_devices = cfg.get("MAX_DEVICES_PER_USER")
    strategy = str(cfg.get("OVERFLOW_STRATEGY", "EVICT_OLDEST")).upper()

    if not any(v and v > 0 for v in (max_per_user, max_per_device, max_devices)):
        return

    _acquire_user_session_lock(user_id)

    active_rows = list(
        get_active_sessions_by_user_id(user_id)
        .order_by("last_activity_at")
        .values("session_key", "device_id", "last_activity_at")
    )
    evict_keys: set[str] = set()

    def _evict_or_reject(keys: list[str], reason: str) -> None:
        if strategy == "REJECT":
            raise ConflictError(reason)
        evict_keys.update(keys)

    # 1. Quota par appareil
    if max_per_device and max_per_device > 0:
        dev_rows = [r for r in active_rows if r["device_id"] == device_id]
        overflow = len(dev_rows) - max_per_device + 1
        if overflow > 0:
            _evict_or_reject(
                [r["session_key"] for r in dev_rows[:overflow]],
                "Nombre maximal de sessions atteint pour cet appareil.",
            )

    # 2. Quota d'appareils distincts par utilisateur
    if max_devices and max_devices > 0:
        remaining = [r for r in active_rows if r["session_key"] not in evict_keys]
        device_last_seen: dict[uuid.UUID, object] = {}
        for r in remaining:
            did = r["device_id"]
            if did is not None:
                device_last_seen[did] = r["last_activity_at"]
        if device_id not in device_last_seen and len(device_last_seen) >= max_devices:
            overflow_devices = len(device_last_seen) - max_devices + 1
            oldest_devices = [
                did
                for did, _ in sorted(device_last_seen.items(), key=lambda item: item[1])[
                    :overflow_devices
                ]
            ]
            keys_to_evict = [
                r["session_key"] for r in remaining if r["device_id"] in oldest_devices
            ]
            _evict_or_reject(
                keys_to_evict,
                "Nombre maximal d'appareils connectés atteint pour ce compte.",
            )

    # 3. Quota global de sessions par utilisateur
    if max_per_user and max_per_user > 0:
        remaining = [r for r in active_rows if r["session_key"] not in evict_keys]
        overflow = len(remaining) - max_per_user + 1
        if overflow > 0:
            _evict_or_reject(
                [r["session_key"] for r in remaining[:overflow]],
                "Nombre maximal de sessions actives atteint pour ce compte.",
            )

    for key in list(evict_keys):
        purge_session(key)


# ==============================================================================
# 1. Création, Mise à jour & Résolution stricte (`SessionStore` + `DjangoSessionMeta`)
# ==============================================================================


@transaction.atomic
def create_session(
    *,
    user: User,
    refresh_token: str,
    device: Device,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
    session_id: Optional[uuid.UUID] = None,
) -> DjangoSessionMeta:
    """
    Applique les quotas concurrents, puis crée la session dans `SessionStore`
    et son entrée dans `DjangoSessionMeta`.
    """
    _enforce_session_limits(user.id, device.id)

    now = timezone.now()
    expires_at = now + _session_lifetime()
    sid = (session_id or uuid.uuid4()).hex

    store = get_session_store(session_key=sid)
    store[SESSION_KEY] = str(user.id)
    store[BACKEND_SESSION_KEY] = "django.contrib.auth.backends.ModelBackend"
    store[HASH_SESSION_KEY] = user.get_session_auth_hash()
    store["iam_device_id"] = str(device.id)
    store["iam_refresh_hash"] = hash_refresh(refresh_token)
    store.set_expiry(expires_at)
    store.save(must_create=True)

    try:
        return DjangoSessionMeta.objects.create(
            session_key=sid,
            user_id=user.id,
            device_id=device.id,
            ip_address=ip_address,
            user_agent=user_agent,
            platform=device.platform,
            created_at=now,
            last_activity_at=now,
            expires_at=expires_at,
        )
    except Exception:
        store.delete()
        raise


def update_session_auth_hash(raw_sid: str | uuid.UUID, user: User) -> bool:
    """
    Met à jour `HASH_SESSION_KEY` dans le `SessionStore` de la session courante
    après un changement de mot de passe afin d'éviter sa purge à la requête suivante.
    """
    try:
        sid = normalize_sid(raw_sid)
    except (ValueError, TypeError):
        return False

    store = get_session_store(session_key=sid)
    data = store.load()
    if not data:
        return False

    store[HASH_SESSION_KEY] = user.get_session_auth_hash()
    store.save()
    return True


def _validate_store_and_meta(
    sid: str,
    *,
    force_touch: bool = False,
) -> Optional[tuple[SessionBase, dict, DjangoSessionMeta]]:
    """
    Valide conjointement `SessionStore(sid)`, `DjangoSessionMeta`, `user.is_active`,
    `HASH_SESSION_KEY` (temps constant) et la non-révocation du `Device`.
    Toute incohérence entraîne `purge_session(sid)` immédiat.
    """
    store = get_session_store(session_key=sid)
    data = store.load()
    if not data:
        DjangoSessionMeta.objects.filter(session_key=sid).delete()
        return None

    raw_uid = data.get(SESSION_KEY)
    if not raw_uid:
        purge_session(sid)
        return None

    try:
        user_id = uuid.UUID(str(raw_uid))
    except ValueError:
        purge_session(sid)
        return None

    now = timezone.now()
    meta = (
        DjangoSessionMeta.objects.select_related("user", "device")
        .filter(session_key=sid, user_id=user_id, expires_at__gt=now)
        .first()
    )
    if meta is None:
        store.delete()
        return None

    user = meta.user
    if user is None or not user.is_active:
        purge_session(sid)
        return None

    session_hash = str(data.get(HASH_SESSION_KEY) or "")
    if not session_hash or not constant_time_compare(session_hash, user.get_session_auth_hash()):
        purge_session(sid)
        return None

    raw_did = data.get("iam_device_id")
    if raw_did:
        try:
            store_device_id = uuid.UUID(str(raw_did))
        except ValueError:
            purge_session(sid)
            return None
        if meta.device_id != store_device_id:
            purge_session(sid)
            return None

    if meta.device_id is not None:
        if meta.device is None or meta.device.revoked_at is not None:
            purge_session(sid)
            return None

    elapsed = (now - meta.last_activity_at).total_seconds()
    if force_touch or elapsed >= ACTIVITY_THROTTLE_SECONDS:
        DjangoSessionMeta.objects.filter(session_key=sid).update(last_activity_at=now)
        meta.last_activity_at = now

    return store, data, meta


def resolve_session(raw_sid: str | uuid.UUID) -> Optional[ResolvedSession]:
    """Résout et valide une session sur requête HTTP (accès Bearer ou session Web)."""
    try:
        sid = normalize_sid(raw_sid)
    except (ValueError, TypeError):
        return None

    validated = _validate_store_and_meta(sid, force_touch=False)
    if validated is None:
        return None

    store, _, meta = validated
    return ResolvedSession(
        session_key=sid,
        user=meta.user,
        device_id=meta.device_id,
        store=store,
    )


def verify_session_for_refresh(
    refresh_token: str,
    raw_sid: str | uuid.UUID,
) -> Optional[ResolvedSession]:
    """
    Valide une session lors du renouvellement (`POST /auth/refresh`), vérifie
    `iam_refresh_hash` en temps constant et force la mise à jour de `last_activity_at`.
    """
    try:
        sid = normalize_sid(raw_sid)
    except (ValueError, TypeError):
        return None

    validated = _validate_store_and_meta(sid, force_touch=True)
    if validated is None:
        return None

    store, data, meta = validated
    expected_refresh_hash = str(data.get("iam_refresh_hash") or "")
    if not expected_refresh_hash or not constant_time_compare(
        expected_refresh_hash, hash_refresh(refresh_token)
    ):
        return None

    return ResolvedSession(
        session_key=sid,
        user=meta.user,
        device_id=meta.device_id,
        store=store,
    )


# ==============================================================================
# 2. Lecture & Révocation (Unitaire, par Utilisateur, par Appareil)
# ==============================================================================


def get_active_sessions_by_user_id(user_id: uuid.UUID) -> QuerySet[DjangoSessionMeta]:
    """
    Retourne les sessions réellement actives d'un utilisateur (non expirées,
    appareil non révoqué, et présentes dans le backend `SESSION_ENGINE`).
    """
    now = timezone.now()
    base_qs = (
        DjangoSessionMeta.objects.select_related("device")
        .filter(user_id=user_id, expires_at__gt=now)
        .filter(Q(device__isnull=True) | Q(device__revoked_at__isnull=True))
    )

    if _uses_db_session_table():
        from django.contrib.sessions.models import Session as DjangoSession

        active_keys = DjangoSession.objects.filter(expire_date__gt=now).values("session_key")
        return base_qs.filter(session_key__in=active_keys).order_by("-last_activity_at")

    candidate_keys = list(base_qs.values_list("session_key", flat=True))
    if not candidate_keys:
        return base_qs.none()

    store = get_session_store()
    alive_keys: list[str] = []
    stale_keys: list[str] = []
    for key in candidate_keys:
        if store.exists(key):
            alive_keys.append(key)
        else:
            stale_keys.append(key)

    if stale_keys:
        DjangoSessionMeta.objects.filter(session_key__in=stale_keys).delete()

    return base_qs.filter(session_key__in=alive_keys).order_by("-last_activity_at")


def get_sessions_by_user_id(
    user_id: uuid.UUID,
    *,
    active_only: bool = True,
) -> QuerySet[DjangoSessionMeta]:
    if active_only:
        return get_active_sessions_by_user_id(user_id)
    return (
        DjangoSessionMeta.objects.select_related("device")
        .filter(user_id=user_id)
        .order_by("-last_activity_at")
    )


def get_devices_by_user_id(
    user_id: uuid.UUID,
    *,
    include_revoked: bool = False,
) -> QuerySet[Device]:
    """Retourne les appareils annotés de leur nombre de sessions actives."""
    active_session_keys = get_active_sessions_by_user_id(user_id).values("session_key")
    devices = Device.objects.filter(user_id=user_id).annotate(
        active_sessions=Count(
            "session_meta",
            filter=Q(session_meta__session_key__in=active_session_keys),
        )
    )
    if not include_revoked:
        devices = devices.filter(revoked_at__isnull=True)
    return devices.order_by("-last_seen_at", "-created_at")


def purge_session(raw_sid: str | uuid.UUID) -> None:
    """Supprime la session dans `SessionStore` (DB + cache éventuel) et dans `DjangoSessionMeta`."""
    try:
        sid = normalize_sid(raw_sid)
    except (ValueError, TypeError):
        sid = str(raw_sid)
    get_session_store(session_key=sid).delete()
    DjangoSessionMeta.objects.filter(session_key=sid).delete()


def revoke_session_by_id(
    session_id: str | uuid.UUID,
    *,
    user_id: Optional[uuid.UUID] = None,
) -> Optional[uuid.UUID]:
    """
    Révoque une session par son ID.
    Vérifie la propriété si `user_id` est fourni (sinon `PermissionDeniedError`).
    """
    sid = normalize_sid(session_id)
    meta = DjangoSessionMeta.objects.filter(session_key=sid).values("user_id").first()
    if meta is None:
        get_session_store(session_key=sid).delete()
        return None

    owner_id: uuid.UUID = meta["user_id"]
    if user_id is not None and owner_id != user_id:
        raise PermissionDeniedError(
            "Vous ne pouvez pas révoquer la session d'un autre utilisateur."
        )

    purge_session(sid)
    return owner_id


def revoke_sessions_by_user_id(
    user_id: uuid.UUID,
    *,
    exclude_session_id: Optional[str | uuid.UUID] = None,
) -> int:
    """Supprime toutes les sessions d'un utilisateur (sauf `exclude_session_id` si précisé)."""
    qs = DjangoSessionMeta.objects.filter(user_id=user_id)
    if exclude_session_id is not None:
        qs = qs.exclude(session_key=normalize_sid(exclude_session_id))

    keys = list(qs.values_list("session_key", flat=True))
    for k in keys:
        get_session_store(session_key=k).delete()
    if keys:
        qs.delete()
    return len(keys)


def revoke_sessions_by_device_id(
    device_id: uuid.UUID,
    *,
    user_id: Optional[uuid.UUID] = None,
) -> int:
    """Révoque un appareil et purge immédiatement toutes ses sessions actives."""
    filters: dict[str, object] = {"id": device_id}
    if user_id is not None:
        filters["user_id"] = user_id

    device = Device.objects.filter(**filters).first()
    if device is None:
        return 0

    device.revoked_at = timezone.now()
    device.save(update_fields=["revoked_at"])

    qs = DjangoSessionMeta.objects.filter(device_id=device.id)
    keys = list(qs.values_list("session_key", flat=True))
    for k in keys:
        get_session_store(session_key=k).delete()
    if keys:
        qs.delete()
    return len(keys)
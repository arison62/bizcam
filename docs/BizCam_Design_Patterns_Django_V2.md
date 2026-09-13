# Cours : Design Patterns pour Applications Django Complexes
## Cas d'étude : Architecture BizCam (SaaS multi-tenant, modular monolith)

---

## Table des matières

1. [Philosophie architecturale](#1-philosophie-architecturale)
2. [Structure du projet](#2-structure-du-projet)
3. [Les DTOs avec Pydantic](#3-les-dtos-avec-pydantic)
4. [Accès aux données : ORM, QuerySets et Selectors](#4-accès-aux-données--orm-querysets-et-selectors)
5. [La couche Service](#5-la-couche-service)
6. [L'Event Bus métier](#6-levent-bus-métier)
7. [La couche API avec Django Ninja](#7-la-couche-api-avec-django-ninja)
8. [La couche Web : Templates & Django Inertia](#8-la-couche-web--templates--django-inertia)
9. [L'asynchrone et Huey](#9-lasynchrone-et-huey)
10. [La généricité : TypeVar, Generic et Type[T]](#10-la-généricité--typevar-generic-et-typet)
11. [Gérer les champs calculés et les annotations Django](#11-gérer-les-champs-calculés-et-les-annotations-django)
12. [Multi-tenant, autorisation applicative et sécurité](#12-multi-tenant-autorisation-applicative-et-sécurité)
13. [Exemple complet end-to-end](#13-exemple-complet-end-to-end)
14. [Anti-patterns & FAQ](#14-anti-patterns--faq)

---

## 1. Philosophie architecturale

### Le principe fondamental

**La logique métier ne vit ni dans les Views, ni dans les Models, ni dans les Serializers.** Elle vit dans des **Services** purs, réutilisables, testables unitairement.

Dans l'architecture BizCam (modular monolith), les frontières entre domaines sont strictes :

```
┌─────────────────────────────────────────────────────────────┐
│  Transport (HTTP, WebSocket, CLI, Celery, Huey)             │
│  → Views, API Endpoints, Commands, Tasks                    │
├─────────────────────────────────────────────────────────────┤
│  Contrats de données (DTOs / Schemas Pydantic)            │
├─────────────────────────────────────────────────────────────┤
│  Logique métier (Services)                                  │
│  → Orchestration, règles métier, émission d'événements      │
├─────────────────────────────────────────────────────────────┤
│  Accès données (ORM / QuerySets / Selectors)                 │
│  → Django ORM, requêtes réutilisables, sélections complexes │
├─────────────────────────────────────────────────────────────┤
│  Modèles Django + PostgreSQL                                │
│  → Multi-tenant, contraintes, audit, Outbox               │
└─────────────────────────────────────────────────────────────┘
```

### Règles d'or

| Couche | Responsabilité | Interdit |
|--------|---------------|----------|
| **ORM / QuerySet** | Persistance, composition de requêtes, préchargement, annotations | Logique métier, appels HTTP |
| **Selector** | Requête de lecture complexe ou multi-modèle réutilisable | Mutation métier, appels HTTP |
| **Service** | Logique métier, orchestration, validation, transactions, émission d'événements | `request`, `HttpResponse` |
| **DTO** | Transport de données typé, conversion Model→Struct | Logique métier, accès DB |
| **View/API** | Glue : valider entrée → appeler Service → formater sortie | Logique métier, requêtes ORM directes |
| **Event Bus** | Découplage par événements métiers typés | CRUD brut, cascades infinies |

### Frontières entre domaines (modular monolith)

```text
IAM
  └── ne connaît pas les détails de Sale

Sales
  └── ne manipule pas directement les tables internes de Stock

Stock
  └── réagit à des commandes / événements métier

Finance
  └── ne dépend pas de l'interface HTTP

Messaging
  └── ne dépend pas directement de l'implémentation de Sales
```

---

## 2. Structure du projet

```
bizcam/
├── apps/
│   ├── core/                          # Infrastructure partagée
│   │   ├── dtos.py                    # BaseDTO, PaginatedResult
│   │   ├── events/
│   │   │   └── base.py                # EventBus, BaseEvent
│   │   ├── exceptions.py              # BusinessError
│   │   ├── selectors/                  # Sélections techniques complexes si nécessaires
│   │   └── middleware.py              # Contexte de requête applicatif
│   │
│   ├── iam/
│   │   ├── models.py                  # User, Membership, Role, Permission, Session, Device, MFADevice
│   │   ├── schemas/
│   │   │   └── dtos.py
│   │   ├── selectors/
│   │   │   └── users.py
│   │   ├── services/
│   │   │   └── iam_service.py
│   │   ├── events.py                  # UserRegistered, UserDeactivated
│   │   ├── handlers/
│   │   │   └── iam_handlers.py
│   │   ├── api/
│   │   │   └── iam_api.py             # Router Ninja
│   │   ├── views/
│   │   │   ├── web_views.py
│   │   │   └── inertia_views.py
│   │   └── apps.py                    # Discovery EventBus
│   │
│   ├── catalog/                       # Product, Category, Tax
│   ├── crm/                           # Customer
│   ├── sales/                         # Sale (Aggregate Root), SaleLine
│   ├── inventory/                     # Stock, StockMovement, Warehouse
│   ├── finance/                       # Payment, Invoice, Refund
│   ├── notifications/                 # Notification, NotificationDelivery
│   └── sync/                          # MobileOperation, SyncConflict
│
├── api/                               # Point d'entrée Ninja global
│   └── api.py
├── config/
│   └── huey_config.py                 # PostgresHuey
├── templates/
└── manage.py
```

---

## 3. Les DTOs avec Pydantic

**Pourquoi Pydantic pour tous les DTOs ?**
- Une seule syntaxe pour Ninja, Inertia, et les Services
- Validation native, sérialisation JSON immédiate
- `from_attributes=True` permet la conversion depuis Django ORM

### Base commune avec Mixin `from_model`

```python
# apps/core/dtos.py
from typing import TypeVar, Generic, List, Optional, Type
from pydantic import BaseModel, ConfigDict
from django.db.models import Model, QuerySet

T = TypeVar("T", bound="BaseDTO")


class BaseDTO(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,       # Conversion depuis modèles Django
        populate_by_name=True,
        str_strip_whitespace=True,
    )

    @classmethod
    def from_model(cls: Type[T], instance: Optional[Model]) -> Optional[T]:
        """Conversion depuis un modèle Django.
        Overridez cette méthode pour les champs calculés."""
        if instance is None:
            return None
        return cls.model_validate(instance)

    @classmethod
    def from_queryset(cls: Type[T], queryset: QuerySet) -> List[T]:
        """Conversion d'un QuerySet en liste de DTOs."""
        return [cls.from_model(obj) for obj in queryset]

    @classmethod
    def from_models(cls: Type[T], instances: List[Model]) -> List[T]:
        """Conversion d'une liste de modèles."""
        return [cls.from_model(obj) for obj in instances if obj is not None]


class PaginatedResult(BaseDTO, Generic[T]):
    items: List[T]
    total: int
    page: int
    per_page: int
    pages: int
```

### DTOs métier

```python
# apps/iam/schemas/dtos.py
from datetime import datetime
from typing import Optional
from apps.core.dtos import BaseDTO


class UserBaseDTO(BaseDTO):
    id: int
    email: str
    name: str
    is_active: bool


class UserProfileDTO(UserBaseDTO):
    avatar_url: Optional[str] = None
    created_at: datetime
    display_name: str  # Champ calculé

    @classmethod
    def from_model(cls, instance: Optional["User"]) -> Optional["UserProfileDTO"]:
        if instance is None:
            return None
        dto = cls.model_validate(instance)
        return dto.model_copy(update={
            "display_name": instance.name or instance.email.split("@")[0],
        })


class UserListItemDTO(UserBaseDTO):
    """Version allégée pour les listes. model_validate suffit."""
    pass


class UserCreateDTO(BaseDTO):
    email: str
    name: str
    password: str
```

> **Pourquoi `from_model` explicite ?**  
> `from_attributes=True` seul ne gère pas les champs calculés, les propriétés complexes, ni les champs annotés par `annotate()`. La méthode explicite rend le mapping visible, contrôlé, et débogable.

---

## 4. Accès aux données : ORM, QuerySets et Selectors

BizCam n'utilise pas de couche Repository générique. Le projet repose volontairement sur le **Django ORM** comme abstraction de persistance. L'objectif est d'éviter une couche supplémentaire qui ne ferait que déléguer vers `Model.objects` sans fournir de réelle substitution technique.

### 4.1 Opérations simples : ORM direct

Pour un CRUD simple ou une lecture ponctuelle, le Service utilise directement le modèle Django :

```python
from apps.iam.models import User

user = User.objects.filter(id=user_id, is_active=True).first()
```

Aucune classe `UserRepository` n'est nécessaire.

### 4.2 Requêtes réutilisables : Custom QuerySet / Manager

Lorsqu'une sélection est utile à plusieurs endroits et appartient naturellement à un modèle, elle est exprimée dans un `QuerySet` :

```python
from django.db import models
from django.db.models import Q


class UserQuerySet(models.QuerySet):
    def active(self):
        return self.filter(is_active=True)

    def by_email_or_phone(self, identifier: str):
        return self.filter(
            Q(email__iexact=identifier) | Q(phone=identifier)
        )


class User(...):
    objects = UserQuerySet.as_manager()
```

Utilisation :

```python
User.objects.active().by_email_or_phone(identifier).first()
```

Le `QuerySet` reste chaînable, composable et exploite directement toutes les capacités de Django ORM (`select_related`, `prefetch_related`, `annotate`, filtres, etc.).

### 4.3 Sélections complexes : `selectors/`

Une requête devient un **Selector** lorsque sa responsabilité dépasse naturellement un seul modèle : hiérarchie Organization + `propagate`, jointures complexes, agrégations multi-modèles, projections de reporting, ou sélection sécurisée d'un agrégat.

Un Selector est une fonction, pas une classe Repository :

```python
# apps/iam/selectors/role_assignments.py
from uuid import UUID
from django.db.models import QuerySet

from apps.iam.models import RoleAssignment


def get_covering_assignments(
    membership_id: UUID,
    target_organization_id: UUID,
) -> QuerySet[RoleAssignment]:
    # La logique de hiérarchie / propagate est implémentée en Python/Django.
    # Une requête récursive PostgreSQL peut être utilisée comme outil SQL
    # appelé par Django si nécessaire, mais jamais comme logique persistée
    # dans la base.
    ...
```

### 4.4 Règles de sélection

- Un Selector retourne des modèles ou des QuerySets, jamais de logique métier cachée.
- Un Selector ne modifie pas l'état métier.
- Les mutations appartiennent aux Services.
- Les Services peuvent appeler directement `Model.objects` pour les accès simples.
- Les QuerySets portent les filtres naturellement attachés à leur modèle.
- Les Selectors portent les lectures complexes qui doivent être réutilisées.

### 4.5 Pourquoi cette décision

Le projet utilise PostgreSQL avec Django comme seule implémentation de persistance. Une injection de `UserRepository=None`, suivie de `repository or UserRepository()`, n'apporte aucune substitution réelle de backend et ajoute du code aux Services et aux tests.

Les tests utilisent donc la vraie base de données de test Django/PostgreSQL. Ils valident simultanément :

- le comportement métier ;
- les relations ORM ;
- les contraintes PostgreSQL ;
- les requêtes réelles ;
- les comportements `select_related` / `prefetch_related` ;
- les frontières tenant et organisationnelles.

### 4.6 Ce qui n'est plus autorisé

```text
❌ UserRepository
❌ MembershipRepository
❌ RoleRepository
❌ SessionRepository
❌ DeviceRepository
❌ paramètres service *_repository=None
❌ container artificiel pour injecter ces repositories
```

Une abstraction de persistance ne sera introduite que lorsqu'un besoin concret et durable l'impose : plusieurs backends réels, source externe, cache spécialisé, ou frontière technique indépendante de Django ORM.

---

## 5. La couche Service

Les Services utilisent directement Django ORM et les Selectors. Il n'existe pas de couche Repository entre le domaine et la persistance.


Le Service est **agnostique du transport**. Il ne voit jamais `request`. Il orchestre les opérations métier, les transactions, l'ORM Django et les Selectors lorsque nécessaire.

```python
# apps/core/exceptions.py
class BusinessError(Exception):
    """Exception métier remontée jusqu'à la couche HTTP."""
    pass
```

```python
# apps/iam/services/iam_service.py
from dataclasses import dataclass
from datetime import datetime

from apps.core.exceptions import BusinessError
from apps.core.events.base import EventBus
from apps.iam.models import User
from apps.iam.events import UserRegistered


@dataclass
class UserRegistrationResult:
    user: User
    welcome_email_sent: bool


class IAMService:
    def register_user(self, email: str, name: str) -> UserRegistrationResult:
        if User.objects.active().filter(email=email).exists():
            raise BusinessError("Cet email est déjà utilisé.")

        user = User.objects.create_user(email=email, name=name)

        EventBus.emit(UserRegistered(
            user_id=user.id,
            email=user.email,
            registered_at=datetime.utcnow(),
        ))

        return UserRegistrationResult(user=user, welcome_email_sent=True)

    def search_users(self, organization_id, page: int = 1):
        from apps.iam.selectors.users import list_users_by_organization
        users = list_users_by_organization(organization_id)
        # La pagination/DTO peut ensuite être appliquée par le Service.
        return users

    def get_user_profile(self, user_id):
        user = User.objects.filter(id=user_id).first()
        return user
```

### Injection de dépendances

Le Service n'utilise pas de conteneur DI pour injecter une couche de persistance fictive.

Django gère naturellement la dépendance vers son ORM. Les dépendances métier réelles — par exemple `InventoryService` depuis `SalesService` — peuvent être fournies explicitement lorsque cela améliore la composition ou les tests.

```python
class SalesService:
    def __init__(self, inventory_service: InventoryService | None = None):
        self.inventory_service = inventory_service or InventoryService()
```

Cette injection concerne un **service métier réel**, pas un wrapper autour de `Model.objects`.

Pour les tests, Django `TestCase`/`TransactionTestCase` et PostgreSQL de test sont la référence ; le mocking est réservé aux dépendances externes ou coûteuses lorsqu'il apporte une vraie valeur.

---

## 6. L'Event Bus métier — architecture Outbox-first

### 6.0 Pourquoi cette section a été entièrement réécrite

La version précédente avait deux défauts qui la rendaient inutilisable en production :

1. `_dispatch_async` créait une tâche Huey (`@task()`) **à l'intérieur** de `_dispatch_async`, recréée à chaque appel. Huey retrouve une tâche par son chemin d'import, résolu dans le registre du consumer au démarrage — une fonction définie dynamiquement n'a pas de chemin stable. Le consumer ne l'aurait jamais reconnue.
2. `DEFERRED` et `ASYNC` ne persistaient rien avant exécution : si le processus web meurt entre le commit et l'exécution du callback (`on_commit` ou tâche Huey), l'événement disparaît sans laisser de trace. Pour un `UserRegistered`, c'est un email de bienvenue manqué. Pour un `SalePaid` ou une écriture comptable, c'est une incohérence financière silencieuse.

Le point 2 est celui qui compte vraiment. La suite de cette section reconstruit l'Event Bus autour d'un seul principe, celui qu'appliquent les systèmes bancaires et les architectures microservices en environnement critique : **un fait métier ne doit jamais dépendre, pour exister durablement, de la réussite de ses conséquences.**

### 6.1 Le principe : "exactly-once" n'existe pas, on construit l'équivalent

Aucun système distribué — ni même un système mono-base avec des workers séparés comme BizCam — ne peut garantir une livraison de message strictement unique de bout en bout. La panne peut toujours survenir entre "j'ai traité le message" et "j'ai marqué le message comme traité". C'est un fait, pas une lacune de conception.

Ce que l'on construit à la place, et qui est le standard des systèmes financiers :

```text
Livraison au moins une fois (at-least-once)
              +
Traitement idempotent (rejouer = aucun effet supplémentaire)
              =
Effet "exactement une fois" du point de vue métier
```

Deux garanties séparées, chacune plus simple à obtenir isolément qu'une garantie unique et globale :

- **Durabilité de la livraison** → Transactional Outbox (sections 6.3 à 6.6)
- **Idempotence du traitement** → pattern Inbox côté consommateur (section 6.7)

### 6.2 Séparer le fait métier de ses conséquences

Toute action métier se divise en deux catégories, et la frontière entre les deux est la frontière entre appel direct et Outbox :

```text
INVARIANT (doit réussir pour que le fait existe)
   → appel direct, dans la même transaction
   → exemple : réserver le stock au moment de confirmer une vente (UC-077)
   → si ça échoue, toute la transaction échoue — c'est voulu

CONSÉQUENCE (peut échouer sans invalider le fait)
   → passe par l'Outbox
   → exemple : générer la facture PDF, envoyer l'email de confirmation,
     répliquer vers la comptabilité
   → si ça échoue, la vente reste confirmée ; seule la conséquence est retentée
```

C'est exactement ce que fait une banque : un virement est un fait acté dès l'écriture en base du grand livre ; l'envoi du SMS de confirmation est une conséquence qui peut échouer et être retentée sans jamais remettre en cause le virement lui-même.

### 6.3 Le modèle `OutboxMessage`

```python
# apps/core/models/outbox.py
import uuid
from django.db import models


class OutboxMessage(models.Model):
    class Status(models.TextChoices):
        PENDING = "PENDING"
        PROCESSING = "PROCESSING"
        PROCESSED = "PROCESSED"
        FAILED = "FAILED"
        DEAD = "DEAD"

    class Criticality(models.TextChoices):
        CRITICAL = "CRITICAL"   # argent, comptabilité, sécurité
        STANDARD = "STANDARD"   # facture, notification métier
        LOW = "LOW"              # emails non transactionnels, analytics

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization_id = models.UUIDField(db_index=True)

    # Agrégat d'origine — sert à l'ordonnancement (6.5)
    aggregate_type = models.CharField(max_length=100)      # "Sale"
    aggregate_id = models.UUIDField(db_index=True)
    sequence_number = models.BigIntegerField()

    event_type = models.CharField(max_length=150, db_index=True)  # "sales.SaleConfirmed"
    payload = models.JSONField()
    criticality = models.CharField(max_length=20, choices=Criticality.choices, default=Criticality.STANDARD)
    dispatch_hint = models.CharField(
        max_length=10,
        choices=[("IMMEDIATE", "IMMEDIATE"), ("BATCH", "BATCH")],
        default="IMMEDIATE",
    )

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)
    attempts = models.IntegerField(default=0)
    max_attempts = models.IntegerField(default=8)
    available_at = models.DateTimeField(db_index=True)      # repoussé en cas de retry (backoff)
    locked_at = models.DateTimeField(null=True, blank=True)   # visibility timeout, cf. 6.10
    locked_by = models.CharField(max_length=100, null=True, blank=True)
    last_error = models.TextField(null=True, blank=True)

    correlation_id = models.UUIDField(db_index=True)          # relie au trace_id de la requête d'origine
    created_at = models.DateTimeField(auto_now_add=True)      # jamais modifié après écriture (fait historique)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["status", "available_at"]),
            models.Index(fields=["aggregate_type", "aggregate_id", "sequence_number"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["aggregate_type", "aggregate_id", "sequence_number"],
                name="uq_outbox_aggregate_sequence",
            )
        ]


class ProcessedMessage(models.Model):
    """Pattern Inbox : ledger d'idempotence par (message, handler).
    Sans cette table, un message traité avec succès par 2 handlers sur 3
    puis retenté ré-exécuterait aussi les 2 qui avaient déjà réussi."""

    message = models.ForeignKey(OutboxMessage, on_delete=models.CASCADE, related_name="processed_entries")
    handler_name = models.CharField(max_length=255)  # chemin d'import complet, ex: "apps.finance.handlers.generate_invoice"
    status = models.CharField(
        max_length=20,
        choices=[("SUCCESS", "SUCCESS"), ("FAILED", "FAILED")],
    )
    last_error = models.TextField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["message", "handler_name"], name="uq_processed_message_handler")
        ]
```

Le payload n'est jamais modifié après écriture : c'est un fait historique, au même titre qu'une facture émise (section 21.5 du document conceptuel). Seuls le statut et les métadonnées de traitement évoluent.

### 6.4 Écriture : toujours dans la transaction métier, jamais après

```python
# apps/core/events/outbox.py
from django.db import transaction, models as djmodels
from django.utils import timezone
from .models import OutboxMessage


def write_event(
    *, organization_id, aggregate_type, aggregate_id, event_type,
    payload: dict, correlation_id, criticality="STANDARD", dispatch_hint="IMMEDIATE",
) -> OutboxMessage:
    assert transaction.get_connection().in_atomic_block, (
        "write_event() doit être appelé à l'intérieur d'une transaction.atomic() "
        "déjà ouverte sur l'agrégat — jamais après coup."
    )
    # Race-free par construction : le service appelant tient déjà un verrou
    # de ligne sur l'agrégat (ex. select_for_update() sur la Sale) pour ses
    # propres besoins de cohérence. Le calcul du sequence_number en hérite.
    last_seq = (
        OutboxMessage.objects
        .filter(aggregate_type=aggregate_type, aggregate_id=aggregate_id)
        .aggregate(djmodels.Max("sequence_number"))["sequence_number__max"] or 0
    )
    return OutboxMessage.objects.create(
        organization_id=organization_id,
        aggregate_type=aggregate_type,
        aggregate_id=aggregate_id,
        sequence_number=last_seq + 1,
        event_type=event_type,
        payload=payload,
        criticality=criticality,
        dispatch_hint=dispatch_hint,
        available_at=timezone.now(),
        correlation_id=correlation_id,
    )
```

```python
# apps/core/events/base.py
from typing import Callable, Type, Dict, List
from pydantic import BaseModel
from enum import Enum


class EventPriority(Enum):
    SYNC = "sync"           # Appel direct, MÊME transaction — réservé aux invariants (6.2)
    ASYNC = "async"         # Durable (Outbox) + relais quasi immédiat (NOTIFY)
    DEFERRED = "deferred"   # Durable (Outbox) + relais en lot (poll périodique)


class BaseEvent(BaseModel):
    model_config = {"frozen": True}

    @classmethod
    def event_name(cls) -> str:
        return f"{cls.__module__}.{cls.__name__}"


EventHandler = Callable[[BaseEvent], None]


class EventBus:
    _handlers: Dict[str, List[tuple]] = {}

    @classmethod
    def subscribe(cls, event_type: Type[BaseEvent], priority: EventPriority = EventPriority.SYNC):
        def decorator(handler: EventHandler):
            cls._handlers.setdefault(event_type.event_name(), []).append((handler, priority))
            return handler
        return decorator

    @classmethod
    def emit(
        cls, event: BaseEvent, *, aggregate_type: str, aggregate_id,
        organization_id, correlation_id, criticality: str = "STANDARD",
    ) -> None:
        subscribers = cls._handlers.get(event.event_name(), [])

        # Invariants : exécutés immédiatement, dans la transaction en cours.
        for handler, priority in subscribers:
            if priority == EventPriority.SYNC:
                handler(event)

        # Conséquences : UNE seule ligne Outbox pour l'événement, pas une par handler
        # — le fan-out vers les handlers a lieu au moment du relais (6.6/6.7).
        durable = [p for _, p in subscribers if p != EventPriority.SYNC]
        if durable:
            from apps.core.events.outbox import write_event
            hint = "IMMEDIATE" if EventPriority.ASYNC in durable else "BATCH"
            write_event(
                organization_id=organization_id,
                aggregate_type=aggregate_type,
                aggregate_id=aggregate_id,
                event_type=event.event_name(),
                payload=event.model_dump(mode="json"),
                correlation_id=correlation_id,
                criticality=criticality,
                dispatch_hint=hint,
            )
```

Contrairement à la version précédente, `emit()` ne connaît plus Huey du tout : le point de fusion est la table `OutboxMessage`, écrite dans la transaction en cours. C'est précisément ce qui règle le bug 1 — la fonction exécutée par le worker Huey n'est plus créée à la volée, elle est définie une fois pour toutes au niveau module (section 6.6), et le worker n'a besoin de connaître qu'un seul chemin d'import stable.

### 6.5 Ordonnancement : garanti par agrégat, pas globalement

Deux événements sur la **même** vente doivent être traités dans l'ordre (`SaleConfirmed` avant `SaleCancelled`). Deux événements sur des ventes **différentes** n'ont aucune relation d'ordre à respecter entre eux — exactement le principe de partitionnement par clé d'agrégat des brokers comme Kafka, transposé à une file PostgreSQL.

`sequence_number` porte cette garantie. Le relais (6.6) trie `ORDER BY aggregate_id, sequence_number`, jamais par `created_at` seul — l'horodatage n'a pas la résolution ni les garanties nécessaires pour départager deux écritures proches.

### 6.6 Le relais : polling de secours + NOTIFY pour la latence

Deux mécanismes complémentaires, pas concurrents :

- **Polling périodique** : la seule source de vérité durable. Toujours actif.
- **`LISTEN`/`NOTIFY`** : optimisation de latence uniquement. Une notification Postgres n'est **jamais persistée** — si aucun listener n'est connecté au moment du `NOTIFY`, elle est perdue sans retour, silencieusement. Le polling reste donc obligatoire comme filet de sécurité, `NOTIFY` ne fait que réveiller le relais plus tôt que le prochain tick.

```text
Aucun trigger PostgreSQL n'est utilisé.
Le relais Outbox est réveillé par Huey/PostgresHuey et le polling de sécurité reste la source de vérité.
```

```python
# apps/core/events/tasks.py
from datetime import timedelta
import random

from django.db import transaction
from django.utils import timezone

from config.huey_config import huey
from .models import OutboxMessage, ProcessedMessage
from .registry import get_handlers_for   # dict event_type -> [handlers], peuplé par AppConfig.ready()

VISIBILITY_TIMEOUT = timedelta(minutes=5)


def backoff_seconds(attempts: int) -> float:
    base = min(2 ** attempts, 3600)          # plafond 1h
    jitter = random.uniform(0, base * 0.2)   # évite les vagues de retry synchronisées
    return base + jitter


@huey.task()   # défini UNE fois, importable, reconnu par le consumer au démarrage
def relay_outbox_batch(batch_size: int = 50):
    with transaction.atomic():
        message_ids = list(
            OutboxMessage.objects
            .select_for_update(skip_locked=True)
            .filter(status__in=["PENDING", "FAILED"], available_at__lte=timezone.now())
            .order_by("aggregate_id", "sequence_number")
            .values_list("id", flat=True)[:batch_size]
        )
        OutboxMessage.objects.filter(id__in=message_ids).update(
            status="PROCESSING", locked_at=timezone.now()
        )

    for message_id in message_ids:
        _process_message(message_id)


@huey.periodic_task(huey.crontab(minute="*/1"))
def poll_outbox_fallback():
    """Filet de sécurité : tourne même si aucun NOTIFY n'a jamais été reçu."""
    relay_outbox_batch()
```

### 6.7 Idempotence côté handler : le pattern Inbox

Un message peut être délivré plusieurs fois (crash entre traitement et marquage `PROCESSED`) ou avoir plusieurs handlers dont certains ont déjà réussi lors d'une tentative précédente. `ProcessedMessage` (6.3) tranche les deux cas au niveau le plus fin : par couple `(message, handler)`.

```python
# apps/core/events/tasks.py (suite)

def _process_message(message_id) -> None:
    msg = OutboxMessage.objects.get(id=message_id)
    handlers = get_handlers_for(msg.event_type)
    all_succeeded = True

    for handler in handlers:
        handler_name = f"{handler.__module__}.{handler.__qualname__}"

        already_ok = ProcessedMessage.objects.filter(
            message=msg, handler_name=handler_name, status="SUCCESS"
        ).exists()
        if already_ok:
            continue   # idempotence : ce handler a déjà réussi, on ne le rejoue pas

        try:
            with transaction.atomic():
                handler(msg.payload)
                ProcessedMessage.objects.update_or_create(
                    message=msg, handler_name=handler_name,
                    defaults={"status": "SUCCESS", "last_error": None},
                )
        except Exception as exc:
            all_succeeded = False
            ProcessedMessage.objects.update_or_create(
                message=msg, handler_name=handler_name,
                defaults={"status": "FAILED", "last_error": str(exc)},
            )

    _finalize(msg, all_succeeded)
```

Le handler lui-même doit en plus être **naturellement** idempotent quand c'est possible — c'est la meilleure protection, la ledger Inbox est un filet, pas une excuse pour écrire des handlers négligents :

```python
# apps/finance/handlers.py
def generate_invoice(payload: dict) -> None:
    sale_id = payload["sale_id"]
    # Idempotence naturelle : une UNIQUE constraint sur (sale_id) empêche
    # une double facture même si ce handler est rejoué.
    Invoice.objects.get_or_create(
        sale_id=sale_id,
        defaults={"total": payload["total"], "status": "ISSUED"},
    )
```

### 6.8 Retry, backoff et politique par criticité

```python
# apps/core/events/tasks.py (suite)

def _finalize(msg: OutboxMessage, all_succeeded: bool) -> None:
    if all_succeeded:
        msg.status = "PROCESSED"
        msg.processed_at = timezone.now()
        msg.save(update_fields=["status", "processed_at"])
        return

    msg.attempts += 1
    if msg.attempts >= msg.max_attempts:
        msg.status = "DEAD"
        msg.save(update_fields=["status", "attempts"])
        _alert_dead_message(msg)          # 6.9
    else:
        msg.status = "FAILED"
        msg.available_at = timezone.now() + timedelta(seconds=backoff_seconds(msg.attempts))
        msg.save(update_fields=["status", "attempts", "available_at"])
```

La criticité détermine l'agressivité du retry et le seuil d'alerte — un message financier n'a pas le même budget d'échec silencieux qu'un email marketing :

| Criticité | `max_attempts` | Backoff max | Alerte |
|---|---|---|---|
| **CRITICAL** (paiement, écriture comptable, webhook financier) | 3 | 2 min | Immédiate, dès le 1ᵉʳ échec (Sentry + notification ops) |
| **STANDARD** (facture, notification métier) | 8 | 1 h | Au passage en `DEAD` |
| **LOW** (email non transactionnel, analytics) | 5 | 6 h | Log seul |

### 6.9 Dead-letter : jamais silencieux, jamais destructeur du fait d'origine

```python
def _alert_dead_message(msg: OutboxMessage) -> None:
    if msg.criticality == "CRITICAL":
        # Alerte immédiate : Sentry + canal d'astreinte (section 43 du document conceptuel)
        import sentry_sdk
        sentry_sdk.capture_message(
            f"Outbox DEAD (CRITICAL): {msg.event_type} — {msg.id}",
            level="error",
        )
    # Toujours : trace dans AuditLog pour investigation (UC-108, UC-113)
    from apps.audit.services import AuditService
    AuditService.record_security_event(
        event_type="OUTBOX_MESSAGE_DEAD",
        organization_id=msg.organization_id,
        payload={"message_id": str(msg.id), "event_type": msg.event_type},
    )
```

Principe non négociable : un message `DEAD` ne remet **jamais** en cause le fait métier d'origine. Une facture qui échoue systématiquement à se générer après une vente confirmée ne fait pas revenir la vente à `DRAFT` — la vente reste `CONFIRMED`, seule la conséquence (la facture) est en incident, visible et actionnable via UC-112 (rejeu manuel) après correction de la cause racine. C'est la différence entre cohérence immédiate et cohérence à terme (*eventual consistency*) : BizCam choisit délibérément la seconde pour tout ce qui n'est pas un invariant au sens de 6.2.

### 6.10 Recovery : ce qui se passe pour chaque type de panne

| # | Scénario | Ce qui se passe | Garantie |
|---|---|---|---|
| A | La transaction métier échoue avant le commit | Rien n'existe : ni la donnée métier, ni le message Outbox | Cohérence atomique — pas de fait orphelin |
| B | Commit réussi, mais le relais est arrêté (déploiement, panne) | Le message reste `PENDING`, repris au redémarrage du polling | Aucune perte — c'est la raison d'être de l'Outbox |
| C | Le relais crashe **pendant** le traitement (process tué) | Le message reste `PROCESSING` indéfiniment sans le reaper (ci-dessous) | Le reaper le repasse en `PENDING` après `VISIBILITY_TIMEOUT` |
| D | Le handler réussit mais le process crashe avant `PROCESSED` | Le message est relivré au prochain cycle | Sans risque : `ProcessedMessage` empêche la ré-exécution du handler déjà réussi |
| E | Le système externe (SMS, webhook) est injoignable | Retry avec backoff, puis `DEAD` après épuisement | Le fait métier n'est jamais affecté (6.9) ; alerte proportionnée à la criticité |
| F | PostgreSQL lui-même est indisponible | Tout s'arrête (données, Outbox et file Huey vivent dans la même base) | Point unique de défaillance assumé — voir 6.11 |

Le scénario C nécessite un mécanisme explicite, souvent oublié — l'équivalent du *visibility timeout* de SQS :

```python
# apps/core/events/tasks.py (suite)

@huey.periodic_task(huey.crontab(minute="*/2"))
def reap_stuck_messages():
    """Un message resté PROCESSING plus longtemps que VISIBILITY_TIMEOUT
    a presque certainement perdu son worker (crash, kill -9, OOM)."""
    stale_before = timezone.now() - VISIBILITY_TIMEOUT
    OutboxMessage.objects.filter(
        status="PROCESSING", locked_at__lt=stale_before
    ).update(status="PENDING", locked_at=None, locked_by=None)
```

### 6.11 Limites assumées

Honnêtement documentées plutôt que découvertes en production :

- **Point unique de défaillance** : données métier, Outbox et file de tâches Huey vivent dans la même instance PostgreSQL (cohérent avec le choix ANNEXE D du document d'architecture — coût d'hébergement minimal). Une vraie architecture microservices isolerait le broker de messages de la base métier. Ce compromis est délibéré pour la V1, pas un oubli — il redevient un vrai risque si BizCam venait à exiger une disponibilité de niveau bancaire strict, auquel cas un broker séparé (ou PostgreSQL en réplication synchrone dédiée à l'Outbox) redeviendrait nécessaire.
- **Un seul worker de relais en V1** : `relay_outbox_batch` n'est volontairement pas parallélisé. `SELECT ... FOR UPDATE SKIP LOCKED` empêche deux workers de traiter la **même** ligne, mais ne garantit pas l'ordre relatif de deux lignes du **même agrégat** traitées par deux workers concurrents. Tant qu'un seul relais tourne, l'ordre par agrégat (6.5) est garanti par construction. Paralléliser plus tard nécessitera un verrou consultatif Postgres par `aggregate_id` (`pg_advisory_xact_lock`) au moment de la réclamation des lignes.
- **`NOTIFY` n'est qu'une optimisation de latence**, jamais un mécanisme de livraison — rappel du point central de 6.6.

### 6.12 Ce qui ne change pas

L'API publique (`EventBus.subscribe(EventType, EventPriority.X)(handler)`, `EventBus.emit(event, ...)`) reste celle utilisée dans les sections 7, 8 et 13 — seul l'intérieur de `emit()` change. Un point à corriger cependant dans les appels existants : `emit()` prend désormais `aggregate_type`, `aggregate_id`, `organization_id` et `correlation_id` en paramètres obligatoires (l'Outbox ne peut pas fonctionner sans ces informations). L'exemple de la section 13 (`EventBus.emit(SaleConfirmed(...))`) doit être complété en conséquence :

```python
EventBus.emit(
    SaleConfirmed(sale_id=sale.id, organization_id=sale.organization_id,
                  total=sale.total, customer_email=sale.customer.email),
    aggregate_type="Sale",
    aggregate_id=sale.id,
    organization_id=sale.organization_id,
    correlation_id=get_current_correlation_id(),  # propagé depuis le middleware HTTP
    criticality="STANDARD",
)
```

---

## 7. La couche API avec Django Ninja

L'endpoint est une **glue** : validation d'entrée → Service → Schema de sortie.

```python
# apps/iam/api/iam_api.py
from ninja import Router
from django.http import HttpRequest

from apps.iam.services.iam_service import IAMService
from apps.iam.schemas.dtos import UserProfileDTO, UserCreateDTO, PaginatedResult, UserListItemDTO


router = Router(tags=["iam"])


@router.get("/me", response=UserProfileDTO)
def get_current_user(request: HttpRequest):
    service = IAMService()
    return service.get_user_profile(request.user.id)


@router.get("/users", response=PaginatedResult[UserListItemDTO])
def list_users(request, organization_id: int, page: int = 1):
    service = IAMService()
    return service.search_users(organization_id=organization_id, page=page)


@router.post("/register", response=UserProfileDTO)
def register(request, payload: UserCreateDTO):
    service = IAMService()
    result = service.register_user(email=payload.email, name=payload.name)
    return UserProfileDTO.from_model(result.user)
```

```python
# api/api.py
from ninja import NinjaAPI
from apps.iam.api.iam_api import router as iam_router
from apps.sales.api.sales_api import router as sales_router

api = NinjaAPI(title="BizCam API", version="1.0.0")
api.add_router("/iam", iam_router)
api.add_router("/sales", sales_router)
```

---

## 8. La couche Web : Templates & Django Inertia

### Templates Django classiques

```python
# apps/iam/views/web_views.py
from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from apps.iam.services.iam_service import IAMService


@login_required
def profile_view(request):
    service = IAMService()
    user = service.get_user_profile(request.user.id)

    context = {
        "user_dto": user.model_dump() if user else None,
    }
    return render(request, "iam/profile.html", context)
```

### Django Inertia

Inertia attend des props JSONables. Réutilisez les mêmes DTOs Pydantic.

```python
# apps/iam/views/inertia_views.py
from inertia import render
from django.contrib.auth.decorators import login_required
from apps.iam.services.iam_service import IAMService


@login_required
def profile_inertia(request):
    service = IAMService()
    user = service.get_user_profile(request.user.id)

    return render(request, "IAM/Profile", props={
        "user": user.model_dump() if user else None
    })


@login_required
def users_list_inertia(request):
    service = IAMService()
    result = service.search_users(
        organization_id=request.org_id,
        page=int(request.GET.get("page", 1))
    )

    return render(request, "IAM/Index", props={
        "users": result.model_dump()
    })
```

---

## 9. L'asynchrone et Huey

### Stratégie : Sync first, async where it hurts

L'ORM Django est synchrone. Ne le combattez pas. Gardez l'ORM et les Services **synchrones par défaut**.

Un service métier ne doit avoir qu'**une seule implémentation** — `register_user()`, pas `register_user()` **et** `register_user_async()`. Deux versions d'un même cas d'utilisation finissent presque toujours par diverger silencieusement (l'une émet un événement, l'autre l'oublie ; l'une valide une règle, l'autre non). Une opération I/O-bound annexe à l'inscription (vérification email externe, envoi SMS) ne justifie pas de dupliquer tout le service : elle passe par un handler Outbox asynchrone (section 6), pas par une méthode `_async` jumelle.

Le seul cas où une version async d'un Service se justifie vraiment : un **appel externe dont le résultat conditionne directement la réponse HTTP** — pas un effet secondaire, mais la réponse elle-même.

```python
# apps/integrations/services/verification_service.py
import httpx


class VerificationService:
    async def verify_phone_external(self, phone: str) -> bool:
        # Ici, l'appel externe EST le résultat attendu par l'appelant HTTP,
        # pas un effet secondaire déclenché en passant — async se justifie.
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(f"https://api.verify.com/phone/{phone}")
        return response.status_code == 200
```

```python
@router.post("/verify-phone", response=bool)
async def verify_phone(request, phone: str):
    return await VerificationService().verify_phone_external(phone)
```

### Huey avec PostgreSQL (PostgresHuey)

BizCam utilise `PostgresHuey` (psycopg 3.2+) pour éviter Redis en V1 :

```python
# config/huey_config.py
from huey import PostgresHuey

huey = PostgresHuey(
    "bizcam",
    dsn="postgresql://user:pass@localhost:5432/bizcam"
)
```

Les tâches `relay_outbox_batch`, `poll_outbox_fallback` et `reap_stuck_messages` sont définies dans `apps/core/events/tasks.py` — `core` porte l'infrastructure Outbox et Huey, pas un domaine métier.

> **Règle** : Créez une méthode `async` uniquement si vous faites 10+ requêtes DB **concurrentes**, ou si l'appel externe conditionne directement la réponse HTTP. Sinon, passez par l'Outbox.

---

## 10. La généricité : TypeVar, Generic et Type[T]

### TypeVar — La variable de type

```python
from typing import TypeVar

T = TypeVar("T", bound="BaseDTO")
```

`T` est un **symbole** qui représente *"n'importe quel type, mais qui respecte certaines règles"*.

`bound="BaseDTO"` signifie : *"`T` peut être `BaseDTO` ou n'importe quelle classe qui en hérite"*.

### Generic[T] — Le contrat générique

```python
from typing import Generic

class PaginatedResult(BaseDTO, Generic[T]):
    items: List[T]
```

`Generic[T]` dit à Python : *"Cette classe est un **modèle** qui fonctionne avec n'importe quel type `T`, et `T` sera précisé plus tard."*

```python
page_users: PaginatedResult[UserProfileDTO]
# Python comprend alors :
# page_users.items        → List[UserProfileDTO]
# page_users.items[0].email   → autocomplétion fonctionne !
```

### Type[T] — Le type de la classe elle-même

| Annotation | Signification |
|-----------|---------------|
| `user: T` | `user` est une **instance** de `T` |
| `cls: Type[T]` | `cls` est la **classe** `T` elle-même (pas une instance) |

```python
@classmethod
def from_model(cls: Type[T], instance) -> Optional[T]:
    # cls = UserProfileDTO (la classe concrète appelante)
    # Type[T] = Type[UserProfileDTO]
    # return = Optional[UserProfileDTO]
    return cls.model_validate(instance)
```

### Où placer Generic[T] ?

| Classe | Hérite de `Generic[T]` ? | Pourquoi |
|--------|-------------------------|----------|
| `BaseDTO` | **NON** | C'est une classe outil. Le type est détecté à l'exécution via `cls`. |
| `PaginatedResult` | **OUI** | C'est un conteneur. Il doit savoir ce qu'il contient (`items: List[T]`). |
| `UserProfileDTO` | **NON** | C'est un type concret final. |

**En une phrase** : `Generic[T]` sert uniquement aux **conteneurs** (boîtes, listes, dictionnaires...) qui doivent savoir ce qu'ils contiennent. `BaseDTO` n'est pas un conteneur, c'est une **feuille de papier**.

---

## 11. Gérer les champs calculés et les annotations Django

### Le problème avec `annotate()`

Pydantic `model_validate()` ne voit que les **attributs du modèle Django**. Un champ annoté comme `total_orders=Count('orders')` n'existe pas sur la classe `User` — il est injecté dynamiquement par le QuerySet.

### Stratégie recommandée : `from_model()` + `model_copy(update=...)`

```python
class UserStatsDTO(BaseDTO):
    id: int
    email: str
    name: str
    total_orders: int
    last_order_date: Optional[datetime] = None

    @classmethod
    def from_model(cls, instance: Optional["User"]) -> Optional["UserStatsDTO"]:
        if instance is None:
            return None

        # 1. Validation de base (champs natifs du modèle)
        dto = cls.model_validate(instance)

        # 2. Injection des champs annotés manuellement
        return dto.model_copy(update={
            "total_orders": getattr(instance, "total_orders", 0),
            "last_order_date": getattr(instance, "last_order_date", None),
        })
```

**Dans le Selector ou directement dans le Service :**

```python
def get_user_stats(self, user_id: int) -> Optional[UserStatsDTO]:
    user = (
        User.objects
        .annotate(
            total_orders=Count("orders"),
            last_order_date=Max("orders__created_at"),
        )
        .filter(pk=user_id)
        .first()
    )
    return UserStatsDTO.from_model(user)
```

### Quand override `from_model` ?

| Situation | Stratégie |
|-----------|-----------|
| 1-2 champs annotés, DTO réutilisé | `from_model()` + `model_copy(update=...)` |
| Calcul toujours pertinent, pas de liste | `@property` sur le modèle Django |
| Liste avec 3+ annotations complexes | Dict explicite dans le Selector ou le Service |

> **⚠️ Danger** : Les `@property` qui font des requêtes DB créent des N+1. Préférez `annotate()` pour les listes.

---

## 12. Multi-tenant, autorisation applicative et sécurité

### Architecture multi-tenant BizCam

```text
User
 └── Membership (ACTIVE)
       └── Organization racine
             └── Organization descendants
```

Toute requête métier doit être évaluée comme :

```text
current_user → membership → tenant root → role assignment
             → organization scope → permission → object → business rules
```

Jamais comme :

```text
resource_id → objet
```

### Pas de RLS PostgreSQL

BizCam n'utilise pas Row Level Security comme mécanisme d'autorisation. La sécurité multi-tenant est implémentée dans Django. PostgreSQL fournit la persistance et l'intégrité structurelle ; il n'exécute aucune logique d'autorisation applicative.

Cette décision implique que les Services et Selectors doivent toujours recevoir ou déterminer explicitement le contexte d'organisation et ne doivent jamais effectuer une requête métier uniquement à partir d'un identifiant objet fourni par le client.

### Autorisation organisationnelle

Le moteur IAM repose sur :

```text
Membership
   ↓
RoleAssignment
   ├── Role
   ├── Organization
   └── propagate
         ↓
Organization hierarchy
```

Les permissions sont atomiques et explicitement attribuées. Aucun wildcard, pattern ou héritage implicite n'existe.

### Principe d'object-level authorization

Pour `GET /sales/{id}` :

1. récupérer la vente ;
2. déterminer son `organization_id` ;
3. vérifier que l'organisation appartient au tenant de la Membership courante ;
4. vérifier la couverture par `RoleAssignment` et `propagate` ;
5. vérifier la permission explicite ;
6. appliquer les règles métier ;
7. retourner l'objet seulement après tous les contrôles.

Une ressource d'un autre tenant doit apparaître comme inexistante au niveau API lorsque la politique de sécurité le recommande (par exemple 404 pour éviter l'énumération).

### Hiérarchie Organization et `propagate`

`propagate=False` couvre uniquement l'organisation d'ancrage.

`propagate=True` couvre l'organisation d'ancrage et ses descendants.

La détermination des descendants est une responsabilité du code Django, typiquement dans un Selector IAM.

### Règle de deny by default

```text
Permission absente            → DENY
Membership absente/inactive   → DENY
RoleAssignment révoquée       → DENY
RoleAssignment expirée        → DENY
Organisation hors périmètre   → DENY
Tenant différent              → DENY
platform_only via RBAC tenant → DENY
```

### Séparation des responsabilités

Les responsabilités sont strictement séparées :

- `iam` détermine l'autorisation ;
- chaque app métier détermine ses règles métier ;
- `core` assure l'audit, les événements de sécurité, les fichiers et l'Outbox ;
- PostgreSQL garantit uniquement les contraintes structurelles définies dans le schéma.

---

## 13. Exemple complet end-to-end

**Scénario BizCam** : Un utilisateur confirme une vente. Le service `sales` émet `SaleConfirmed`. Les services `inventory` (réservation stock), `finance` (génération facture), et `notifications` (email client) réagissent.

```python
# apps/sales/services/sales_service.py
from apps.core.events.base import EventBus
from apps.sales.events import SaleConfirmed
from apps.inventory.services.inventory_service import InventoryService


class SalesService:
    def __init__(self, inventory_service: InventoryService | None = None):
        self.inventory_service = inventory_service or InventoryService()

    def confirm_sale(self, sale_id: int, user_id: int) -> Sale:
        sale = Sale.objects.select_for_update().filter(id=sale_id).first()
        if not sale or sale.status != "DRAFT":
            raise BusinessError("Vente non confirmable.")

        # Vérification stock + réservation
        for line in sale.lines.all():
            self.inventory_service.reserve_stock(
                product_id=line.product_id,
                quantity=line.quantity,
                warehouse_id=sale.warehouse_id
            )

        # Mise à jour statut
        sale.status = "CONFIRMED"
        sale.save(update_fields=["status", "updated_at"])

        # Émission événement
        EventBus.emit(SaleConfirmed(
            sale_id=sale.id,
            organization_id=sale.organization_id,
            total=sale.total,
            customer_email=sale.customer.email
        ))

        return sale
```

```python
# apps/inventory/apps.py
def ready(self):
    from apps.core.events.base import EventBus, EventPriority
    from apps.sales.events import SaleConfirmed
    from apps.inventory.handlers import inventory_handlers

    EventBus.subscribe(SaleConfirmed, EventPriority.DEFERRED)(
        inventory_handlers.commit_stock_reservation
    )
```

```python
# apps/finance/apps.py
def ready(self):
    from apps.core.events.base import EventBus, EventPriority
    from apps.sales.events import SaleConfirmed
    from apps.finance.handlers import finance_handlers

    EventBus.subscribe(SaleConfirmed, EventPriority.DEFERRED)(
        finance_handlers.generate_invoice
    )
```

```python
# apps/notifications/apps.py
def ready(self):
    from apps.core.events.base import EventBus, EventPriority
    from apps.sales.events import SaleConfirmed
    from apps.notifications.handlers import notification_handlers

    EventBus.subscribe(SaleConfirmed, EventPriority.ASYNC)(
        notification_handlers.send_sale_confirmation_email
    )
```

---

## 14. Anti-patterns & FAQ

### ❌ Anti-patterns

| Anti-pattern | Pourquoi c'est dangereux |
|-------------|-------------------------|
| **Signaux Django natifs** (`post_save`) | Globaux, invisibles, exécutés dans la transaction, difficiles à tester |
| **Service qui retourne un QuerySet brut à l'API** | Fuite de persistance dans la couche transport |
| **Événement pour chaque `.save()`** | Bruit, perte de sémantique métier |
| **Handler qui émet un autre événement** | Cascade invisible (event spaghetti) |
| **Service qui importe `request`** | Non réutilisable en CLI/Huey/Jobs |
| **Selector ou Service qui retourne des dicts non typés** | Perte du contrat DTO |
| **Mettre `Generic[T]` sur `BaseDTO`** | Crée des types circulaires et brise l'inférence |
| **Accès inter-tenant** | Violation de la règle d'isolation entre tenants et Organizations |
| **Paiement synchrone sans idempotence** | Double paiement en cas de retry réseau |

### ✅ Check-list de revue de code

- [ ] Le Service ne contient aucun import de `django.http`
- [ ] Les DTOs sont des Pydantic `BaseModel`, pas des dicts
- [ ] Les événements sont métiers (`SaleConfirmed`) pas techniques (`ObjectSaved`)
- [ ] La pagination retourne un `PaginatedResult[DTO]`
- [ ] Les handlers async utilisent `DEFERRED` ou `ASYNC` selon le besoin
- [ ] Chaque app s'enregistre elle-même dans son `AppConfig.ready()`
- [ ] `Generic[T]` n'est utilisé que sur les conteneurs (`PaginatedResult`), pas sur `BaseDTO`
- [ ] Aucun contrôle de sécurité ne dépend de RLS PostgreSQL
- [ ] Les Services/Selectors appliquent explicitement le tenant et le scope Organization
- [ ] Les opérations state-changing écrivent dans l'Outbox dans la même transaction
- [ ] Les secrets (MFA, mots de passe, tokens) ne sont jamais loggés ni exposés en API

### FAQ

**Q : Pourquoi pas les signaux Django natifs ?**  
R : Ils sont globaux, non typés, exécutés de manière opaque, et courent dans la transaction courante sans possibilité de `on_commit` facile.

**Q : Quand créer un événement ?**  
R : Quand une action métier déclenche un effet de bord dans une autre app bounded context. Pas pour du CRUD pur.

**Q : Faut-il créer un Repository pour abstraire Django ORM ?**  
R : Non. Utilisez directement `Model.objects`, des Custom QuerySets/Managers pour les requêtes réutilisables et des Selectors pour les lectures complexes. Une abstraction de persistance n'est introduite que lorsqu'un besoin technique réel et durable le justifie.

**Q : Pydantic partout ne crée-t-il pas de la lourdeur ?**  
R : Au contraire, cela unifie la sérialisation entre Ninja, Inertia, et vos tests. Un seul langage de structuration pour tout le projet.

**Q : Pourquoi `from_model` explicite plutôt que `from_attributes=True` seul ?**  
R : `from_attributes=True` ne gère pas les champs calculés, les propriétés complexes, ni les champs annotés par `annotate()`. La méthode explicite rend le mapping visible et contrôlé.

**Q : Pourquoi Huey + PostgreSQL plutôt que Celery + Redis ?**  
R : BizCam vise un coût d'hébergement minimal en V1. `PostgresHuey` (psycopg 3.2+) utilise LISTEN/NOTIFY sans polling ni dépendance Redis.

**Q : Comment gérer le scope hiérarchique Organization ?**  
R : La hiérarchie `Organization.parent_id/root_id` et la propagation `RoleAssignment.propagate` sont calculées dans Django. Les Selectors IAM servent aux lectures complexes ; aucune RLS ni logique d'autorisation n'est déléguée à PostgreSQL.

---

## Conclusion

Cette architecture vous donne :
- **Testabilité** : les Services et Selectors qui utilisent l'ORM sont testés avec la vraie base de données de test Django/PostgreSQL
- **Clarté** : chaque couche a une responsabilité unique, sans façade Repository inutile
- **Évolutivité** : ajouter une app ne touche pas aux existantes
- **Maintenabilité** : un nouveau développeur sait exactement où chercher quoi
- **Sécurité** : scope applicatif Django + audit + idempotence + contraintes PostgreSQL

Le coût initial est minime (quelques classes de base), le bénéfice croît exponentiellement avec la taille du projet.

# `apps.core.files` — gestion centralisée des fichiers BizCam

Module unique remplaçant `models.ImageField()` / `models.FileField()` dans
toute l'application : upload validé (taille, MIME réel, antivirus),
stockage abstrait (disque ou cloud via l'API `Storage` native de Django),
rattachement à n'importe quel modèle métier, et génération de vignettes à
la volée.

## 1. Pourquoi ce module existe

Utiliser `ImageField`/`FileField` directement sur `Product`, `Expense`,
`User`, etc. ferait recréer, app par app : la validation de sécurité, le
choix du backend de stockage, la génération de vignettes. Ce module
centralise tout ça une seule fois ; les autres apps ne connaissent que
trois fonctions (`upload`, `attach`, `for_object`) et n'importent jamais
Django Storage, PIL ou un scanner antivirus elles-mêmes.

## 2. Architecture — deux tables, pas plus

```
File
├── id, organization_id, profile, storage_key
├── name, mime_type, size, checksum
├── width, height (si image)
├── is_public, status (ACTIVE/DELETED), metadata (JSON libre)
└── created_by_id, created_at, deleted_at

FileAttachment
├── id, organization_id
├── file (FK -> File)
├── content_type + object_id (GenericForeignKey Django standard)
├── role, sort_order, metadata (JSON libre)
└── created_by_id, created_at
```

Pas de table `StorageObject` séparée : `File` porte directement sa
`storage_key`. Pas de déduplication physique par contenu — voir section 8.

`FileAttachment` utilise le framework `django.contrib.contenttypes` de
Django (`GenericForeignKey`), pas une paire `entity`/`entity_id` maison :
c'est le mécanisme standard de Django pour "rattacher un objet à
n'importe quel modèle", déjà testé, déjà documenté, déjà outillé (admin,
`ContentType.objects.get_for_model`).

**Contrainte à connaître** : `FileAttachment.object_id` est un `UUIDField`.
Seuls les modèles à **clé primaire UUID** peuvent être rattachés — ce qui
correspond à la convention BizCam (tout le schéma utilise des UUID), mais
exclut par exemple `django.contrib.auth.User` par défaut (PK entière) tant
que `AUTH_USER_MODEL` ne pointe pas vers un modèle à PK UUID.

## 3. Configuration — une seule source de vérité : `configs/settings/base.py`

Le module `apps.core.files` ne déclare aucune configuration de stockage,
de profil ou d'antivirus. Il consomme uniquement les réglages Django
déclarés dans `configs/settings/base.py`.

### 3.1. `STORAGES` : abstraction native Django

`STORAGES` est la couche technique. Chaque alias correspond à un backend
Django `Storage` indépendant (`FileSystemStorage`, S3, MinIO, etc.).

```python
# configs/settings/base.py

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
```

Le module `storage.py` utilise directement `django.core.files.storage.storages`.
Il ne connaît donc ni le chemin disque, ni les credentials cloud, ni le type
de backend. fileciteturn0file2L18-L48

### 3.2. `BIZCAM_FILE_PROFILES` : règles métier

Un profil décrit uniquement les contraintes métier : taille maximale, MIME,
visibilité et mode d'URL. Le profil pointe vers un alias déclaré dans
`STORAGES`.

```python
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
```

Un profil doit pointer vers un alias réellement présent dans `STORAGES`, faute
de quoi le module lève `FileStorageNotFoundError`. C'est `storage.py` qui
effectue cette résolution. fileciteturn0file2L29-L48

### 3.3. Antivirus

Le réglage de l'antivirus est également centralisé dans `base.py` :

```python
BIZCAM_FILE_ANTIVIRUS = {
    "BACKEND": "apps.core.files.security.antivirus.ClamdVirusScanner",
    "OPTIONS": {
        "socket": env.str("BIZCAM_CLAMAV_SOCKET", default="unix"),
        "path": env.str(
            "BIZCAM_CLAMAV_SOCKET_PATH",
            default="/var/run/clamav/clamd.ctl",
        ),
        "host": env.str("BIZCAM_CLAMAV_HOST", default="127.0.0.1"),
        "port": env.int("BIZCAM_CLAMAV_PORT", default=3310),
        "timeout": env.float("BIZCAM_CLAMAV_TIMEOUT", default=30.0),
    },
}
```

Le scanner reste synchrone et fail-closed : l'antivirus doit répondre avant
l'écriture du fichier dans le storage ; une indisponibilité provoque
`AntivirusUnavailableError`. fileciteturn0file3L4-L8

### 3.4. Client Python ClamAV

Le paquet historique `clamd` de PyPI est figé en version 1.0.2 depuis le
21 août 2014. citeturn105511search1turn105511search7

L'implémentation proposée utilise `clamdpy`, qui se présente comme un fork
maintenu et mis à jour de `python-clamd`. Sa version 0.2.0 a été publiée le
14 décembre 2025, prend en charge Python 3.10 à 3.14 et fournit les clients
UNIX/TCP ainsi que `instream()`. citeturn280086view0turn219703view0

Installation :

```bash
pip install clamdpy
```

Aucun changement n'est nécessaire dans le code appelant : les signatures
de `ClamdVirusScanner.__init__()`, `ClamdVirusScanner.scan(file_obj)`,
`get_scanner()` et `scan(file_obj)` restent les mêmes.

## 4. Utilisation de base

```python
from apps.core.files import files

# Upload
asset = files.upload(
    file_obj=uploaded_file.file,   # tout objet fichier binaire
    name=uploaded_file.name,
    profile="avatars",
    organization_id=request.organization_id,
    actor_id=request.user.id,
)

# URL (directe/signée selon le profil, ou URL de proxy interne — voir section 6)
url = files.url(asset)

# Suppression réversible (par défaut)
files.delete(asset)

# Suppression définitive (octets + ligne DB)
files.delete(asset, hard=True)
```

`FileService`/`services.py` ne sont jamais importés directement par une
autre app — uniquement `apps.core.files.files` (la façade) et les
exceptions dont vous avez besoin pour les `try/except`.

## 5. Remplacer `ImageField` / `FileField` — le vrai objectif de ce module

Au lieu de :

```python
class Product(models.Model):
    cover_photo = models.ImageField(upload_to="products/")
```

Le modèle métier ne connaît **aucune** notion de fichier — le rattachement
se fait à l'upload, dans le Service qui gère `Product` :

```python
class Product(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200)
    # PAS de champ fichier ici.

class ProductService:
    def set_cover_photo(self, product, file_obj, name, organization_id, actor_id):
        asset = files.upload(
            file_obj=file_obj, name=name, profile="product-photos",
            organization_id=organization_id, actor_id=actor_id,
        )
        # Un seul "cover" à la fois : on détache l'ancien avant d'attacher le nouveau.
        for old in FileAttachment.objects.filter(
            organization_id=organization_id, object_id=product.pk, role="cover",
        ):
            files.detach(old.id, organization_id)
        return files.attach(
            file=asset, target=product, organization_id=organization_id,
            role="cover", actor_id=actor_id,
        )

    def get_cover_photo_url(self, product, organization_id):
        photos = files.for_object(target=product, organization_id=organization_id, role="cover")
        return files.url(photos[0]) if photos else None

    def add_gallery_photo(self, product, file_obj, name, organization_id, actor_id, position):
        asset = files.upload(file_obj=file_obj, name=name, profile="product-photos",
                              organization_id=organization_id, actor_id=actor_id)
        return files.attach(file=asset, target=product, organization_id=organization_id,
                             role="gallery", sort_order=position, actor_id=actor_id)

    def gallery_urls(self, product, organization_id):
        return [files.url(f) for f in files.for_object(target=product, organization_id=organization_id, role="gallery")]
```

**Une seule et même mécanique** (`role` + `sort_order`) couvre le cas
"un seul fichier" (avatar, couverture — filtrez sur `role`, prenez le
premier élément) ET le cas "plusieurs fichiers" (galerie — la liste
complète, déjà triée par `sort_order`). Pas besoin d'un champ FK dédié
pour le premier cas et d'un mécanisme différent pour le second.

## 6. URLs et fichiers privés — `URL_MODE`

- `"direct"` : `files.url()` renvoie `Storage.url()` tel quel. Convient à
  un profil `IS_PUBLIC=True` sur backend disque (chemin statique servi par
  le serveur web) ou cloud (URL publique du bucket).
- `"signed"` : idem `"direct"`, mais le backend S3 (`querystring_auth=True`)
  génère déjà une URL signée à expiration courte — aucune logique de
  signature à écrire ici, c'est `django-storages` qui s'en charge.
- `"proxy"` : `files.url()` renvoie `/api/files/{id}/content/` — **seul
  mode sûr pour un fichier privé sur backend disque local**, puisque
  `FileSystemStorage.url()` est un chemin statique SANS AUCUN contrôle
  d'accès. L'endpoint `content()` (voir section 9) vérifie l'organisation
  avant de streamer les octets.

## 7. Sécurité — pipeline d'upload, dans l'ordre

```
1. Taille               -> FileTooLargeError / FileValidationError (vide)
2. MIME réel (contenu)   -> UnsupportedMimeTypeError
3. Dimensions (si image) -> FileValidationError (image illisible = rejet, pas "juste sans dimensions")
4. Hash SHA-256          -> conservé sur File.checksum (informatif, voir section 8)
5. Scan antivirus SYNCHRONE, bloquant -> VirusDetectedError / AntivirusUnavailableError
6. Écriture storage (clé aléatoire)
7. Écriture métadonnées (File.objects.create)
```

Rien n'est stocké ni persisté avant l'étape 6 : un fichier rejeté à
n'importe quelle étape ne laisse aucune trace physique ni en base.

**Détection MIME** : jamais l'extension ni le `Content-Type` déclaré par
le client (contrôlés par l'utilisateur, donc par un attaquant potentiel).
`python-magic` (nécessite `libmagic1` côté système) inspecte le contenu
réel ; sans lui, repli sur l'extension avec avertissement loggé à chaque
détection dégradée.

**Antivirus fail-closed** : si `ClamdVirusScanner` ne peut pas joindre le
démon `clamd`, l'upload est refusé (`AntivirusUnavailableError`), jamais
accepté "en attendant" — même principe que l'isolation RLS du reste du
projet (refus par défaut plutôt qu'acceptation par défaut).

**SVG explicitement exclu** de la spécialisation Image (`SUPPORTED_IMAGES`
dans `images/services.py`) : un SVG est un document XML pouvant embarquer
du JavaScript, pas une image matricielle. Il peut toujours être stocké
comme fichier générique (`mime_type` hors `SUPPORTED_IMAGES` — pas de
dimensions, pas de rendition), mais jamais interprété comme une image.

## 8. Pas de déduplication physique — un choix assumé

Chaque upload obtient une clé de stockage **aléatoire** (`uuid4`), même si
le contenu est identique à un fichier déjà stocké. `File.checksum` est
conservé (intégrité, détection de doublons côté UI si besoin un jour),
mais ne pilote pas le nommage physique.

C'est délibéré : une clé dérivée du contenu (comme dans une itération
précédente de ce module) fait qu'un `delete(hard=True)` sur un fichier
peut supprimer des octets encore utilisés par un AUTRE `File` partageant
le même contenu — un bug réel, silencieux, et coûteux à diagnostiquer.
Avec une clé unique par upload, `delete(hard=True)` est trivialement sûr :
aucune vérification de "ce fichier est-il encore référencé ailleurs"
n'est nécessaire, par construction.

Contrepartie assumée : deux utilisateurs qui uploadent la même image
consomment deux fois l'espace de stockage. Si ça devient un problème
(gros volumes, coûts de stockage cloud significatifs), la réponse
correcte est de réintroduire une table de déduplication dédiée avec un
compteur de références — pas de revenir à des clés dérivées du contenu
sans ce compteur.

## 9. API HTTP (Django Ninja)

```python
# votre_projet/api.py
from ninja import NinjaAPI
from apps.core.files.api import router as files_router

api = NinjaAPI()
api.add_router("/files/", files_router)
```

| Méthode & route                    | Effet                                     |
| ---------------------------------- | ----------------------------------------- |
| `POST /files/upload`               | Upload (multipart : `file`, `profile`)    |
| `GET /files/{id}/url`              | URL de téléchargement                     |
| `GET /files/{id}/content`          | Redirige (public) ou streame (privé)      |
| `GET /files/{id}/rendition/{spec}` | URL d'une vignette (générée à la demande) |
| `DELETE /files/{id}?hard=true`     | Suppression (soft par défaut)             |

Ce router suppose `request.organization_id` déjà résolu par un middleware
de votre projet (adapter `_organization_id()` dans `api.py` sinon).
Toutes les exceptions du module sont converties en `ninja.errors.HttpError`
avec un code HTTP approprié (`_STATUS_BY_EXCEPTION`) — aucun handler
d'erreur global à enregistrer ailleurs.

## 10. Renditions d'images

```
GET /files/{id}/rendition/fill-300x300   # recadre pour remplir EXACTEMENT 300x300
GET /files/{id}/rendition/fit-300x300    # conserve le ratio, tient DANS 300x300
GET /files/{id}/rendition/width-800      # conserve le ratio, largeur fixée à 800
```

Générées à la demande, mises en cache directement dans le storage (clé
déterministe `renditions/{file_id}/{spec}.{ext}`) — pas de table dédiée :
si la clé existe déjà, elle est renvoyée telle quelle sans repasser par
Pillow. `fit`/`fill` exigent une hauteur ; l'omettre lève
`FileValidationError` avec un message explicite (pas un plantage).
Dimensions plafonnées à 4000px (protection contre les requêtes abusives).

## 11. Multi-tenant (RLS)

`files` et `file_attachments` ont RLS PostgreSQL activée par la migration
(`0001_initial.py`), sur le même principe que le reste du schéma BizCam :
isolation par `current_setting('app.organization_id')`. `File.get()`
filtre en plus explicitement par `organization_id` côté application —
défense en profondeur, la RLS ne dispense pas du filtre applicatif.

## 12. Ce que ce module ne fait volontairement pas (V1)

- **Pas de purge automatique programmée** des fichiers soft-supprimés : `delete(hard=True)` existe, mais rien ne l'appelle automatiquement après un délai. À ajouter (tâche planifiée Huey/Celery/cron) si votre politique de rétention l'exige.
- **Pas d'upload direct navigateur → cloud** (URL présignée) : l'upload transite par le serveur Django. Suffisant pour des fichiers de taille modeste (photos, documents) ; à revoir si des fichiers volumineux et un fort volume d'uploads deviennent un problème de bande passante serveur.
- **Pas de rôle unique forcé en base** : rien n'empêche techniquement deux `FileAttachment` avec `role="cover"` sur le même objet. L'exemple de la section 5 montre comment l'appelant (Service métier) applique cette règle — volontairement pas une contrainte DB, pour rester extensible à des rôles où plusieurs fichiers sont légitimes.

## 13. Bugs corrigés par rapport à la version explorée précédemment

Pour votre traçabilité — chacun a été reproduit puis corrigé, pas seulement relu :

1. **`url()` : `NameError`** — référençait une variable `resolved` jamais définie dès qu'un `URL_MODE` invalide était configuré.
2. **`ClamdVirusScanner.scan()` ne gérait pas l'indisponibilité de `clamd`** — une erreur de connexion socket brute remontait telle quelle au lieu de `AntivirusUnavailableError`, cassant le principe fail-closed en pratique.
3. **`make_rendition(mode="fit"|"fill", height=None)` : `TypeError`** — rien ne validait qu'une hauteur était fournie avant le calcul (`width / height`).
4. **Incohérence d'extension sur les renditions** — la clé de stockage était toujours suffixée `.jpg`, y compris quand le contenu réellement écrit était du PNG.
5. **`content()` : branche morte** — `if asset.is_public: ... else: ...` avec le même code des deux côtés ; un fichier public devait rediriger vers son URL directe, pas être re-streamé.
6. **`delete(hard=True)` pouvait corrompre un autre fichier** — clés de stockage dérivées du checksum, donc potentiellement partagées entre deux `File` de contenu identique ; résolu à la racine par des clés aléatoires (section 8), plutôt que par une vérification ajoutée après coup.
7. **`for_object()` fragile** — combinait `.distinct()` et `.order_by()` sur un champ de relation filtrée par sous-requête ; réécrit pour interroger directement `FileAttachment`.
8. **API Ninja : `ConfigError` sur tout code de statut non-200 non déclaré** — remplacé le pattern `return status, {...}` par `raise HttpError(status, message)`, le mécanisme prévu par Ninja pour ce cas.
9. **`__init__.py` : `AppRegistryNotReady` au démarrage** — un import direct de `facade.py` (qui importe `models.py`) depuis le `__init__.py` du package plante puisque Django charge ce fichier avant la phase dédiée aux modèles. Corrigé avec un ré-export paresseux (`__getattr__`, PEP 562).
10. **`UploadFileInput`-style : champ optionnel sans défaut** (trouvé dans une itération antérieure, vérifié absent ici) — tout champ `Optional[...]` a bien une valeur par défaut explicite.

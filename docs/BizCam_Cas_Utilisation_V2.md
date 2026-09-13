# BizCam — Catalogue complet des cas d'utilisation

**Version : 2.0 — alignée sur l'architecture Django par apps**  
**Statut : contrat fonctionnel de référence**  
**Portée : V1 à V2+**

## 0. Méthode de lecture

Ce catalogue est organisé selon les **apps Django** qui constituent le modular monolith BizCam. Il ne reflète plus un découpage par anciennes tables ou par anciennes frontières `Organization/Branch`.

Chaque app possède ses modèles, services, selectors, schémas API, événements et tests. `core` constitue la première fondation transverse ; `iam` constitue la fondation d'identité, d'organisation et d'autorisation.

### 0.1 Format

```text
UC-XXX — Titre
`permission.code` · Acteur · Priorité

- Pré
- Déroulement
- Post
- Sécurité
- Exceptions
- Service
```

Les cas de `core` peuvent être des flux techniques internes exécutés par Django ou Huey et ne constituent pas nécessairement des permissions attribuables aux utilisateurs métier.

### 0.2 Autorisation

Le modèle cible est :

```text
User
  ↓
Membership active
  ↓
RoleAssignment active
  ↓
Role
  ↓
RolePermission
  ↓
Permission atomique
  ↓
Organization cible
  ↓
propagate
  ↓
Object authorization
  ↓
Business rules
```

Aucun wildcard, pattern, regex ou `scope_mode` n'existe. `Membership` ne porte plus directement de rôle.

`propagate=false` couvre uniquement l'organisation d'ancrage. `propagate=true` couvre cette organisation et ses descendants.

Toute la logique d'autorisation, de hiérarchie, de propagation, de délégation et de révocation effective est implémentée dans Django. PostgreSQL reste déclaratif.

### 0.3 Apps

```text
core
iam
subscriptions
catalog
crm
inventory
sales
finance
cash
expenses
notifications
sync
reporting
procurement
accounting
integrations
messaging
```

### 0.4 Dépendances

```text
core
  ↓
iam
  ├── catalog
  ├── crm
  ├── inventory
  │     ↓
  │    sales
  │      ↓
  │    finance
  │      ├── cash
  │      └── expenses
  │
  ├── subscriptions
  ├── notifications
  ├── sync
  └── reporting

procurement → catalog + inventory + finance + iam + core
accounting   → sales + finance + expenses + procurement + iam + core
integrations → core + iam + domaines intégrés
messaging    → core + iam + notifications
```

---


## 1. App `core` — fondation transverse (V1)

Indépendante des domaines métier. Elle fournit les primitives techniques : fichiers, audit, sécurité technique, Outbox et idempotence.


### UC-103 — Télécharger un fichier
`files.create` · Utilisateur authentifié · V1

- Pré : connecté
- Déroulement : validation taille, type MIME, extension ; hash ; scan antivirus ; stockage objet ; métadonnées en base
- Post : `File` créé → `FileUploaded`
- Sécurité : Scope=Organization · Audit=Obligatoire · pipeline complet de la section 37 (aucune étape omise, y compris sur un environnement de test)
- Exceptions : fichier trop volumineux, type MIME non autorisé, antivirus positif
- Service : `FileService.upload()` → `FileRepository.create()`, `StorageService.put()`


### UC-104 — Consulter / obtenir l'URL d'un fichier
`files.read` · Utilisateur avec accès au contexte organisationnel · V1

- Pré : fichier existant, accessible dans le périmètre de l'utilisateur
- Déroulement : génération d'une URL signée temporaire
- Post : —
- Sécurité : Scope=Organization · Audit=Non requis · URL à expiration courte
- Exceptions : fichier d'une autre organisation → 404
- Service : `FileService.get_signed_url()` → `StorageService.sign()`


### UC-105 — Supprimer un fichier
`files.delete` · Utilisateur avec permission dédiée · V1

- Pré : fichier existant, non référencé par un document immuable (facture émise, etc.)
- Déroulement : suppression logique des métadonnées, purge différée de l'objet physique selon la politique de rétention
- Post : `File` marqué supprimé
- Sécurité : Scope=Organization · Audit=Obligatoire
- Exceptions : fichier référencé par un document historique immuable
- Service : `FileService.delete()` → `FileRepository.update()`


### UC-106 — Lister les fichiers rattachés à une entité
`files.read` · Utilisateur avec accès à l'entité concernée · V1

- Pré : entité existante (produit, vente, dépense, etc.)
- Déroulement : liste des `File` par `entity`/`entity_id`
- Post : —
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `FileService.list_by_entity()` → `FileRepository.list_by_entity()`

---


### UC-107 — Consulter l'audit log
`audit.read` · Utilisateur avec permission dédiée · V1

- Pré : rôle avec droit d'accès aux logs
- Déroulement : filtrage par organisation, date, utilisateur, type d'action
- Post : —
- Sécurité : Scope=Organization · Audit=Non requis (consulter l'audit n'est pas lui-même un événement à auditer, sauf export massif, cf. UC-157)
- Exceptions : —
- Service : `AuditService.search_logs()` → `AuditLogRepository.search()`


### UC-108 — Consulter les événements de sécurité
`audit.security_event.read` · Utilisateur avec permission dédiée (niveau élevé) · V1

- Pré : rôle habilité (typiquement OWNER/ADMIN)
- Déroulement : `LOGIN_FAILED`, `MFA_FAILED`, `PERMISSION_DENIED`, `ACCOUNT_LOCKED`, etc.
- Post : —
- Sécurité : Scope=Organization · Audit=Non requis · accès restreint aux rôles autorisés (section 23.3)
- Exceptions : —
- Service : `AuditService.search_security_events()` → `SecurityEventRepository.search()`


### UC-157 — Exporter l'audit log
`audit.export` · Utilisateur avec permission dédiée (niveau élevé) · V1

- Pré : rôle habilité
- Déroulement : export CSV/PDF d'une plage de logs
- Post : fichier généré
- Sécurité : Scope=Organization · Audit=Obligatoire (les exports sont eux-mêmes soumis à autorisation et tracés, règle 9, section 47)
- Exceptions : plage trop large (protection contre l'exfiltration massive, section 36.1)
- Service : `AuditService.export_logs()` → `AuditLogRepository.search()`, `FileService.store()`

---


### UC-158 — Écrire un événement dans l'Outbox
`events.outbox.write` · Système (interne, invoqué par chaque UC state-changing) · V1

- Pré : transaction métier en cours
- Déroulement : le message `OutboxMessage` (type, aggregate_id, payload) est écrit dans la **même transaction** PostgreSQL que les données métier, jamais publié avant le commit (section 30)
- Post : `OutboxMessage` `PENDING`
- Sécurité : Scope=Organization · Audit=Non requis (mécanisme interne) · aucune donnée Highly Sensitive dans le payload
- Exceptions : —
- Service : `OutboxService.write()` → `OutboxRepository.create()` (appelé par tous les autres services dans leur propre transaction)


### UC-021 — Traiter un message Outbox (worker Huey)
`events.outbox.process` · Système (Huey) · V1

- Pré : `OutboxMessage` `PENDING`
- Déroulement : dispatch vers le consommateur approprié (email, SMS, webhook, projection)
- Post : `OutboxMessage` `PROCESSED` ou `FAILED` (avec `retry_count` incrémenté)
- Sécurité : Scope=Organization · Audit=Non requis · Idempotence=Requise (un traitement peut être interrompu et repris)
- Exceptions : échec du consommateur externe
- Service : `OutboxService.process_message()` (tâche Huey) → `OutboxRepository.update()`


### UC-022 — Rejouer un message Outbox en échec
`events.outbox.retry` · Utilisateur avec permission d'exploitation (ops) · V1

- Pré : `OutboxMessage` `FAILED`, sous le seuil de tentatives maximal
- Déroulement : remise en `PENDING` pour nouveau traitement
- Post : `OutboxMessage` `PENDING`
- Sécurité : Scope=Organization · Audit=Obligatoire
- Exceptions : message déjà `DEAD`
- Service : `OutboxService.retry_message()` → `OutboxRepository.update()`


### UC-023 — Marquer un message Outbox comme DEAD
`events.outbox.mark_dead` · Système (après N tentatives) · V1

- Pré : `retry_count` au-delà du seuil configuré
- Déroulement : passage `DEAD`, alerte monitoring (section 43 : « tâches Huey échouées »)
- Post : `OutboxMessage` `DEAD`
- Sécurité : Scope=Organization · Audit=Obligatoire
- Exceptions : —
- Service : `OutboxService.mark_dead()` → `OutboxRepository.update()`

---


### UC-024 — Dédupliquer un message entrant
`core.messages.process` · Service applicatif / consommateur · V1

- Pré : message ou événement doté d'un identifiant idempotent
- Déroulement : recherche dans `ProcessedMessage`; si déjà traité, aucune réexécution ; sinon enregistrement du traitement dans la transaction appropriée
- Post : message traité une seule fois logiquement
- Sécurité : intégrité et idempotence
- Exceptions : identifiant absent ou conflit d'idempotence
- Service : `ProcessedMessageService.ensure_once()` → `ProcessedMessageRepository.create_or_get()`


## 2. App `iam` — identité, organisation et autorisation (V1)

Fondation de l'isolation multi-tenant. Elle possède User, Organization, Membership, RBAC, sessions, appareils et MFA.


### UC-103 — Créer un compte utilisateur
`iam.user.register` · Visiteur · V1

- Pré : aucune
- Déroulement : le visiteur fournit email/téléphone, nom, prénom, mot de passe. Le système vérifie l'unicité, valide la complexité du mot de passe, hache le mot de passe, crée le `User` avec statut `PENDING_ACTIVATION`.
- Post : `User` créé → `UserCreated`
- Sécurité : Scope=aucun (pré-authentification) · Audit=Obligatoire · Sensible=mot de passe (Highly Sensitive, jamais loggé)
- Exceptions : email/téléphone déjà utilisé, mot de passe trop faible
- Service : `IAMService.register_user()` → `UserRepository.create()`


### UC-104 — Activer un compte utilisateur
`iam.user.activate` · Utilisateur non authentifié · V1

- Pré : lien/code d'activation reçu, non expiré
- Déroulement : validation du token, passage `is_active = True`
- Post : compte actif → `UserActivated`
- Sécurité : Scope=aucun · Audit=Obligatoire
- Exceptions : token expiré, token invalide, déjà activé
- Service : `IAMService.activate_user()` → `UserRepository.update()`


### UC-105 — Se connecter (login)
`iam.session.login` · Utilisateur non authentifié · V1

- Pré : compte actif
- Déroulement : vérification des identifiants, création de `Session` (ou JWT), enregistrement `LoginSuccess`/`LoginFailed`
- Post : session créée → `LoginSuccess`
- Sécurité : Scope=aucun · Audit=Obligatoire (succès et échec) · Rate limiting après N échecs (verrouillage temporaire)
- Exceptions : identifiants invalides, compte verrouillé, compte inactif
- Service : `IAMService.authenticate()` → `SessionRepository.create()`, `SecurityEventRepository.create()`


### UC-106 — Se déconnecter (logout)
`iam.session.logout` · Utilisateur authentifié · V1

- Pré : session active
- Déroulement : invalidation de la session courante
- Post : session invalidée → `SessionRevoked`
- Sécurité : Scope=Organization (session liée au contexte courant) · Audit=Non requis
- Exceptions : session déjà expirée
- Service : `IAMService.logout()` → `SessionRepository.revoke()`


### UC-107 — Vérifier un code MFA à la connexion
`iam.mfa.verify` · Utilisateur en cours d'authentification · V1

- Pré : MFA activée sur le compte, première étape de login réussie
- Déroulement : saisie du code TOTP, vérification contre le secret chiffré, tolérance de dérive temporelle
- Post : session finalisée → `LoginSuccess` (avec `mfa_used=true`) ou `MFAFailed`
- Sécurité : Scope=aucun · Audit=Obligatoire · Sensible=secret MFA (Highly Sensitive, jamais exposé dans la réponse)
- Exceptions : code invalide, code expiré, trop de tentatives
- Service : `IAMService.verify_mfa()` → `MFADeviceRepository.get()`, `SecurityEventRepository.create()`


### UC-108 — Changer son mot de passe
`iam.user.password.change` · Utilisateur authentifié · V1

- Pré : connecté
- Déroulement : vérification de l'ancien mot de passe, validation du nouveau, mise à jour du hash
- Post : mot de passe mis à jour → `PasswordChanged`
- Sécurité : Scope=Organization · Audit=Obligatoire · Sensible=mot de passe
- Exceptions : ancien mot de passe incorrect, nouveau mot de passe trop faible
- Service : `IAMService.change_password()` → `UserRepository.update()`


### UC-157 — Demander une réinitialisation de mot de passe
`iam.user.password.reset_request` · Utilisateur non authentifié · V1

- Pré : email connu
- Déroulement : génération d'un token à expiration courte, envoi par email
- Post : token créé (non exposé tel quel dans la réponse API)
- Sécurité : Scope=aucun · Audit=Obligatoire · Ne jamais révéler si l'email existe (anti-énumération)
- Exceptions : email inconnu (réponse identique au cas succès, pour ne pas fuiter l'information)
- Service : `IAMService.request_password_reset()` → `PasswordResetTokenRepository.create()`


### UC-158 — Réinitialiser son mot de passe via token
`iam.user.password.reset_confirm` · Utilisateur non authentifié · V1

- Pré : token valide et non expiré
- Déroulement : vérification du token, mise à jour du mot de passe, invalidation du token et de toutes les sessions actives
- Post : mot de passe changé, sessions révoquées → `PasswordReset`
- Sécurité : Scope=aucun · Audit=Obligatoire · Sensible=mot de passe · Idempotence=Requise (token à usage unique)
- Exceptions : token expiré, token déjà utilisé, mot de passe trop faible
- Service : `IAMService.reset_password()` → `UserRepository.update()`, `SessionRepository.revoke_all()`


### UC-021 — Lister ses sessions actives
`iam.session.list` · Utilisateur authentifié · V1

- Pré : connecté
- Déroulement : renvoie appareil, localisation approximative, date de dernière activité par session
- Post : —
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `IAMService.list_sessions()` → `SessionRepository.list_by_user()`


### UC-022 — Révoquer une session
`iam.session.revoke` · Utilisateur authentifié · V1

- Pré : session ciblée appartient à l'utilisateur courant
- Déroulement : invalidation immédiate du token/session ciblée (ou de toutes sauf la courante)
- Post : session invalidée → `SessionRevoked`
- Sécurité : Scope=Organization · Audit=Obligatoire · Object-level=vérifier que la session appartient bien à l'appelant
- Exceptions : session inexistante ou déjà révoquée, tentative de révoquer la session d'un autre utilisateur
- Service : `IAMService.revoke_session()` → `SessionRepository.revoke()`


### UC-023 — Activer la MFA
`iam.mfa.enable` · Utilisateur authentifié · V1

- Pré : connecté, MFA non déjà active
- Déroulement : génération du secret, affichage QR code, vérification d'un premier code TOTP avant activation effective
- Post : `MFADevice` actif → `MFAEnabled`
- Sécurité : Scope=Organization · Audit=Obligatoire · Sensible=secret MFA (chiffré au repos, jamais loggé)
- Exceptions : code de vérification incorrect
- Service : `IAMService.enable_mfa()` → `MFADeviceRepository.create()`


### UC-024 — Désactiver la MFA
`iam.mfa.disable` · Utilisateur authentifié · V1

- Pré : MFA active
- Déroulement : confirmation par mot de passe (ou code MFA courant), désactivation
- Post : `MFADevice` révoqué → `MFADisabled`
- Sécurité : Scope=Organization · Audit=Obligatoire · Sensible=secret MFA
- Exceptions : confirmation incorrecte
- Service : `IAMService.disable_mfa()` → `MFADeviceRepository.revoke()`


### UC-103 — Enregistrer un appareil (Device)
`iam.device.register` · Utilisateur authentifié (mobile) · V1

- Pré : connecté depuis l'application mobile
- Déroulement : enregistrement d'un identifiant d'appareil logique, rattaché aux sessions et à la synchronisation
- Post : `Device` créé
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : appareil déjà enregistré
- Service : `IAMService.register_device()` → `DeviceRepository.create()`


### UC-104 — Révoquer un appareil
`iam.device.revoke` · Utilisateur authentifié · V1

- Pré : appareil appartient à l'utilisateur
- Déroulement : révocation ciblée, invalidation des sessions liées à cet appareil
- Post : `Device` révoqué → `SessionRevoked`
- Sécurité : Scope=Organization · Audit=Obligatoire · Object-level=vérifier ownership
- Exceptions : appareil déjà révoqué
- Service : `IAMService.revoke_device()` → `DeviceRepository.revoke()`, `SessionRepository.revoke_by_device()`


### UC-105 — Consulter son profil
`iam.user.profile.read` · Utilisateur authentifié · V1

- Pré : connecté
- Déroulement : lecture des informations du `User` courant
- Post : —
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `IAMService.get_profile()` → `UserRepository.get()`


### UC-106 — Mettre à jour son profil
`iam.user.profile.update` · Utilisateur authentifié · V1

- Pré : connecté
- Déroulement : modification nom, prénom, téléphone (hors email/mot de passe, gérés par des UC dédiés)
- Post : profil mis à jour → `UserProfileUpdated`
- Sécurité : Scope=Organization · Audit=Obligatoire
- Exceptions : format de téléphone invalide
- Service : `IAMService.update_profile()` → `UserRepository.update()`


### UC-107 — Créer ou modifier un rôle personnalisé
`iam.roles.manage` · Utilisateur habilité · V1

- Pré : Membership active ; permissions de gestion et délégation suffisantes
- Déroulement : création ou modification d'un rôle organisationnel avec une liste explicite de permissions atomiques et un `rank`
- Post : `Role`/`RolePermission` mis à jour → `RoleDefinitionChanged`
- Sécurité : aucun wildcard ; aucun rôle système modifiable par un tenant ; anti-auto-élévation ; Audit=Obligatoire
- Exceptions : permission inexistante, rank interdit, rôle système, tentative cross-tenant
- Service : `RoleService.upsert()` → `RoleRepository.create()` / `RoleRepository.update()`, `RolePermissionRepository.sync()`


### UC-108 — Créer une organisation racine
`iam.organizations.create` · Utilisateur authentifié · V1

- Pré : connecté
- Déroulement : fourniture nom, pays, devise, fuseau horaire ; création d'une `Organization` racine (`parent_id = NULL`, `root_id = id`) et d'une `Membership` `OWNER` pour le créateur
- Post : `Organization` + `Membership` créés → `OrganizationCreated`
- Sécurité : Scope=aucun avant création (l'organisation n'existe pas encore) · Audit=Obligatoire
- Exceptions : —
- Service : `OrganizationService.create_organization()` → `OrganizationRepository.create()`, `MembershipRepository.create()`


### UC-157 — Mettre à jour les paramètres d'une organisation
`iam.organizations.update` · Utilisateur avec permission `iam.organizations.update` · V1

- Pré : membership actif avec droits
- Déroulement : modification devise par défaut, politique de numérotation, paramètres de facturation, etc.
- Post : `Organization` mise à jour → `OrganizationUpdated`
- Sécurité : Scope=Organization · Audit=Obligatoire
- Exceptions : changement de devise refusé si des transactions existent déjà (règle métier à confirmer)
- Service : `OrganizationService.update_settings()` → `OrganizationRepository.update()`


### UC-158 — Désactiver une organisation
`iam.organizations.deactivate` · Utilisateur OWNER · V1

- Pré : membership OWNER
- Déroulement : passage en statut suspendu/désactivé, gel des opérations métier (lecture seule)
- Post : `Organization` désactivée → `OrganizationDeactivated`
- Sécurité : Scope=Organization · Audit=Obligatoire · réservé au rôle OWNER
- Exceptions : abonnement actif à annuler au préalable (dépendance vers Subscription)
- Service : `OrganizationService.deactivate()` → `OrganizationRepository.update()`


### UC-103 — Inviter un utilisateur (créer un membership)
`iam.members.create` · Utilisateur avec permission `iam.members.create` · V1

- Pré : membre actif avec droits
- Déroulement : fourniture email, rôle, périmètre de organizationes ; création du `Membership` en statut `INVITED`, notification envoyée
- Post : `Membership` `INVITED` créé → `MembershipInvited`
- Sécurité : Scope=Organization · Audit=Obligatoire
- Exceptions : un membership actif existe déjà pour cet utilisateur dans cette organisation
- Service : `OrganizationService.invite_member()` → `MembershipRepository.create()`, `NotificationService.send()`


### UC-104 — Accepter une invitation
`iam.members.accept` · Utilisateur invité · V1

- Pré : `Membership` en statut `INVITED`, invitation non expirée
- Déroulement : l'utilisateur accepte, le `Membership` passe à `ACTIVE`
- Post : `Membership` `ACTIVE` → `MembershipActivated`
- Sécurité : Scope=Organization · Audit=Obligatoire · Idempotence=Requise (double clic sur le lien d'invitation)
- Exceptions : invitation expirée, déjà acceptée
- Service : `OrganizationService.accept_invitation()` → `MembershipRepository.update()`


### UC-105 — Modifier les affectations de rôle d'un membre
`iam.role_assignments.manage` · Utilisateur habilité · V1

- Pré : Membership cible active ; RoleAssignment existante ou à modifier
- Déroulement : modification du rôle, de l'organisation d'ancrage ou de `propagate`
- Post : RoleAssignment mise à jour → `RoleAssignmentChanged`
- Sécurité : `iam.roles.assign` + `iam.roles.delegate` ; anti-auto-escalade ; rank strict ; Audit=Obligatoire
- Exceptions : rôle hors tenant, scope hors périmètre, rank égal/supérieur, élargissement non autorisé de `propagate`
- Service : `RoleAssignmentService.update()` → `RoleAssignmentRepository.update()`


### UC-106 — Définir le périmètre organisationnel d'un membre
`iam.role_assignments.manage` · Utilisateur habilité · V1

- Pré : Membership cible active
- Déroulement : création/modification d'un RoleAssignment en définissant `organization_id` et `propagate`
- Post : périmètre effectif mis à jour → `RoleAssignmentChanged`
- Sécurité : `propagate=true` couvre uniquement l'organisation d'ancrage et ses descendants ; le scope demandé doit être délégable ; Audit=Obligatoire
- Exceptions : organisation hors tenant, tentative d'élargissement non autorisé
- Service : `RoleAssignmentService.set_scope()` → `RoleAssignmentRepository.update()`


### UC-107 — Révoquer un membership
`iam.members.revoke` · Utilisateur avec permission `iam.members.revoke` · V1

- Pré : membership actif
- Déroulement : passage à `REVOKED`, invalidation des sessions du membre pour cette organisation
- Post : `Membership` révoqué → `MembershipRevoked`
- Sécurité : Scope=Organization · Audit=Obligatoire · un OWNER ne peut pas être révoqué par un rôle non-OWNER
- Exceptions : tentative de révocation du dernier OWNER
- Service : `OrganizationService.revoke_membership()` → `MembershipRepository.update()`, `SessionRepository.revoke_by_organization()`


### UC-108 — Lister les membres d'une organisation
`iam.members.read` · Utilisateur avec permission `membership.read` · V1

- Pré : membre actif
- Déroulement : renvoie la liste des membres, rôles, statuts
- Post : —
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `OrganizationService.list_members()` → `MembershipRepository.list_by_organization()`

---


### UC-109 — Créer une sous-organisation
`iam.organizations.create` · Utilisateur habilité · V1

- Pré : Membership active ; organisation parente dans le périmètre ; permission explicite
- Déroulement : création d'une `Organization` enfant ; le service détermine `root_id`
- Post : `Organization` créée → `OrganizationCreated`
- Sécurité : scope hiérarchique ; Audit=Obligatoire ; aucun changement de tenant implicite
- Exceptions : parent hors périmètre, code déjà utilisé, tentative cross-tenant
- Service : `OrganizationService.create_suborganization()` → `OrganizationRepository.create()`


### UC-110 — Consulter la hiérarchie organisationnelle
`iam.organizations.read` · Membre actif · V1

- Pré : Membership active
- Déroulement : lecture des organisations visibles dans le tenant et le périmètre autorisé
- Post : hiérarchie filtrée retournée
- Sécurité : aucune organisation hors périmètre n'est exposée
- Exceptions : cible inexistante ou inaccessible
- Service : `OrganizationService.get_hierarchy()` → `OrganizationRepository.list_visible()`


### UC-111 — Déplacer une organisation dans la hiérarchie
`iam.organizations.move` · Utilisateur habilité · V1

- Pré : organisation cible et nouveau parent existants et dans un périmètre autorisé
- Déroulement : validation de l'absence de cycle puis changement du parent ; Django recalcule les descendants/scopes impactés
- Post : hiérarchie mise à jour → `OrganizationMoved`
- Sécurité : Audit=Obligatoire ; aucune opération cross-tenant implicite
- Exceptions : cycle, parent descendant, autre tenant, droits insuffisants
- Service : `OrganizationService.move()` → `OrganizationRepository.update_parent()`


### UC-112 — Attribuer un rôle à une Membership
`iam.roles.assign` · Utilisateur habilité · V1

- Pré : Membership cible active ; rôle valide ; organisation cible dans le périmètre du délégant
- Déroulement : création d'un `RoleAssignment` avec `organization_id` et `propagate`
- Post : affectation créée → `RoleAssignmentCreated`
- Sécurité : `iam.roles.assign` + `iam.roles.delegate` ; `target_role.rank < actor_max_rank` ; anti-auto-escalade ; Audit=Obligatoire
- Exceptions : rôle hors tenant, scope hors périmètre, rank insuffisant, Membership inactive
- Service : `RoleAssignmentService.assign()` → `RoleAssignmentRepository.create()`


### UC-113 — Révoquer une affectation de rôle
`iam.roles.assign` · Utilisateur habilité · V1

- Pré : RoleAssignment active
- Déroulement : révocation de l'affectation
- Post : `RoleAssignment` révoquée → `RoleAssignmentRevoked`
- Sécurité : même frontière de délégation que l'attribution ; prise d'effet immédiate dans Django ; Audit=Obligatoire
- Exceptions : hors périmètre, affectation inexistante, niveau non délégable
- Service : `RoleAssignmentService.revoke()` → `RoleAssignmentRepository.revoke()`


### UC-159 — Consulter les accès effectifs d'une Membership
`iam.authorization.read` · Utilisateur habilité · V1

- Pré : cible dans le périmètre autorisé
- Déroulement : Django agrège les RoleAssignments actives, leur propagation et les permissions explicites ; aucun wildcard
- Post : représentation des droits effectifs
- Sécurité : tenant isolation ; aucun détail cross-tenant
- Exceptions : cible inexistante ou inaccessible
- Service : `AuthorizationService.explain_access()` → `MembershipRepository.get()`, `RoleAssignmentRepository.list_active()`


## 3. App `subscriptions` — abonnements (V1)

Plans, quotas et cycle de souscription. Cette app ne remplace jamais l'autorisation IAM.


### UC-157 — Souscrire à un plan
`subscription.create` · Propriétaire de l'organisation · V1

- Pré : organisation existante, aucun abonnement actif
- Déroulement : choix du plan ; pour un plan payant, dépend du paiement (UC-157, Finance) — pour un plan Free/Trial, activation immédiate sans dépendance Finance
- Post : `Subscription` créée → `SubscriptionCreated`
- Sécurité : Scope=Organization · Audit=Obligatoire · Sensible=référence de paiement le cas échéant
- Exceptions : paiement refusé (plan payant)
- Service : `SubscriptionService.subscribe()` → `SubscriptionRepository.create()`


### UC-158 — Changer de plan (upgrade/downgrade)
`subscription.update` · Propriétaire de l'organisation · V1

- Pré : abonnement actif
- Déroulement : calcul du prorata, ajustement des fonctionnalités activées
- Post : `Subscription` mise à jour → `SubscriptionUpdated`
- Sécurité : Scope=Organization · Audit=Obligatoire
- Exceptions : downgrade refusé si l'usage actuel dépasse les quotas du plan cible
- Service : `SubscriptionService.change_plan()` → `SubscriptionRepository.update()`


### UC-103 — Annuler un abonnement
`subscription.cancel` · Propriétaire de l'organisation · V1

- Pré : abonnement actif
- Déroulement : passage en statut annulé, effectif en fin de période déjà payée
- Post : `Subscription` annulée → `SubscriptionCancelled`
- Sécurité : Scope=Organization · Audit=Obligatoire
- Exceptions : —
- Service : `SubscriptionService.cancel()` → `SubscriptionRepository.update()`


### UC-104 — Consulter l'utilisation vs quota du plan
`subscription.usage.read` · Utilisateur avec droits d'administration · V1

- Pré : abonnement actif
- Déroulement : agrégation des `UsageMetric` (utilisateurs, produits, transactions, stockage, organizationes) comparés aux limites du plan
- Post : —
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `SubscriptionService.get_usage()` → `UsageMetricRepository.aggregate()`


### UC-105 — Vérifier qu'une fonctionnalité est incluse dans le plan (garde d'accès)
`subscription.feature.check` · Système (interne, appelé par les autres services) · V1

- Pré : —
- Déroulement : vérification systématique avant l'exécution d'une action gatée par plan (ex. nombre de organizationes, export avancé)
- Post : autorisation ou refus
- Sécurité : Scope=Organization · Audit=Non requis (sauf refus répétés, signal d'usage abusif)
- Exceptions : fonctionnalité non incluse → refus explicite avec message d'upgrade
- Service : `SubscriptionService.check_feature()` (appelé en garde par les autres services, pas de Repository dédié)


### UC-106 — Renouveler un abonnement (tâche système)
`subscription.renew` · Système (tâche planifiée Huey) · V1

- Pré : abonnement arrivant à échéance
- Déroulement : tentative de paiement récurrent, prolongation de la période si succès
- Post : `Subscription` prolongée ou passée en `PAST_DUE` → `SubscriptionRenewed` / `SubscriptionPaymentFailed`
- Sécurité : Scope=Organization · Audit=Obligatoire · Idempotence=Requise (tâche planifiée, ne pas double-facturer)
- Exceptions : paiement récurrent refusé
- Service : `SubscriptionService.renew()` (tâche Huey) → `SubscriptionRepository.update()`

---


## 4. App `catalog` — catalogue (V1)

Produits, variantes, unités, conversions et taxes.


### UC-107 — Créer une catégorie
`catalog.category.create` · Utilisateur avec permission dédiée · V1

- Pré : membre actif
- Déroulement : nom, description, catégorie parente optionnelle
- Post : `Category` créée → `CategoryCreated`
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : nom déjà utilisé au même niveau
- Service : `CatalogService.create_category()` → `CategoryRepository.create()`


### UC-108 — Modifier une catégorie
`catalog.category.update` · Utilisateur avec permission dédiée · V1

- Pré : catégorie existante
- Déroulement : modification nom, description, parent
- Post : `Category` mise à jour
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : cycle de hiérarchie (une catégorie ne peut pas devenir son propre ancêtre)
- Service : `CatalogService.update_category()` → `CategoryRepository.update()`


### UC-109 — Désactiver une catégorie
`catalog.category.deactivate` · Utilisateur avec permission dédiée · V1

- Pré : catégorie existante
- Déroulement : désactivation (soft), produits existants conservent la référence historique
- Post : `Category` désactivée
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : catégorie possède des sous-catégories actives
- Service : `CatalogService.deactivate_category()` → `CategoryRepository.update()`


### UC-110 — Créer un produit
`catalog.product.create` · Utilisateur avec permission dédiée · V1

- Pré : membre actif
- Déroulement : nom, SKU, catégorie, unité de mesure, prix, taxe applicable
- Post : `Product` créé → `ProductCreated`
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) (si catalogue par organizatione) · Audit=Non requis
- Exceptions : SKU déjà utilisé dans l'organisation, prix négatif
- Service : `CatalogService.create_product()` → `ProductRepository.create()`


### UC-111 — Modifier un produit
`catalog.product.update` · Utilisateur avec permission dédiée · V1

- Pré : produit actif
- Déroulement : modification prix, description, catégorie, taxe ; si la taxe change, la valeur passée reste historisée sur les documents déjà émis
- Post : `Product` mis à jour → `ProductUpdated`
- Sécurité : Scope=Organization · Audit=Non requis (sauf changement de prix au-delà d'un seuil, à discuter)
- Exceptions : —
- Service : `CatalogService.update_product()` → `ProductRepository.update()`


### UC-112 — Désactiver un produit
`catalog.product.deactivate` · Utilisateur avec permission dédiée · V1

- Pré : produit existant
- Déroulement : passage `INACTIVE`, retrait de la vente
- Post : `Product` désactivé → `ProductDeactivated`
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : commandes/ventes en cours référençant le produit (selon politique)
- Service : `CatalogService.deactivate_product()` → `ProductRepository.update()`


### UC-113 — Rechercher / lister des produits
`catalog.product.read` · Utilisateur avec membership actif · V1

- Pré : membre actif
- Déroulement : recherche par nom, SKU, code-barres, catégorie
- Post : —
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : —
- Service : `CatalogService.search_products()` → `ProductRepository.search()`


### UC-159 — Consulter le détail d'un produit
`catalog.product.read` · Utilisateur avec membership actif · V1

- Pré : produit existant dans l'organisation
- Déroulement : fiche complète (variantes, prix, stock agrégé)
- Post : —
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : produit d'une autre organisation → 404 (jamais 403, pour ne pas confirmer l'existence)
- Service : `CatalogService.get_product()` → `ProductRepository.get()`


### UC-157 — Créer une variante de produit
`catalog.variant.create` · Utilisateur avec permission dédiée · V1

- Pré : produit parent existant
- Déroulement : attributs (couleur, taille), SKU propre, prix optionnel, code-barres
- Post : `ProductVariant` créée
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : combinaison d'attributs déjà existante pour ce produit
- Service : `CatalogService.create_variant()` → `ProductVariantRepository.create()`


### UC-158 — Modifier une variante
`catalog.variant.update` · Utilisateur avec permission dédiée · V1

- Pré : variante existante
- Déroulement : modification prix, code-barres, attributs
- Post : `ProductVariant` mise à jour
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `CatalogService.update_variant()` → `ProductVariantRepository.update()`


### UC-103 — Désactiver une variante
`catalog.variant.deactivate` · Utilisateur avec permission dédiée · V1

- Pré : variante existante
- Déroulement : retrait de la vente
- Post : `ProductVariant` désactivée
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `CatalogService.deactivate_variant()` → `ProductVariantRepository.update()`


### UC-104 — Créer une unité de mesure
`catalog.uom.create` · Utilisateur avec permission dédiée · V1

- Pré : membre actif
- Déroulement : définition d'une unité (pièce, kg, litre, carton, sac)
- Post : `UnitOfMeasure` créée
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : nom déjà utilisé
- Service : `CatalogService.create_uom()` → `UnitOfMeasureRepository.create()`


### UC-105 — Définir une conversion d'unité
`catalog.uom.convert` · Utilisateur avec permission dédiée · V1

- Pré : deux unités existantes
- Déroulement : règle explicite et déterministe (ex. 1 carton = 24 pièces)
- Post : `ProductUnit` créée
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : conversion contradictoire déjà définie
- Service : `CatalogService.define_unit_conversion()` → `ProductUnitRepository.create()`


### UC-106 — Créer une règle de taxe
`catalog.tax.create` · Utilisateur avec permission dédiée · V1

- Pré : membre actif
- Déroulement : nom, taux, portée d'application
- Post : `Tax` créée
- Sécurité : Scope=Organization · Audit=Obligatoire (impact financier)
- Exceptions : taux négatif
- Service : `CatalogService.create_tax()` → `TaxRepository.create()`


### UC-107 — Modifier une règle de taxe (avec historisation)
`catalog.tax.update` · Utilisateur avec permission dédiée · V1

- Pré : règle de taxe existante
- Déroulement : le taux modifié ne s'applique qu'aux transactions futures ; les documents déjà émis conservent le taux applicable au moment de la transaction (section 7.6)
- Post : nouvelle version de `Tax` → `TaxRateChanged`
- Sécurité : Scope=Organization · Audit=Obligatoire
- Exceptions : —
- Service : `CatalogService.update_tax()` → `TaxRepository.create_version()`

---


## 5. App `crm` — CRM (V1)

Clients, contacts, adresses et activités.


### UC-108 — Créer un client
`crm.customer.create` · Utilisateur avec permission dédiée · V1

- Pré : membre actif
- Déroulement : nom/prénom ou raison sociale, email, téléphone, adresse
- Post : `Customer` créé → `CustomerCreated`
- Sécurité : Scope=Organization (partagé entre organizationes) · Audit=Non requis
- Exceptions : email/téléphone déjà utilisé (selon politique d'unicité)
- Service : `CRMService.create_customer()` → `CustomerRepository.create()`


### UC-109 — Modifier un client
`crm.customer.update` · Utilisateur avec permission dédiée · V1

- Pré : client existant
- Déroulement : mise à jour des informations générales
- Post : `Customer` mis à jour
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `CRMService.update_customer()` → `CustomerRepository.update()`


### UC-110 — Désactiver un client
`crm.customer.deactivate` · Utilisateur avec permission dédiée · V1

- Pré : client existant
- Déroulement : passage inactif, historique conservé
- Post : `Customer` désactivé
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : créances ouvertes non soldées
- Service : `CRMService.deactivate_customer()` → `CustomerRepository.update()`


### UC-111 — Rechercher un client
`crm.customer.read` · Utilisateur avec permission dédiée · V1

- Pré : membre actif
- Déroulement : recherche par nom, email, téléphone, référence, indexée
- Post : —
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : —
- Service : `CRMService.search_customers()` → `CustomerRepository.search()`


### UC-112 — Consulter le détail d'un client
`crm.customer.read` · Utilisateur avec permission dédiée · V1

- Pré : client existant
- Déroulement : fiche complète (ventes, factures, paiements, solde)
- Post : —
- Sécurité : Scope=Organization · Audit=Non requis · Sensible=coordonnées personnelles (Confidential)
- Exceptions : —
- Service : `CRMService.get_customer()` → `CustomerRepository.get()`


### UC-113 — Ajouter une adresse à un client
`crm.customer.address.create` · Utilisateur avec permission dédiée · V1

- Pré : client existant
- Déroulement : adresse de facturation ou de livraison, marquée par défaut si besoin
- Post : `CustomerAddress` créée
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : une adresse liée à une facture émise ne doit jamais être modifiée rétroactivement — toute correction crée une nouvelle adresse
- Service : `CRMService.add_address()` → `CustomerAddressRepository.create()`


### UC-159 — Ajouter un contact à un client
`crm.customer.contact.create` · Utilisateur avec permission dédiée · V1

- Pré : client de type organisation
- Déroulement : ajout d'une personne de contact (nom, fonction, téléphone)
- Post : `CustomerContact` créé
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `CRMService.add_contact()` → `CustomerContactRepository.create()`


### UC-157 — Modifier / supprimer un contact
`crm.customer.contact.update` · Utilisateur avec permission dédiée · V1

- Pré : contact existant
- Déroulement : mise à jour ou suppression logique
- Post : `CustomerContact` mis à jour
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `CRMService.update_contact()` → `CustomerContactRepository.update()`


### UC-158 — Consulter l'historique d'activité d'un client
`crm.customer.activity.read` · Utilisateur avec permission dédiée · V1

- Pré : client existant
- Déroulement : liste chronologique de `CustomerActivity` (création, contact, achat, note) — distincte de l'AuditLog technique
- Post : —
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `CRMService.get_activity_history()` → `CustomerActivityRepository.list_by_customer()`

---


## 6. App `inventory` — inventaire et stock (V1)

Entrepôts, projection de stock, mouvements, réservations, transferts et inventaires.


### UC-103 — Créer un entrepôt
`inventory.warehouse.create` · Utilisateur avec permission dédiée · V1

- Pré : membre actif
- Déroulement : nom, rattachement à une organizatione
- Post : `Warehouse` créé
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : —
- Service : `InventoryService.create_warehouse()` → `WarehouseRepository.create()`


### UC-104 — Consulter le stock disponible
`inventory.stock.read` · Utilisateur avec permission dédiée · V1

- Pré : membre actif
- Déroulement : lecture de la projection `Stock` pour un produit/variante × entrepôt
- Post : —
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : —
- Service : `InventoryService.get_stock()` → `StockRepository.get()`


### UC-105 — Réapprovisionner (entrée en stock)
`inventory.stock.receive` · Utilisateur avec permission dédiée · V1

- Pré : produit existant
- Déroulement : quantité, entrepôt, date, référence ; création d'un `StockMovement` de type `PURCHASE`/`RECEIPT`, mise à jour de la projection `Stock`
- Post : `Stock` mis à jour → `StockMoved`
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Obligatoire · Idempotence=Requise si déclenché depuis une réception fournisseur (UC-158)
- Exceptions : quantité négative ou nulle
- Service : `InventoryService.receive_stock()` → `StockMovementRepository.create()`, `StockRepository.update()`


### UC-106 — Ajuster le stock
`inventory.stock.adjust` · Utilisateur avec permission dédiée · V1

- Pré : produit existant
- Déroulement : correction manuelle avec motif (perte, casse) ; approbation requise au-delà d'un seuil
- Post : `StockMovement` `ADJUSTMENT` → `StockAdjusted`
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Obligatoire
- Exceptions : ajustement au-delà du seuil sans approbation
- Service : `InventoryService.adjust_stock()` → `StockMovementRepository.create()`, `StockRepository.update()`


### UC-107 — Transférer du stock entre organizationes
`inventory.transfer.create` · Utilisateur avec permission dédiée · V1

- Pré : organizationes source et destination existantes
- Déroulement : création d'un `StockTransfer`, génération de deux `StockMovement` liés (sortie source, entrée destination) dans une même transaction
- Post : `StockTransfer` complété → `TransferCreated`, `TransferCompleted`
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) (source ET destination) · Audit=Obligatoire
- Exceptions : stock insuffisant à la source
- Service : `InventoryService.create_transfer()` → `StockTransferRepository.create()`, `StockMovementRepository.create()` (×2)


### UC-108 — Réserver du stock
`inventory.reservation.create` · Système (déclenché par UC-105) ou utilisateur avec permission dédiée · V1

- Pré : stock disponible suffisant
- Déroulement : création d'une `StockReservation`, sans sortie physique
- Post : `StockReservation` créée, `Stock.reserved_quantity` mis à jour
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis (sauf si créée manuellement hors vente)
- Exceptions : quantité demandée supérieure au disponible
- Service : `InventoryService.reserve_stock()` → `StockReservationRepository.create()`


### UC-109 — Libérer une réservation de stock
`inventory.reservation.release` · Système (déclenché par UC-107) ou utilisateur avec permission dédiée · V1

- Pré : réservation active
- Déroulement : libération de la quantité réservée
- Post : `StockReservation` libérée
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : réservation déjà consommée (sortie physique effectuée)
- Service : `InventoryService.release_reservation()` → `StockReservationRepository.update()`


### UC-110 — Planifier une session d'inventaire
`inventory.count.create` · Utilisateur avec permission dédiée · V1

- Pré : entrepôt existant
- Déroulement : création d'une `InventoryCount` en statut `PLANNED`
- Post : `InventoryCount` créée
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : —
- Service : `InventoryService.create_count_session()` → `InventoryCountRepository.create()`


### UC-111 — Saisir les comptages d'une session d'inventaire
`inventory.count.update` · Utilisateur avec permission dédiée · V1

- Pré : session en statut `OPEN`/`COUNTING`
- Déroulement : saisie des quantités physiques par produit
- Post : lignes de comptage enregistrées
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : produit hors périmètre de l'entrepôt compté
- Service : `InventoryService.record_count()` → `InventoryCountItemRepository.create()`/`update()`


### UC-112 — Clôturer une session d'inventaire
`inventory.count.close` · Utilisateur avec permission dédiée · V1

- Pré : session en statut `REVIEW`
- Déroulement : les écarts entre théorique et compté génèrent des `StockMovement` `INVENTORY_COUNT` explicites ; passage à `POSTED` puis `CLOSED`
- Post : stock ajusté → `InventoryCountPosted`
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Obligatoire
- Exceptions : écart au-delà d'un seuil nécessitant une approbation supplémentaire
- Service : `InventoryService.close_count_session()` → `StockMovementRepository.create()`, `InventoryCountRepository.update()`


### UC-113 — Configurer une alerte de stock bas
`inventory.alert.configure` · Utilisateur avec permission dédiée · V1

- Pré : produit existant
- Déroulement : définition d'un seuil minimal déclenchant une notification (domaine Notification)
- Post : seuil enregistré sur le produit
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `InventoryService.configure_alert()` → `ProductRepository.update()`


### UC-159 — Consulter l'historique des mouvements de stock
`inventory.movement.read` · Utilisateur avec permission dédiée · V1

- Pré : produit existant
- Déroulement : liste chronologique des `StockMovement`, avec cause explicite pour chaque variation (principe de la section 11.3)
- Post : —
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : —
- Service : `InventoryService.get_movement_history()` → `StockMovementRepository.list_by_product()`

---


## 7. App `sales` — commerce (V1)

Ventes, lignes, remises et retours. Les opérations critiques coordonnent Inventory et Finance via services et transactions.


### UC-157 — Créer un brouillon de vente
`sales.create` · Utilisateur avec permission dédiée · V1

- Pré : membre actif, organizatione active
- Déroulement : création d'une `Sale` en statut `DRAFT`, client optionnel
- Post : `Sale` créée → `SaleCreated`
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : —
- Service : `SalesService.create_draft()` → `SaleRepository.create()`


### UC-158 — Ajouter une ligne à une vente
`sales.update` · Utilisateur avec permission dédiée · V1

- Pré : vente en statut `DRAFT`
- Déroulement : produit/variante, quantité, prix unitaire ; vérification de disponibilité sans réservation
- Post : `SaleLine` créée, sous-total recalculé
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : quantité négative ou nulle, produit inactif
- Service : `SalesService.add_line()` → `SaleLineRepository.create()`


### UC-103 — Modifier / retirer une ligne d'un brouillon
`sales.update` · Utilisateur avec permission dédiée · V1

- Pré : vente en statut `DRAFT`
- Déroulement : modification quantité/prix, ou suppression de la ligne
- Post : `SaleLine` mise à jour/supprimée, totaux recalculés
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : vente déjà confirmée (non modifiable librement, invariant 4 de la section 9.1)
- Service : `SalesService.update_line()` → `SaleLineRepository.update()`/`delete()`


### UC-104 — Appliquer une remise
`sales.discount.apply` · Utilisateur avec permission dédiée (seuil élevé = permission spéciale) · V1

- Pré : vente en statut `DRAFT`
- Déroulement : remise fixe ou proportionnelle sur une ligne ou sur le total
- Post : `Discount` appliquée, totaux recalculés
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Obligatoire si la remise dépasse un seuil (section 9.3)
- Exceptions : remise dépassant le seuil sans permission spéciale
- Service : `SalesService.apply_discount()` → `SaleRepository.update()`


### UC-105 — Confirmer une vente
`sales.confirm` · Utilisateur avec permission dédiée · V1

- Pré : vente `DRAFT` avec au moins une ligne (invariant 2, section 9.1)
- Déroulement : validation des lignes, réservation du stock (UC-108), calcul des totaux avec taxes, passage `CONFIRMED`, écriture Outbox dans la même transaction
- Post : `Sale.status = CONFIRMED`, stock réservé → `SaleConfirmed`
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Obligatoire · transaction atomique (section 30) : vente + stock + audit + outbox dans le même commit
- Exceptions : quantité réservée dépassant le stock disponible (invariant 6), produit devenu inactif entre-temps
- Service : `SalesService.confirm()` → `SaleRepository.update()`, `InventoryService.reserve_stock()`, `OutboxRepository.create()`


### UC-106 — Encaisser un paiement pour une vente
`sales.payment.create` · Utilisateur avec permission dédiée · V1

- Pré : vente `CONFIRMED` ou `PARTIALLY_PAID`
- Déroulement : mode de paiement, montant, référence externe si applicable ; création `Payment` + `PaymentTransaction`
- Post : `Sale.status` → `PARTIALLY_PAID` ou `PAID` → `SalePaid`
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Obligatoire · Sensible=référence de paiement · Idempotence=Requise (clé d'idempotence, section 12.3)
- Exceptions : montant supérieur au solde restant, transaction externe échouée
- Service : `SalesService.record_payment()` → `PaymentRepository.create()`, `PaymentTransactionRepository.create()`


### UC-107 — Annuler une vente
`sales.cancel` · Utilisateur avec permission dédiée · V1

- Pré : vente non livrée (si livraison gérée)
- Déroulement : vérification du statut annulable, remboursement automatique si paiements effectués, libération du stock réservé (UC-109)
- Post : `Sale.status = CANCELLED` → `SaleCancelled`
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Obligatoire
- Exceptions : remboursement dépassant le montant payé, statut non annulable
- Service : `SalesService.cancel()` → `SaleRepository.update()`, `InventoryService.release_reservation()`, `FinanceService.create_refund()`


### UC-108 — Effectuer un retour de marchandise
`sales.return.create` · Utilisateur avec permission dédiée · V1

- Pré : vente `PAID` ou `COMPLETED`
- Déroulement : sélection des lignes/quantités retournées, motif ; création d'un `Return` (fait métier distinct, pas une suppression) ; ajustement stock `RETURN`
- Post : `Return` créé, remboursement/avoir émis → `SaleRefunded` (partiel ou total)
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Obligatoire
- Exceptions : quantité retournée supérieure à la quantité vendue
- Service : `SalesService.create_return()` → `ReturnRepository.create()`, `StockMovementRepository.create()`, `FinanceService.create_refund()`


### UC-109 — Rechercher / lister les ventes
`sales.read` · Utilisateur avec permission dédiée · V1

- Pré : membre actif
- Déroulement : filtrage par statut, client, période, organizatione
- Post : —
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : —
- Service : `SalesService.search()` → `SaleRepository.search()`


### UC-110 — Consulter le détail d'une vente
`sales.read` · Utilisateur avec permission dédiée · V1

- Pré : vente existante dans l'organisation
- Déroulement : lignes, paiements, statut, historique
- Post : —
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : vente d'une autre organisation → 404
- Service : `SalesService.get()` → `SaleRepository.get()`


### UC-111 — Imprimer / exporter un reçu
`sales.receipt.export` · Utilisateur avec permission dédiée · V1

- Pré : vente confirmée
- Déroulement : génération d'un document (PDF) à partir des données figées de la vente
- Post : fichier généré, référencé dans `Files`
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : —
- Service : `SalesService.export_receipt()` → `FileService.store()`

---


## 8. App `finance` — finance et facturation (V1)

Factures, paiements, remboursements, séquences et transactions techniques.


### UC-112 — Générer une facture depuis une vente
`finance.invoice.create` · Système (automatique) ou utilisateur avec permission dédiée · V1

- Pré : vente confirmée ou payée
- Déroulement : reprise des lignes, taxes, totaux ; `Invoice` finalisée en statut `ISSUED`, immuable
- Post : `Invoice` créée → `InvoiceGenerated`
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Obligatoire · une facture émise est un document historique, jamais modifiée après émission
- Exceptions : —
- Service : `FinanceService.generate_invoice()` → `InvoiceRepository.create()`


### UC-113 — Lister / consulter les factures
`finance.invoice.read` · Utilisateur avec permission dédiée · V1

- Pré : membre actif
- Déroulement : filtrage par client, statut, période
- Post : —
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : —
- Service : `FinanceService.search_invoices()` → `InvoiceRepository.search()`


### UC-159 — Annuler une facture (avoir)
`finance.invoice.void` · Utilisateur avec permission dédiée · V1

- Pré : facture émise, non déjà annulée
- Déroulement : émission d'un avoir (credit note) distinct plutôt qu'une suppression, conformément à l'immuabilité des documents historiques
- Post : avoir créé, facture originale marquée annulée → `InvoiceVoided`
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Obligatoire
- Exceptions : facture déjà entièrement payée sans motif de retour associé
- Service : `FinanceService.void_invoice()` → `InvoiceRepository.create_credit_note()`


### UC-157 — Enregistrer un paiement reçu (hors vente)
`finance.payment.create` · Utilisateur avec permission dédiée · V1

- Pré : client existant
- Déroulement : acompte ou paiement direct, sans vente associée, ou lié à une facture
- Post : `Payment` + `PaymentTransaction` créés, solde client mis à jour
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Obligatoire · Idempotence=Requise
- Exceptions : —
- Service : `FinanceService.record_standalone_payment()` → `PaymentRepository.create()`


### UC-158 — Rapprocher une transaction de paiement externe (webhook)
`finance.payment.reconcile` · Système (déclenché par UC-159) · V1

- Pré : `PaymentTransaction` en statut `PENDING`
- Déroulement : réception d'un webhook du prestataire, vérification de signature, mise à jour du statut (`SUCCESS`/`FAILED`)
- Post : `PaymentTransaction` mise à jour → `PaymentSucceeded` / `PaymentFailed`
- Sécurité : Scope=Organization · Audit=Obligatoire · Idempotence=Requise (un webhook peut être livré plusieurs fois) · vérification de signature obligatoire (anti-webhook forgé, section 36.1)
- Exceptions : signature invalide (rejet sans traitement), transaction externe inconnue
- Service : `FinanceService.reconcile_transaction()` → `PaymentTransactionRepository.update()`


### UC-103 — Consulter le solde client (créances)
`finance.customer_balance.read` · Utilisateur avec permission dédiée · V1

- Pré : client existant
- Déroulement : agrégation factures émises − paiements reçus
- Post : —
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : —
- Service : `FinanceService.get_customer_balance()` → `InvoiceRepository.aggregate()`, `PaymentRepository.aggregate()`


### UC-104 — Gérer un remboursement
`finance.refund.create` · Utilisateur avec permission dédiée · V1

- Pré : paiement existant
- Déroulement : remboursement total ou partiel, motif, déclenchement de l'opération chez le prestataire externe
- Post : `Refund` créé → `RefundCreated`
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Obligatoire · Idempotence=Requise
- Exceptions : remboursement supérieur au montant payé
- Service : `FinanceService.create_refund()` → `RefundRepository.create()`


### UC-105 — Consulter l'historique des transactions de paiement
`finance.transaction.read` · Utilisateur avec permission dédiée · V1

- Pré : membre actif
- Déroulement : liste des `PaymentTransaction` par période, statut, prestataire
- Post : —
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis · Sensible=identifiants de transaction (Confidential)
- Exceptions : —
- Service : `FinanceService.list_transactions()` → `PaymentTransactionRepository.search()`

---


## 9. App `cash` — caisse (V1)

Caisses, sessions, mouvements et rapprochements.


### UC-106 — Créer une caisse
`cash.register.create` · Utilisateur avec permission dédiée · V1

- Pré : organizatione existante
- Déroulement : nom, rattachement à une organizatione
- Post : `CashRegister` créée
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : —
- Service : `CashService.create_register()` → `CashRegisterRepository.create()`


### UC-107 — Ouvrir une session de caisse
`cash.session.open` · Utilisateur avec permission dédiée · V1

- Pré : caisse définie, aucune session active pour cette caisse
- Déroulement : montant de départ (fonds de caisse), date/heure d'ouverture
- Post : `CashSession` `OPEN` → `CashSessionOpened`
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Obligatoire
- Exceptions : session déjà ouverte pour cette caisse
- Service : `CashService.open_session()` → `CashSessionRepository.create()`


### UC-108 — Enregistrer un mouvement de caisse
`cash.movement.create` · Utilisateur avec permission dédiée · V1

- Pré : session de caisse ouverte
- Déroulement : type (`SALE`, `DEPOSIT`, `WITHDRAWAL`, `EXPENSE`), montant, référence
- Post : `CashMovement` créé, solde théorique mis à jour
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Obligatoire
- Exceptions : session non ouverte
- Service : `CashService.record_movement()` → `CashMovementRepository.create()`


### UC-157 — Fermer une session de caisse (rapprochement)
`cash.session.close` · Utilisateur avec permission dédiée · V1

- Pré : session active
- Déroulement : saisie du montant compté, calcul de l'écart théorique/compté
- Post : `CashSession` `CLOSED` → `CashSessionClosed`
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Obligatoire
- Exceptions : écart au-delà du seuil → approbation requise (UC-110)
- Service : `CashService.close_session()` → `CashSessionRepository.update()`, `CashReconciliationRepository.create()`


### UC-158 — Approuver un écart de rapprochement
`cash.reconciliation.approve` · Utilisateur avec permission dédiée (niveau supérieur) · V1

- Pré : `CashReconciliation` avec écart au-delà du seuil
- Déroulement : examen et validation de l'écart, commentaire obligatoire
- Post : `CashReconciliation` approuvée
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Obligatoire · séparation créateur/approbateur recommandée
- Exceptions : —
- Service : `CashService.approve_reconciliation()` → `CashReconciliationRepository.update()`


### UC-021 — Consulter l'historique des sessions de caisse
`cash.session.read` · Utilisateur avec permission dédiée · V1

- Pré : membre actif
- Déroulement : liste des sessions par caisse, période, écarts constatés
- Post : —
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : —
- Service : `CashService.list_sessions()` → `CashSessionRepository.search()`

---


## 10. App `expenses` — dépenses (V1)

Dépenses, justificatifs via `core.files` et approbations.


### UC-022 — Créer une catégorie de dépense
`expenses.category.create` · Utilisateur avec permission dédiée · V1

- Pré : membre actif
- Déroulement : nom, compte comptable associé (si Accounting activé)
- Post : catégorie créée
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `ExpensesService.create_category()` → `ExpenseCategoryRepository.create()`


### UC-023 — Créer une dépense
`expenses.create` · Utilisateur avec permission dédiée · V1

- Pré : membre actif
- Déroulement : catégorie, montant, devise, date, bénéficiaire, justificatif (fichier) ; statut `PENDING` si approbation requise, `APPROVED` sinon
- Post : `Expense` créée → `ExpenseCreated`
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Obligatoire
- Exceptions : justificatif manquant si obligatoire par politique
- Service : `ExpensesService.create_expense()` → `ExpenseRepository.create()`


### UC-159 — Modifier une dépense (avant approbation)
`expenses.update` · Créateur de la dépense · V1

- Pré : dépense en statut `PENDING`
- Déroulement : correction du montant, de la catégorie, du justificatif
- Post : `Expense` mise à jour
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Obligatoire
- Exceptions : dépense déjà approuvée/rejetée (non modifiable)
- Service : `ExpensesService.update_expense()` → `ExpenseRepository.update()`


### UC-157 — Approuver ou rejeter une dépense
`expenses.approve` · Utilisateur avec permission dédiée · V1

- Pré : dépense `PENDING`
- Déroulement : examen, commentaire, décision ; créateur ≠ approbateur (section 15.2)
- Post : `Expense` `APPROVED`/`REJECTED` → `ExpenseApproved` / `ExpenseRejected`
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Obligatoire · séparation des responsabilités (le créateur ne peut pas approuver sa propre dépense)
- Exceptions : tentative d'auto-approbation
- Service : `ExpensesService.review_expense()` → `ExpenseApprovalRepository.create()`, `ExpenseRepository.update()`


### UC-158 — Rechercher / lister les dépenses
`expenses.read` · Utilisateur avec permission dédiée · V1

- Pré : membre actif
- Déroulement : filtrage par catégorie, statut, période, bénéficiaire
- Post : —
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : —
- Service : `ExpensesService.search()` → `ExpenseRepository.search()`

---


## 11. App `notifications` — notifications (V1)

Notifications, livraisons et préférences ; consomme des événements.


### UC-159 — Envoyer une notification (système)
`notifications.send` · Système ou module métier · V1

- Pré : événement déclencheur survenu
- Déroulement : création `Notification` (destinataire, canal, contenu), mise en file Huey, `NotificationDelivery` créée pour suivre l'état
- Post : `Notification` en attente d'envoi
- Sécurité : Scope=Organization · Audit=Non requis · respect des préférences utilisateur (UC-158)
- Exceptions : aucun canal actif pour l'utilisateur
- Service : `NotificationService.send()` → `NotificationRepository.create()`, `NotificationDeliveryRepository.create()`


### UC-157 — Marquer une notification comme lue
`notifications.read.mark_read` · Utilisateur connecté · V1

- Pré : notification reçue
- Déroulement : mise à jour du statut de lecture
- Post : `Notification.status = READ`
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : notification d'un autre utilisateur
- Service : `NotificationService.mark_read()` → `NotificationRepository.update()`


### UC-158 — Configurer ses préférences de notification
`notifications.preferences.update` · Utilisateur authentifié · V1

- Pré : connecté
- Déroulement : activation/désactivation par canal (in-app, email, SMS, push)
- Post : préférences mises à jour
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `NotificationService.update_preferences()` → `UserRepository.update()`


### UC-159 — Lister ses notifications
`notifications.read.list` · Utilisateur connecté · V1

- Pré : connecté
- Déroulement : liste paginée, filtrable par lu/non lu
- Post : —
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `NotificationService.list()` → `NotificationRepository.list_by_user()`

---


## 12. App `reporting` — reporting (V1)

Rapports et exports ; lecture seule vis-à-vis des données transactionnelles.


### UC-157 — Générer un rapport de ventes
`reports.sales.read` · Utilisateur avec permission dédiée · V1

- Pré : données de vente existantes
- Déroulement : chiffre d'affaires, marge, ventes par produit/organizatione, sur une période
- Post : rapport structuré (JSON/CSV/PDF)
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : —
- Service : `ReportingService.generate_sales_report()` → `SaleRepository.aggregate()`


### UC-158 — Générer un rapport de stock
`reports.inventory.read` · Utilisateur avec permission dédiée · V1

- Pré : données de stock existantes
- Déroulement : stock dormant, rotation, valorisation
- Post : rapport structuré
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : —
- Service : `ReportingService.generate_inventory_report()` → `StockRepository.aggregate()`


### UC-159 — Générer un rapport financier
`reports.finance.read` · Utilisateur avec permission dédiée · V1

- Pré : données financières existantes
- Déroulement : encaissements, créances, performance commerciale
- Post : rapport structuré
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis · Sensible=agrégats financiers (Confidential)
- Exceptions : —
- Service : `ReportingService.generate_finance_report()` → `PaymentRepository.aggregate()`, `InvoiceRepository.aggregate()`


### UC-157 — Générer un rapport de dépenses
`reports.expenses.read` · Utilisateur avec permission dédiée · V1

- Pré : données de dépenses existantes
- Déroulement : dépenses par catégorie, par période, par bénéficiaire
- Post : rapport structuré
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : —
- Service : `ReportingService.generate_expense_report()` → `ExpenseRepository.aggregate()`


### UC-158 — Exporter un rapport
`reports.export` · Utilisateur avec permission dédiée · V1

- Pré : rapport généré
- Déroulement : export CSV ou PDF, calcul déporté vers Huey si volumineux
- Post : fichier généré, référencé dans Files
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Obligatoire (export = donnée sortant du périmètre applicatif, règle 9, section 47)
- Exceptions : volume trop important pour un traitement synchrone
- Service : `ReportingService.export()` → `FileService.store()`

---


## 13. App `sync` — synchronisation offline (Fondation V1)

Opérations mobiles, idempotence et conflits.


### UC-159 — Synchroniser un lot d'opérations offline
`sync.operations.submit` · Appareil mobile authentifié · V1

- Pré : opérations en attente créées hors ligne
- Déroulement : envoi d'un lot avec `client_operation_id` par opération ; exécution en transactions ; retour des résultats et références créées
- Post : `MobileOperation` traitées → événements métier correspondants (`SaleCreated`, `StockMoved`, etc.)
- Sécurité : Scope=Organization · Audit=Obligatoire · Idempotence=Requise (garantie par `client_operation_id`, section 22.3) — une opération rejouée trois fois ne produit qu'un seul effet
- Exceptions : opération invalide, conflit métier (UC-157)
- Service : `SyncService.submit_batch()` → `MobileOperationRepository.create()`, dispatch vers le service métier concerné


### UC-157 — Résoudre un conflit de synchronisation
`sync.conflict.resolve` · Système, avec escalade utilisateur si nécessaire · V1

- Pré : `SyncConflict` détecté (stale version, état incompatible, autorisation changée, opération dupliquée, conflit métier)
- Déroulement : application de la règle métier explicite définie pour le type de conflit (section 22.4) ; les conflits financiers et de stock ne sont jamais résolus par un choix arbitraire silencieux
- Post : conflit résolu ou escaladé
- Sécurité : Scope=Organization · Audit=Obligatoire
- Exceptions : conflit non résolvable automatiquement → statut `CONFLICT` visible côté utilisateur
- Service : `SyncService.resolve_conflict()` → `SyncConflictRepository.update()`


### UC-158 — Enregistrer un appareil mobile pour la synchronisation
`sync.device.register` · Utilisateur authentifié (mobile) · V1

- Pré : `Device` déjà enregistré côté IAM (UC-103)
- Déroulement : association de l'appareil au contexte de synchronisation (dernier point de sync connu)
- Post : appareil prêt à synchroniser
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `SyncService.register_device()` → `DeviceRepository.update()`

---


## 14. App `procurement` — achats (V1+)

Fournisseurs, commandes, réceptions et factures fournisseur.


### UC-159 — Créer un fournisseur
`procurement.supplier.create` · Utilisateur avec permission dédiée · V1+

- Pré : membre actif
- Déroulement : raison sociale, contact, conditions de paiement
- Post : `Supplier` créé
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `ProcurementService.create_supplier()` → `SupplierRepository.create()`


### UC-157 — Modifier un fournisseur
`procurement.supplier.update` · Utilisateur avec permission dédiée · V1+

- Pré : fournisseur existant
- Déroulement : mise à jour des informations
- Post : `Supplier` mis à jour
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `ProcurementService.update_supplier()` → `SupplierRepository.update()`


### UC-158 — Créer une commande d'achat
`procurement.po.create` · Utilisateur avec permission dédiée · V1+

- Pré : fournisseur existant
- Déroulement : lignes (produit, quantité, prix attendu), date de livraison souhaitée ; statut `DRAFT`
- Post : `PurchaseOrder` créée
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : —
- Service : `ProcurementService.create_po()` → `PurchaseOrderRepository.create()`


### UC-159 — Soumettre une commande d'achat pour approbation
`procurement.po.submit` · Créateur de la commande · V1+

- Pré : commande `DRAFT` avec au moins une ligne
- Déroulement : passage `SUBMITTED`
- Post : `PurchaseOrder.status = SUBMITTED`
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : —
- Service : `ProcurementService.submit_po()` → `PurchaseOrderRepository.update()`


### UC-157 — Approuver une commande d'achat
`procurement.po.approve` · Utilisateur avec permission dédiée (séparation créateur/approbateur) · V1+

- Pré : commande `SUBMITTED`
- Déroulement : validation, passage `APPROVED`
- Post : `PurchaseOrder.status = APPROVED`
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Obligatoire · séparation des responsabilités recommandée au-delà d'un seuil
- Exceptions : —
- Service : `ProcurementService.approve_po()` → `PurchaseOrderRepository.update()`


### UC-158 — Réceptionner une commande (totale ou partielle)
`procurement.receipt.create` · Utilisateur avec permission dédiée · V1+

- Pré : commande `APPROVED` ou `PARTIALLY_RECEIVED`
- Déroulement : création d'un `GoodsReceipt`, déclenchement des mouvements de stock correspondants (UC-105) — la réception est l'événement qui déclenche le mouvement, jamais la commande elle-même (section 10.4)
- Post : `GoodsReceipt` créé, stock mis à jour, `PurchaseOrder.status` → `PARTIALLY_RECEIVED`/`RECEIVED`
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Obligatoire · Idempotence=Requise (une réception ne doit pas être comptée deux fois)
- Exceptions : quantité reçue supérieure à la quantité commandée (selon politique de tolérance)
- Service : `ProcurementService.receive_goods()` → `GoodsReceiptRepository.create()`, `InventoryService.receive_stock()`


### UC-159 — Enregistrer une facture fournisseur
`procurement.supplier_invoice.create` · Utilisateur avec permission dédiée · V1+

- Pré : fournisseur existant (facture indépendante de la commande, section 10.5 : `PurchaseOrder ≠ SupplierInvoice`)
- Déroulement : montant, lignes, rattachement optionnel à une ou plusieurs commandes/réceptions
- Post : `SupplierInvoice` créée
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Obligatoire
- Exceptions : —
- Service : `ProcurementService.create_supplier_invoice()` → `SupplierInvoiceRepository.create()`


### UC-157 — Clôturer une commande d'achat
`procurement.po.close` · Utilisateur avec permission dédiée · V1+

- Pré : commande entièrement reçue et facturée (ou clôture manuelle justifiée)
- Déroulement : passage `CLOSED`
- Post : `PurchaseOrder.status = CLOSED`
- Sécurité : Scope=Organization hierarchy (target Organization + `propagate`) · Audit=Non requis
- Exceptions : —
- Service : `ProcurementService.close_po()` → `PurchaseOrderRepository.update()`

---


## 15. App `accounting` — comptabilité (V1+)

Plan comptable, journaux, écritures et exercices.


### UC-158 — Configurer le plan comptable
`accounting.chart.configure` · Utilisateur avec permission dédiée · V1+

- Pré : organisation active
- Déroulement : import d'un plan standard ou création d'un plan personnalisé
- Post : `ChartOfAccounts` configuré
- Sécurité : Scope=Organization · Audit=Obligatoire
- Exceptions : —
- Service : `AccountingService.configure_chart()` → `ChartOfAccountsRepository.create()`


### UC-159 — Créer un compte comptable
`accounting.account.create` · Utilisateur avec permission dédiée · V1+

- Pré : plan comptable existant
- Déroulement : code, nom, catégorie (asset/liability/equity/revenue/expense)
- Post : `Account` créé
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : code déjà utilisé
- Service : `AccountingService.create_account()` → `AccountRepository.create()`


### UC-157 — Créer un journal comptable
`accounting.journal.create` · Utilisateur avec permission dédiée · V1+

- Pré : organisation active
- Déroulement : regroupement des écritures par nature (achats, ventes, banque, opérations diverses)
- Post : `Journal` créé
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `AccountingService.create_journal()` → `JournalRepository.create()`


### UC-158 — Poster une écriture comptable manuelle
`accounting.entry.post` · Utilisateur avec permission dédiée · V1+

- Pré : journal existant, comptes existants
- Déroulement : lignes débit/crédit ; invariant fondamental `Σ Débits = Σ Crédits` (section 13.5) vérifié avant la validation
- Post : `JournalEntry` postée, immuable sur ses éléments fondamentaux → écriture comptabilisée
- Sécurité : Scope=Organization · Audit=Obligatoire
- Exceptions : déséquilibre débit/crédit (rejet, jamais de correction automatique silencieuse)
- Service : `AccountingService.post_entry()` → `JournalEntryRepository.create()`, `JournalEntryLineRepository.create()`


### UC-159 — Générer une écriture automatique depuis une transaction métier
`accounting.entry.auto_generate` · Système (déclenché par UC-105, UC-112, UC-113, etc.) · V1+

- Pré : transaction métier confirmée (vente, dépense approuvée, paiement)
- Déroulement : traduction automatique en écriture équilibrée selon les règles du plan comptable
- Post : `JournalEntry` créée → comptabilisation automatique
- Sécurité : Scope=Organization · Audit=Obligatoire · Idempotence=Requise (ne pas comptabiliser deux fois la même vente)
- Exceptions : compte comptable manquant pour le type de transaction (configuration incomplète)
- Service : `AccountingService.auto_post_entry()` → `JournalEntryRepository.create()`


### UC-157 — Clôturer un exercice comptable
`accounting.fiscal_year.close` · Utilisateur avec permission dédiée (niveau élevé) · V1+

- Pré : exercice en cours, toutes les écritures de la période postées
- Déroulement : verrouillage des écritures de la période, calcul des soldes de clôture
- Post : `FiscalYear.is_closed = True`
- Sécurité : Scope=Organization · Audit=Obligatoire · irréversible (ou réversible seulement par une action distincte fortement tracée)
- Exceptions : écritures en brouillon non résolues
- Service : `AccountingService.close_fiscal_year()` → `FiscalYearRepository.update()`


### UC-158 — Générer un rapport comptable (bilan / résultat)
`accounting.report.generate` · Utilisateur avec permission dédiée · V1+

- Pré : écritures postées sur la période
- Déroulement : agrégation par compte et par catégorie
- Post : rapport structuré
- Sécurité : Scope=Organization · Audit=Non requis · Sensible=données financières (Confidential)
- Exceptions : —
- Service : `AccountingService.generate_report()` → `JournalEntryLineRepository.aggregate()`

---


## 16. App `integrations` — intégrations externes (V1+)

Credentials, webhooks et livraisons externes.


### UC-159 — Activer une intégration pour l'organisation
`integrations.enable` · Utilisateur avec permission dédiée · V1+

- Pré : intégration disponible au catalogue
- Déroulement : activation d'un `Provider` externe (email, SMS, comptabilité, etc.)
- Post : `Integration` créée
- Sécurité : Scope=Organization · Audit=Obligatoire
- Exceptions : intégration non incluse dans le plan (dépendance Subscription, UC-105)
- Service : `IntegrationsService.enable()` → `IntegrationRepository.create()`


### UC-157 — Configurer les identifiants d'un prestataire
`integrations.credential.configure` · Utilisateur avec permission dédiée · V1+

- Pré : intégration activée
- Déroulement : saisie des secrets, stockage protégé (jamais en clair, jamais loggé)
- Post : `Credential` créé
- Sécurité : Scope=Organization · Audit=Obligatoire · Sensible=secrets d'intégration (Highly Sensitive)
- Exceptions : format de clé invalide
- Service : `IntegrationsService.configure_credential()` → `CredentialRepository.create()`


### UC-158 — Créer un point de terminaison webhook
`integrations.webhook.create` · Utilisateur avec permission dédiée · V1+

- Pré : intégration activée
- Déroulement : URL cible, authentification, événements souscrits
- Post : `WebhookEndpoint` créé
- Sécurité : Scope=Organization · Audit=Obligatoire
- Exceptions : URL non joignable (test de connectivité recommandé à la création)
- Service : `IntegrationsService.create_webhook_endpoint()` → `WebhookEndpointRepository.create()`


### UC-159 — Recevoir et traiter un webhook entrant
`integrations.webhook.receive` · Système (prestataire externe) · V1+

- Pré : `WebhookEndpoint` configuré
- Déroulement : vérification de signature, création `WebhookDelivery`, dispatch vers le domaine concerné (ex. UC-158 pour un paiement)
- Post : `WebhookDelivery` `ACKNOWLEDGED` ou `FAILED`
- Sécurité : Scope=Organization · Audit=Obligatoire · Idempotence=Requise · rejet systématique si signature invalide (anti-webhook forgé)
- Exceptions : signature invalide, payload malformé
- Service : `IntegrationsService.receive_webhook()` → `WebhookDeliveryRepository.create()`


### UC-157 — Consulter l'historique de livraison des webhooks
`integrations.webhook.read` · Utilisateur avec permission dédiée · V1+

- Pré : webhook configuré
- Déroulement : liste des tentatives, statuts, codes de réponse
- Post : —
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `IntegrationsService.list_deliveries()` → `WebhookDeliveryRepository.search()`


### UC-158 — Relancer une livraison de webhook échouée
`integrations.webhook.retry` · Utilisateur avec permission dédiée · V1+

- Pré : `WebhookDelivery` `FAILED`, sous le seuil de tentatives
- Déroulement : nouvelle tentative de livraison
- Post : `WebhookDelivery` `RETRYING`
- Sécurité : Scope=Organization · Audit=Obligatoire
- Exceptions : seuil de tentatives dépassé (statut `DEAD`)
- Service : `IntegrationsService.retry_delivery()` → `WebhookDeliveryRepository.update()`

---


## 17. App `messaging` — messagerie (V2+)

Conversations, messages et collaboration.


### UC-159 — Créer une conversation
`messaging.conversation.create` · Utilisateur authentifié · V2+

- Pré : membre actif
- Déroulement : type (`DIRECT`, `GROUP`, `ORGANIZATION`, `BRANCH`, `CONTEXTUAL`, `SYSTEM`) ; si `CONTEXTUAL`, référence `context_type`/`context_id` vers un objet métier générique, avec autorisation fournie par le domaine propriétaire de cet objet
- Post : `Conversation` créée → `ConversationCreated`
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `MessagingService.create_conversation()` → `ConversationRepository.create()`


### UC-157 — Ajouter un membre à une conversation
`messaging.member.add` · Membre de la conversation avec droits · V2+

- Pré : conversation existante
- Déroulement : création `ThreadMember` en statut `INVITED`/`ACTIVE`
- Post : `ThreadMember` créé → `MemberAdded`
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `MessagingService.add_member()` → `ThreadMemberRepository.create()`


### UC-158 — Envoyer un message
`messaging.message.create` · Membre actif de la conversation · V2+

- Pré : `ThreadMember` `ACTIVE` — connaître un `conversation_id` ne suffit jamais à y écrire, il faut être membre actif (section 18.10)
- Déroulement : contenu, type (`TEXT`/`SYSTEM`/`EVENT`/`FILE`)
- Post : `Message` créé → `MessageCreated`
- Sécurité : Scope=Organization · Audit=Non requis · rate limiting et taille maximale (section 18.12)
- Exceptions : utilisateur non membre actif de la conversation
- Service : `MessagingService.send_message()` → `MessageRepository.create()`


### UC-159 — Joindre un fichier à un message
`messaging.attachment.create` · Membre actif de la conversation · V2+

- Pré : message existant, fichier déjà validé par le pipeline Files (UC-103)
- Déroulement : `MessageAttachment` ne référence jamais le binaire directement, uniquement `File`
- Post : `MessageAttachment` créé
- Sécurité : Scope=Organization · Audit=Non requis · nombre de pièces jointes limité (anti-abus, section 18.12)
- Exceptions : —
- Service : `MessagingService.attach_file()` → `MessageAttachmentRepository.create()`


### UC-157 — Mentionner un utilisateur dans un message
`messaging.mention.create` · Membre actif de la conversation · V2+

- Pré : utilisateur mentionné membre de la conversation
- Déroulement : `MessageMention` créée, déclenche une notification (UC-159)
- Post : `MessageMention` créée → `MessageMentioned`
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : mention d'un utilisateur non membre de la conversation
- Service : `MessagingService.create_mention()` → `MessageMentionRepository.create()`


### UC-158 — Réagir à un message
`messaging.reaction.create` · Membre actif de la conversation · V2+

- Pré : message existant
- Déroulement : ajout d'une réaction depuis une liste contrôlée (anti-abus, section 18.7)
- Post : `MessageReaction` créée
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : réaction hors liste autorisée
- Service : `MessagingService.add_reaction()` → `MessageReactionRepository.create()`


### UC-159 — Marquer une conversation comme lue
`messaging.read_state.update` · Membre actif de la conversation · V2+

- Pré : conversation existante
- Déroulement : mise à jour du dernier message lu et du timestamp
- Post : `MessageReadState` mis à jour → `MessageRead`
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `MessagingService.mark_read()` → `MessageReadStateRepository.update()`


### UC-157 — Retirer un membre d'une conversation
`messaging.member.remove` · Membre de la conversation avec droits · V2+

- Pré : membre actif ciblé
- Déroulement : passage `ThreadMember.status = REMOVED`
- Post : `ThreadMember` retiré
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `MessagingService.remove_member()` → `ThreadMemberRepository.update()`


### UC-158 — Modifier un message (avec historique)
`messaging.message.update` · Auteur du message · V2+

- Pré : édition autorisée par la politique de rétention (section 18.9)
- Déroulement : le contenu modifié est enregistré, l'ancien contenu conservé dans `MessageEditHistory` — jamais d'écrasement silencieux d'un fait historique
- Post : `Message` mis à jour, `MessageEditHistory` créé
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : édition désactivée par politique, message trop ancien
- Service : `MessagingService.edit_message()` → `MessageRepository.update()`, `MessageEditHistoryRepository.create()`


### UC-159 — Archiver une conversation
`messaging.conversation.archive` · Membre avec droits · V2+

- Pré : conversation existante
- Déroulement : archivage selon la politique de rétention (section 18.11), suppression logique et purge différée des pièces jointes
- Post : `Conversation` archivée
- Sécurité : Scope=Organization · Audit=Non requis
- Exceptions : —
- Service : `MessagingService.archive_conversation()` → `ConversationRepository.update()`

---


## 18. Matrice de synthèse

| ID | Cas d'utilisation | App | Priorité | Permission / capacité | Acteur |
|---|---|---|---|---|---|

| UC-001 | Télécharger un fichier | `core` | V1 | `files.create` | Utilisateur authentifié |

| UC-002 | Consulter / obtenir l'URL d'un fichier | `core` | V1 | `files.read` | Utilisateur avec accès au contexte organisationnel |

| UC-003 | Supprimer un fichier | `core` | V1 | `files.delete` | Utilisateur avec permission dédiée |

| UC-004 | Lister les fichiers rattachés à une entité | `core` | V1 | `files.read` | Utilisateur avec accès à l'entité concernée |

| UC-005 | Consulter l'audit log | `core` | V1 | `audit.read` | Utilisateur avec permission dédiée |

| UC-006 | Consulter les événements de sécurité | `core` | V1 | `audit.security_event.read` | Utilisateur avec permission dédiée (niveau élevé) |

| UC-007 | Exporter l'audit log | `core` | V1 | `audit.export` | Utilisateur avec permission dédiée (niveau élevé) |

| UC-008 | Écrire un événement dans l'Outbox | `core` | V1 | `events.outbox.write` | Système (interne, invoqué par chaque UC state-changing) |

| UC-009 | Traiter un message Outbox (worker Huey) | `core` | V1 | `events.outbox.process` | Système (Huey) |

| UC-010 | Rejouer un message Outbox en échec | `core` | V1 | `events.outbox.retry` | Utilisateur avec permission d'exploitation (ops) |

| UC-011 | Marquer un message Outbox comme DEAD | `core` | V1 | `events.outbox.mark_dead` | Système (après N tentatives) |

| UC-012 | Dédupliquer un message entrant | `core` | V1 | `core.messages.process` | Service applicatif / consommateur |

| UC-013 | Créer un compte utilisateur | `iam` | V1 | `iam.user.register` | Visiteur |

| UC-014 | Activer un compte utilisateur | `iam` | V1 | `iam.user.activate` | Utilisateur non authentifié |

| UC-015 | Se connecter (login) | `iam` | V1 | `iam.session.login` | Utilisateur non authentifié |

| UC-016 | Se déconnecter (logout) | `iam` | V1 | `iam.session.logout` | Utilisateur authentifié |

| UC-017 | Vérifier un code MFA à la connexion | `iam` | V1 | `iam.mfa.verify` | Utilisateur en cours d'authentification |

| UC-018 | Changer son mot de passe | `iam` | V1 | `iam.user.password.change` | Utilisateur authentifié |

| UC-019 | Demander une réinitialisation de mot de passe | `iam` | V1 | `iam.user.password.reset_request` | Utilisateur non authentifié |

| UC-020 | Réinitialiser son mot de passe via token | `iam` | V1 | `iam.user.password.reset_confirm` | Utilisateur non authentifié |

| UC-021 | Lister ses sessions actives | `iam` | V1 | `iam.session.list` | Utilisateur authentifié |

| UC-022 | Révoquer une session | `iam` | V1 | `iam.session.revoke` | Utilisateur authentifié |

| UC-023 | Activer la MFA | `iam` | V1 | `iam.mfa.enable` | Utilisateur authentifié |

| UC-024 | Désactiver la MFA | `iam` | V1 | `iam.mfa.disable` | Utilisateur authentifié |

| UC-025 | Enregistrer un appareil (Device) | `iam` | V1 | `iam.device.register` | Utilisateur authentifié (mobile) |

| UC-026 | Révoquer un appareil | `iam` | V1 | `iam.device.revoke` | Utilisateur authentifié |

| UC-027 | Consulter son profil | `iam` | V1 | `iam.user.profile.read` | Utilisateur authentifié |

| UC-028 | Mettre à jour son profil | `iam` | V1 | `iam.user.profile.update` | Utilisateur authentifié |

| UC-029 | Créer ou modifier un rôle personnalisé | `iam` | V1 | `iam.roles.manage` | Utilisateur habilité |

| UC-030 | Créer une organisation racine | `iam` | V1 | `iam.organizations.create` | Utilisateur authentifié |

| UC-031 | Mettre à jour les paramètres d'une organisation | `iam` | V1 | `iam.organizations.update` | Utilisateur avec permission iam.organizations.update |

| UC-032 | Désactiver une organisation | `iam` | V1 | `iam.organizations.deactivate` | Utilisateur OWNER |

| UC-033 | Inviter un utilisateur (créer un membership) | `iam` | V1 | `iam.members.create` | Utilisateur avec permission iam.members.create |

| UC-034 | Accepter une invitation | `iam` | V1 | `iam.members.accept` | Utilisateur invité |

| UC-035 | Modifier les affectations de rôle d'un membre | `iam` | V1 | `iam.role_assignments.manage` | Utilisateur habilité |

| UC-036 | Définir le périmètre organisationnel d'un membre | `iam` | V1 | `iam.role_assignments.manage` | Utilisateur habilité |

| UC-037 | Révoquer un membership | `iam` | V1 | `iam.members.revoke` | Utilisateur avec permission iam.members.revoke |

| UC-038 | Lister les membres d'une organisation | `iam` | V1 | `iam.members.read` | Utilisateur avec permission membership.read |

| UC-039 | Créer une sous-organisation | `iam` | V1 | `iam.organizations.create` | Utilisateur habilité |

| UC-040 | Consulter la hiérarchie organisationnelle | `iam` | V1 | `iam.organizations.read` | Membre actif |

| UC-041 | Déplacer une organisation dans la hiérarchie | `iam` | V1 | `iam.organizations.move` | Utilisateur habilité |

| UC-042 | Attribuer un rôle à une Membership | `iam` | V1 | `iam.roles.assign` | Utilisateur habilité |

| UC-043 | Révoquer une affectation de rôle | `iam` | V1 | `iam.roles.assign` | Utilisateur habilité |

| UC-044 | Consulter les accès effectifs d'une Membership | `iam` | V1 | `iam.authorization.read` | Utilisateur habilité |

| UC-045 | Souscrire à un plan | `subscriptions` | V1 | `subscription.create` | Propriétaire de l'organisation |

| UC-046 | Changer de plan (upgrade/downgrade) | `subscriptions` | V1 | `subscription.update` | Propriétaire de l'organisation |

| UC-047 | Annuler un abonnement | `subscriptions` | V1 | `subscription.cancel` | Propriétaire de l'organisation |

| UC-048 | Consulter l'utilisation vs quota du plan | `subscriptions` | V1 | `subscription.usage.read` | Utilisateur avec droits d'administration |

| UC-049 | Vérifier qu'une fonctionnalité est incluse dans le plan (garde d'accès) | `subscriptions` | V1 | `subscription.feature.check` | Système (interne, appelé par les autres services) |

| UC-050 | Renouveler un abonnement (tâche système) | `subscriptions` | V1 | `subscription.renew` | Système (tâche planifiée Huey) |

| UC-051 | Créer une catégorie | `catalog` | V1 | `catalog.category.create` | Utilisateur avec permission dédiée |

| UC-052 | Modifier une catégorie | `catalog` | V1 | `catalog.category.update` | Utilisateur avec permission dédiée |

| UC-053 | Désactiver une catégorie | `catalog` | V1 | `catalog.category.deactivate` | Utilisateur avec permission dédiée |

| UC-054 | Créer un produit | `catalog` | V1 | `catalog.product.create` | Utilisateur avec permission dédiée |

| UC-055 | Modifier un produit | `catalog` | V1 | `catalog.product.update` | Utilisateur avec permission dédiée |

| UC-056 | Désactiver un produit | `catalog` | V1 | `catalog.product.deactivate` | Utilisateur avec permission dédiée |

| UC-057 | Rechercher / lister des produits | `catalog` | V1 | `catalog.product.read` | Utilisateur avec membership actif |

| UC-058 | Consulter le détail d'un produit | `catalog` | V1 | `catalog.product.read` | Utilisateur avec membership actif |

| UC-059 | Créer une variante de produit | `catalog` | V1 | `catalog.variant.create` | Utilisateur avec permission dédiée |

| UC-060 | Modifier une variante | `catalog` | V1 | `catalog.variant.update` | Utilisateur avec permission dédiée |

| UC-061 | Désactiver une variante | `catalog` | V1 | `catalog.variant.deactivate` | Utilisateur avec permission dédiée |

| UC-062 | Créer une unité de mesure | `catalog` | V1 | `catalog.uom.create` | Utilisateur avec permission dédiée |

| UC-063 | Définir une conversion d'unité | `catalog` | V1 | `catalog.uom.convert` | Utilisateur avec permission dédiée |

| UC-064 | Créer une règle de taxe | `catalog` | V1 | `catalog.tax.create` | Utilisateur avec permission dédiée |

| UC-065 | Modifier une règle de taxe (avec historisation) | `catalog` | V1 | `catalog.tax.update` | Utilisateur avec permission dédiée |

| UC-066 | Créer un client | `crm` | V1 | `crm.customer.create` | Utilisateur avec permission dédiée |

| UC-067 | Modifier un client | `crm` | V1 | `crm.customer.update` | Utilisateur avec permission dédiée |

| UC-068 | Désactiver un client | `crm` | V1 | `crm.customer.deactivate` | Utilisateur avec permission dédiée |

| UC-069 | Rechercher un client | `crm` | V1 | `crm.customer.read` | Utilisateur avec permission dédiée |

| UC-070 | Consulter le détail d'un client | `crm` | V1 | `crm.customer.read` | Utilisateur avec permission dédiée |

| UC-071 | Ajouter une adresse à un client | `crm` | V1 | `crm.customer.address.create` | Utilisateur avec permission dédiée |

| UC-072 | Ajouter un contact à un client | `crm` | V1 | `crm.customer.contact.create` | Utilisateur avec permission dédiée |

| UC-073 | Modifier / supprimer un contact | `crm` | V1 | `crm.customer.contact.update` | Utilisateur avec permission dédiée |

| UC-074 | Consulter l'historique d'activité d'un client | `crm` | V1 | `crm.customer.activity.read` | Utilisateur avec permission dédiée |

| UC-075 | Créer un entrepôt | `inventory` | V1 | `inventory.warehouse.create` | Utilisateur avec permission dédiée |

| UC-076 | Consulter le stock disponible | `inventory` | V1 | `inventory.stock.read` | Utilisateur avec permission dédiée |

| UC-077 | Réapprovisionner (entrée en stock) | `inventory` | V1 | `inventory.stock.receive` | Utilisateur avec permission dédiée |

| UC-078 | Ajuster le stock | `inventory` | V1 | `inventory.stock.adjust` | Utilisateur avec permission dédiée |

| UC-079 | Transférer du stock entre organizationes | `inventory` | V1 | `inventory.transfer.create` | Utilisateur avec permission dédiée |

| UC-080 | Réserver du stock | `inventory` | V1 | `inventory.reservation.create` | Système (déclenché par UC-105) ou utilisateur avec permission dédiée |

| UC-081 | Libérer une réservation de stock | `inventory` | V1 | `inventory.reservation.release` | Système (déclenché par UC-107) ou utilisateur avec permission dédiée |

| UC-082 | Planifier une session d'inventaire | `inventory` | V1 | `inventory.count.create` | Utilisateur avec permission dédiée |

| UC-083 | Saisir les comptages d'une session d'inventaire | `inventory` | V1 | `inventory.count.update` | Utilisateur avec permission dédiée |

| UC-084 | Clôturer une session d'inventaire | `inventory` | V1 | `inventory.count.close` | Utilisateur avec permission dédiée |

| UC-085 | Configurer une alerte de stock bas | `inventory` | V1 | `inventory.alert.configure` | Utilisateur avec permission dédiée |

| UC-086 | Consulter l'historique des mouvements de stock | `inventory` | V1 | `inventory.movement.read` | Utilisateur avec permission dédiée |

| UC-087 | Créer un brouillon de vente | `sales` | V1 | `sales.create` | Utilisateur avec permission dédiée |

| UC-088 | Ajouter une ligne à une vente | `sales` | V1 | `sales.update` | Utilisateur avec permission dédiée |

| UC-089 | Modifier / retirer une ligne d'un brouillon | `sales` | V1 | `sales.update` | Utilisateur avec permission dédiée |

| UC-090 | Appliquer une remise | `sales` | V1 | `sales.discount.apply` | Utilisateur avec permission dédiée (seuil élevé = permission spéciale) |

| UC-091 | Confirmer une vente | `sales` | V1 | `sales.confirm` | Utilisateur avec permission dédiée |

| UC-092 | Encaisser un paiement pour une vente | `sales` | V1 | `sales.payment.create` | Utilisateur avec permission dédiée |

| UC-093 | Annuler une vente | `sales` | V1 | `sales.cancel` | Utilisateur avec permission dédiée |

| UC-094 | Effectuer un retour de marchandise | `sales` | V1 | `sales.return.create` | Utilisateur avec permission dédiée |

| UC-095 | Rechercher / lister les ventes | `sales` | V1 | `sales.read` | Utilisateur avec permission dédiée |

| UC-096 | Consulter le détail d'une vente | `sales` | V1 | `sales.read` | Utilisateur avec permission dédiée |

| UC-097 | Imprimer / exporter un reçu | `sales` | V1 | `sales.receipt.export` | Utilisateur avec permission dédiée |

| UC-098 | Générer une facture depuis une vente | `finance` | V1 | `finance.invoice.create` | Système (automatique) ou utilisateur avec permission dédiée |

| UC-099 | Lister / consulter les factures | `finance` | V1 | `finance.invoice.read` | Utilisateur avec permission dédiée |

| UC-100 | Annuler une facture (avoir) | `finance` | V1 | `finance.invoice.void` | Utilisateur avec permission dédiée |

| UC-101 | Enregistrer un paiement reçu (hors vente) | `finance` | V1 | `finance.payment.create` | Utilisateur avec permission dédiée |

| UC-102 | Rapprocher une transaction de paiement externe (webhook) | `finance` | V1 | `finance.payment.reconcile` | Système (déclenché par UC-159) |

| UC-103 | Consulter le solde client (créances) | `finance` | V1 | `finance.customer_balance.read` | Utilisateur avec permission dédiée |

| UC-104 | Gérer un remboursement | `finance` | V1 | `finance.refund.create` | Utilisateur avec permission dédiée |

| UC-105 | Consulter l'historique des transactions de paiement | `finance` | V1 | `finance.transaction.read` | Utilisateur avec permission dédiée |

| UC-106 | Créer une caisse | `cash` | V1 | `cash.register.create` | Utilisateur avec permission dédiée |

| UC-107 | Ouvrir une session de caisse | `cash` | V1 | `cash.session.open` | Utilisateur avec permission dédiée |

| UC-108 | Enregistrer un mouvement de caisse | `cash` | V1 | `cash.movement.create` | Utilisateur avec permission dédiée |

| UC-109 | Fermer une session de caisse (rapprochement) | `cash` | V1 | `cash.session.close` | Utilisateur avec permission dédiée |

| UC-110 | Approuver un écart de rapprochement | `cash` | V1 | `cash.reconciliation.approve` | Utilisateur avec permission dédiée (niveau supérieur) |

| UC-111 | Consulter l'historique des sessions de caisse | `cash` | V1 | `cash.session.read` | Utilisateur avec permission dédiée |

| UC-112 | Créer une catégorie de dépense | `expenses` | V1 | `expenses.category.create` | Utilisateur avec permission dédiée |

| UC-113 | Créer une dépense | `expenses` | V1 | `expenses.create` | Utilisateur avec permission dédiée |

| UC-114 | Modifier une dépense (avant approbation) | `expenses` | V1 | `expenses.update` | Créateur de la dépense |

| UC-115 | Approuver ou rejeter une dépense | `expenses` | V1 | `expenses.approve` | Utilisateur avec permission dédiée |

| UC-116 | Rechercher / lister les dépenses | `expenses` | V1 | `expenses.read` | Utilisateur avec permission dédiée |

| UC-117 | Envoyer une notification (système) | `notifications` | V1 | `notifications.send` | Système ou module métier |

| UC-118 | Marquer une notification comme lue | `notifications` | V1 | `notifications.read.mark_read` | Utilisateur connecté |

| UC-119 | Configurer ses préférences de notification | `notifications` | V1 | `notifications.preferences.update` | Utilisateur authentifié |

| UC-120 | Lister ses notifications | `notifications` | V1 | `notifications.read.list` | Utilisateur connecté |

| UC-121 | Générer un rapport de ventes | `reporting` | V1 | `reports.sales.read` | Utilisateur avec permission dédiée |

| UC-122 | Générer un rapport de stock | `reporting` | V1 | `reports.inventory.read` | Utilisateur avec permission dédiée |

| UC-123 | Générer un rapport financier | `reporting` | V1 | `reports.finance.read` | Utilisateur avec permission dédiée |

| UC-124 | Générer un rapport de dépenses | `reporting` | V1 | `reports.expenses.read` | Utilisateur avec permission dédiée |

| UC-125 | Exporter un rapport | `reporting` | V1 | `reports.export` | Utilisateur avec permission dédiée |

| UC-126 | Synchroniser un lot d'opérations offline | `sync` | V1 | `sync.operations.submit` | Appareil mobile authentifié |

| UC-127 | Résoudre un conflit de synchronisation | `sync` | V1 | `sync.conflict.resolve` | Système, avec escalade utilisateur si nécessaire |

| UC-128 | Enregistrer un appareil mobile pour la synchronisation | `sync` | V1 | `sync.device.register` | Utilisateur authentifié (mobile) |

| UC-129 | Créer un fournisseur | `procurement` | V1+ | `procurement.supplier.create` | Utilisateur avec permission dédiée |

| UC-130 | Modifier un fournisseur | `procurement` | V1+ | `procurement.supplier.update` | Utilisateur avec permission dédiée |

| UC-131 | Créer une commande d'achat | `procurement` | V1+ | `procurement.po.create` | Utilisateur avec permission dédiée |

| UC-132 | Soumettre une commande d'achat pour approbation | `procurement` | V1+ | `procurement.po.submit` | Créateur de la commande |

| UC-133 | Approuver une commande d'achat | `procurement` | V1+ | `procurement.po.approve` | Utilisateur avec permission dédiée (séparation créateur/approbateur) |

| UC-134 | Réceptionner une commande (totale ou partielle) | `procurement` | V1+ | `procurement.receipt.create` | Utilisateur avec permission dédiée |

| UC-135 | Enregistrer une facture fournisseur | `procurement` | V1+ | `procurement.supplier_invoice.create` | Utilisateur avec permission dédiée |

| UC-136 | Clôturer une commande d'achat | `procurement` | V1+ | `procurement.po.close` | Utilisateur avec permission dédiée |

| UC-137 | Configurer le plan comptable | `accounting` | V1+ | `accounting.chart.configure` | Utilisateur avec permission dédiée |

| UC-138 | Créer un compte comptable | `accounting` | V1+ | `accounting.account.create` | Utilisateur avec permission dédiée |

| UC-139 | Créer un journal comptable | `accounting` | V1+ | `accounting.journal.create` | Utilisateur avec permission dédiée |

| UC-140 | Poster une écriture comptable manuelle | `accounting` | V1+ | `accounting.entry.post` | Utilisateur avec permission dédiée |

| UC-141 | Générer une écriture automatique depuis une transaction métier | `accounting` | V1+ | `accounting.entry.auto_generate` | Système (déclenché par UC-105, UC-112, UC-113, etc.) |

| UC-142 | Clôturer un exercice comptable | `accounting` | V1+ | `accounting.fiscal_year.close` | Utilisateur avec permission dédiée (niveau élevé) |

| UC-143 | Générer un rapport comptable (bilan / résultat) | `accounting` | V1+ | `accounting.report.generate` | Utilisateur avec permission dédiée |

| UC-144 | Activer une intégration pour l'organisation | `integrations` | V1+ | `integrations.enable` | Utilisateur avec permission dédiée |

| UC-145 | Configurer les identifiants d'un prestataire | `integrations` | V1+ | `integrations.credential.configure` | Utilisateur avec permission dédiée |

| UC-146 | Créer un point de terminaison webhook | `integrations` | V1+ | `integrations.webhook.create` | Utilisateur avec permission dédiée |

| UC-147 | Recevoir et traiter un webhook entrant | `integrations` | V1+ | `integrations.webhook.receive` | Système (prestataire externe) |

| UC-148 | Consulter l'historique de livraison des webhooks | `integrations` | V1+ | `integrations.webhook.read` | Utilisateur avec permission dédiée |

| UC-149 | Relancer une livraison de webhook échouée | `integrations` | V1+ | `integrations.webhook.retry` | Utilisateur avec permission dédiée |

| UC-150 | Créer une conversation | `messaging` | V2+ | `messaging.conversation.create` | Utilisateur authentifié |

| UC-151 | Ajouter un membre à une conversation | `messaging` | V2+ | `messaging.member.add` | Membre de la conversation avec droits |

| UC-152 | Envoyer un message | `messaging` | V2+ | `messaging.message.create` | Membre actif de la conversation |

| UC-153 | Joindre un fichier à un message | `messaging` | V2+ | `messaging.attachment.create` | Membre actif de la conversation |

| UC-154 | Mentionner un utilisateur dans un message | `messaging` | V2+ | `messaging.mention.create` | Membre actif de la conversation |

| UC-155 | Réagir à un message | `messaging` | V2+ | `messaging.reaction.create` | Membre actif de la conversation |

| UC-156 | Marquer une conversation comme lue | `messaging` | V2+ | `messaging.read_state.update` | Membre actif de la conversation |

| UC-157 | Retirer un membre d'une conversation | `messaging` | V2+ | `messaging.member.remove` | Membre de la conversation avec droits |

| UC-158 | Modifier un message (avec historique) | `messaging` | V2+ | `messaging.message.update` | Auteur du message |

| UC-159 | Archiver une conversation | `messaging` | V2+ | `messaging.conversation.archive` | Membre avec droits |


## 19. Interdépendances et règles d'implémentation

### 19.1 Propriété des modèles

Chaque modèle a une seule app propriétaire. Les autres apps utilisent des services, selectors, contrats ou références explicites.

```text
core
  File / FileAttachment / AuditLog / SecurityEvent /
  OutboxMessage / ProcessedMessage

iam
  User / Organization / Membership / Role / Permission /
  RolePermission / RoleAssignment / Session / Device /
  MFADevice / PasswordResetToken

catalog
  Category / Product / ProductVariant / UnitOfMeasure /
  ProductUnit / Tax

inventory
  Warehouse / Stock / StockMovement / StockReservation /
  StockTransfer / InventoryCount / InventoryCountItem

sales
  Sale / SaleLine / SaleDiscount / SaleReturn / SaleReturnLine

finance
  PaymentProvider / InvoiceSequence / Invoice / InvoiceLine /
  Payment / PaymentTransaction / PaymentWebhook / Refund

...
```

### 19.2 `core` n'est pas un domaine métier

`core` est la première app et ne dépend d'aucune autre app métier.

Elle fournit :

- fichiers et stockage abstrait ;
- audit ;
- événements de sécurité ;
- Outbox transactionnelle ;
- `ProcessedMessage` ;
- primitives techniques communes ;
- intégration Huey.

Elle ne possède ni `Organization`, ni `Role`, ni `Permission`, ni `Sale`, ni `Stock`, ni `Payment`.

### 19.3 IAM est la fondation de sécurité

Une opération organisationnelle est toujours évaluée dans le contexte :

```text
User
→ Membership
→ RoleAssignment
→ Organization
→ Permission
```

puis au niveau de l'objet demandé.

La simple connaissance d'un UUID n'accorde aucun droit.

### 19.4 Propagation

```text
RoleAssignment.organization_id
+
RoleAssignment.propagate
```

détermine le périmètre.

La hiérarchie :

```text
Organization.parent_id
Organization.root_id
```

est interprétée par Django.

Elle n'est pas calculée par une fonction SQL, trigger ou policy.

### 19.5 Délégation

Django doit contrôler au minimum :

```text
same tenant
+
iam.roles.assign
+
iam.roles.delegate
+
scope covered
+
target_role.rank < actor_max_rank
+
no self escalation
```

Un rôle système ne peut pas être modifié librement par un tenant.

### 19.6 Transactions inter-app

Lorsqu'une opération touche plusieurs agrégats :

```text
transaction.atomic()
```

est utilisée côté Django.

Exemple :

```text
SalesService.confirm()
   ↓
InventoryService.reserve_stock()
   ↓
AuditService.record()
   ↓
OutboxService.enqueue()
   ↓
COMMIT
```

Les tâches Huey et les appels externes s'exécutent après le commit.

### 19.7 Événements

Le domaine propriétaire produit l'événement :

```text
sales     → SaleConfirmed
inventory → StockMoved
finance   → PaymentSucceeded
iam       → MembershipActivated
```

`core.outbox_messages` transporte et persiste le message. `core` ne définit pas le sens métier de ces événements.

### 19.8 Idempotence

Les cas marqués `Idempotence=Requise` doivent définir une clé ou identité stable avant tout effet de bord.

`ProcessedMessage` protège les consommateurs contre les doublons.

### 19.9 Services, selectors et repositories

Structure indicative :

```text
apps/
├── core/
├── iam/
├── catalog/
├── crm/
├── inventory/
├── sales/
├── finance/
└── ...
```

Exemple :

```text
sales/
├── models.py
├── services/
│   ├── sales.py
│   ├── returns.py
│   └── payments.py
├── selectors/
├── repositories/
├── schemas.py
├── api.py
├── events.py
└── tests/
```

Les handlers Django Ninja authentifient, valident et autorisent puis délèguent au service. Ils ne portent pas la logique métier principale.

### 19.10 SQL et Django

Le schéma SQL associé à cette architecture reste strictement déclaratif.

SQL peut fournir :

- PK ;
- FK ;
- types ;
- index ;
- unicités structurelles ;
- valeurs par défaut non métier.

Django porte :

- les règles d'autorisation ;
- les transitions ;
- `propagate` ;
- les validations complexes ;
- les calculs ;
- les invariants métier ;
- les décisions de suppression ;
- l'orchestration Outbox ;
- les traitements Huey ;
- les règles fiscales et financières.

## 20. Matrice des dépendances par app

| App | Dépendances directes |
|---|---|
| `core` | aucune app métier |
| `iam` | `core` |
| `subscriptions` | `core`, `iam`, contrat Finance si nécessaire |
| `catalog` | `core`, `iam` |
| `crm` | `core`, `iam` |
| `inventory` | `core`, `iam`, `catalog` |
| `sales` | `core`, `iam`, `catalog`, `crm`, `inventory` |
| `finance` | `core`, `iam`, `sales` |
| `cash` | `core`, `iam`, `sales`, `finance` |
| `expenses` | `core`, `iam`, `finance` |
| `notifications` | `core`, `iam` |
| `sync` | `core`, `iam`, domaines concernés |
| `reporting` | `core`, `iam`, domaines sources |
| `procurement` | `core`, `iam`, `catalog`, `inventory`, `finance` |
| `accounting` | `core`, `iam`, `sales`, `finance`, `expenses`, `procurement` |
| `integrations` | `core`, `iam`, domaines intégrés |
| `messaging` | `core`, `iam`, `notifications` |

Aucune dépendance circulaire ne doit être introduite.

## 21. Contrat de génération

Ce catalogue sert de base à la génération :

```text
models.py
services/
selectors/
repositories/
schemas.py
api.py
events.py
tasks.py
tests/
```

Pour chaque cas d'utilisation d'écriture, prévoir au minimum :

- test nominal ;
- test d'autorisation ;
- test cross-tenant si ressource organisationnelle ;
- test d'idempotence lorsqu'exigé ;
- test de concurrence pour les ressources sensibles ;
- test d'audit si l'action est auditable.

## 22. Décision finale

Le catalogue est maintenant aligné sur le découpage Django :

```text
core
 ├── files
 ├── audit
 ├── security_events
 ├── outbox
 └── processed_messages

iam
 ├── identity
 ├── organization
 ├── membership
 ├── roles
 ├── permissions
 ├── role_assignments
 └── authorization

domaines métier
 ├── subscriptions
 ├── catalog
 ├── crm
 ├── inventory
 ├── sales
 ├── finance
 ├── cash
 ├── expenses
 ├── notifications
 ├── sync
 └── reporting

extensions
 ├── procurement
 ├── accounting
 ├── integrations
 └── messaging
```

Il constitue désormais le contrat fonctionnel entre l'architecture, les apps Django, les services, les APIs et les tests.

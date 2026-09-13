# BizCam — Document complet de conception conceptuelle

**Version : 3.0 — architecture par apps Django, Core foundation et domaines modulaires**
**Statut : Document de référence — architecture cible et feuille de route d'implémentation**  
**Technologies cibles : Django / Django Ninja / Huey / PostgreSQL**  
**Périmètre : plateforme SaaS modulaire de gestion des petites entreprises et opérateurs économiques**  
**Contexte initial : Cameroun, avec possibilité d'extension internationale**

---

## 0. Statut et intention du document

Ce document constitue la spécification conceptuelle de référence de BizCam. Il se situe volontairement **avant** la modélisation physique PostgreSQL et avant l'implémentation détaillée des modèles Django.

### Note de fusion (V1.1)

Cette version intègre le corps conceptuel original (V1.0, inchangé sur le fond) et deux ajouts issus d'une session de travail technique séparée :

- **ANNEXE G** — règles d'implémentation technique retenues (Django, PostgreSQL, Huey et infrastructure de déploiement) ;
- **ANNEXE H** — état d'avancement du modèle physique et écarts à combler avant la génération définitive des modèles Django.

Un premier brouillon de schéma SQL avait été produit avant la rédaction de ce document conceptuel. Il reposait sur un modèle **Tenant** simplifié et **ne reflète pas** l'architecture IAM & Organization/IAM/Outbox/Subscription décrite ici. L'ANNEXE H détaille précisément les écarts. Ce brouillon ne doit pas être utilisé tel quel comme base de migration.

L'objectif n'est pas de produire une simple liste de tables. Le document décrit :

- les responsabilités de chaque domaine ;
- les responsabilités de chaque entité ;
- les frontières entre domaines ;
- les agrégats et invariants métier ;
- les relations conceptuelles ;
- les cycles de vie ;
- les règles d'autorisation ;
- les données sensibles ;
- les événements ;
- les traitements synchrones et asynchrones ;
- les règles de concurrence et d'idempotence ;
- les principes de conservation et d'audit ;
- les interactions entre modules ;
- les exigences de sécurité ;
- la trajectoire vers Django, Django Ninja, Huey et PostgreSQL.

La **Messagerie** fait partie de l'architecture cible dès maintenant, même si elle est explicitement hors périmètre de développement de V1.

---

# 1. Vision de BizCam

## 1.1 Définition

BizCam est une plateforme SaaS modulaire permettant à une petite ou moyenne entreprise de centraliser ses opérations commerciales, administratives, financières et opérationnelles.

L'idée n'est pas de reproduire immédiatement un ERP lourd. BizCam doit proposer une expérience adaptée aux réalités des petites entreprises :

- simplicité ;
- fonctionnement mobile ;
- faible dépendance à une connexion permanente ;
- gestion multi-boutiques ;
- paiements locaux et internationaux ;
- stock ;
- ventes ;
- achats ;
- dépenses ;
- facturation ;
- reporting ;
- collaboration ;
- automatisation progressive.

## 1.2 Vision long terme

BizCam doit évoluer vers une plateforme dans laquelle les modules partagent un même socle :

```text
                         ┌─────────────────────┐
                         │       BizCam        │
                         └──────────┬──────────┘
                                    │
          ┌─────────────────────────┼─────────────────────────┐
          │                         │                         │
       Business                  Platform                 Security
          │                         │                         │
  ┌───────┼────────┐       ┌────────┼────────┐       ┌───────┼────────┐
  │       │        │       │        │        │       │       │        │
Core   IAM   Sales   Stock   Finance   Messaging   Sync   Reporting
```

## 1.3 Principes produit

1. Un utilisateur ne doit pas avoir besoin de comprendre la complexité interne du système.
2. Les modules doivent fonctionner ensemble sans devenir fortement couplés.
3. Les opérations critiques doivent rester fiables même en cas d'erreur réseau.
4. La sécurité doit être intégrée dès le modèle conceptuel.
5. Les données historiques importantes doivent être explicables.
6. Les opérations externes doivent être idempotentes.
7. Les fonctionnalités premium peuvent être ajoutées sans casser le noyau métier.

---

# 2. Périmètre fonctionnel

## 2.1 Domaine fonctionnel et apps Django

| App Django | Responsabilité | Statut |
|---|---|---|
| `core` | Fondation transverse : fichiers, audit, sécurité technique, Outbox, déduplication des messages | Fondation V1 |
| `iam` | Identités, Organization, Membership, rôles, permissions, sessions, MFA | V1 |
| `catalog` | Produits, variantes, prix, unités, taxes | V1 |
| `inventory` | Entrepôts, stock, mouvements, transferts, inventaires | V1 |
| `crm` | Clients, contacts, adresses, activités | V1 |
| `sales` | Ventes, lignes, remises, retours | V1 |
| `finance` | Paiements, factures, remboursements | V1 |
| `cash` | Caisses et rapprochements | V1 |
| `expenses` | Dépenses et approbations | V1 |
| `subscriptions` | Plans, abonnements, quotas | V1 |
| `notifications` | Notifications et livraisons | V1 |
| `sync` | Offline-first et synchronisation | Fondation V1 |
| `procurement` | Fournisseurs, achats, réceptions, factures fournisseurs | V1+ |
| `accounting` | Comptabilité | V1+ |
| `reporting` | Exports et indicateurs | V1+ |
| `integrations` | Intégrations externes, credentials, webhooks | V1+ |
| `messaging` | Conversations et collaboration | V2+ |

## 2.2 Principe de packaging

Le modèle conceptuel et le modèle Django doivent être alignés sur la même propriété de modules : **chaque entité persistante possède une app Django propriétaire unique**.

`core` est la première app et constitue la fondation technique de toutes les autres. `core` ne porte aucune règle métier commerciale.

Les domaines `IAM & Organization` sont fusionnés et appartiennent à `iam`. `Branch` n'existe plus comme entité.

Les éléments techniques transverses suivants ne constituent plus des apps autonomes :

```text
Files
Audit / Security
Event / Outbox
Processed Messages
```

Ils sont regroupés dans :

```text
apps.core
```

`report_exports` reste dans `reporting`, `mobile_operations` et `sync_conflicts` restent dans `sync`, et la collaboration reste dans `messaging`.

# 3. Principes d'architecture

## 3.1 Modular monolith en première phase

BizCam est conçu comme un **modular monolith**.

Il ne faut pas commencer par des microservices.

Les frontières sont néanmoins strictes :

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

Cette approche permet :

- transactions PostgreSQL ;
- déploiement simple ;
- cohérence forte ;
- coûts réduits ;
- extraction ultérieure de services si nécessaire.

## 3.2 Domaines et dépendances

Une dépendance doit traverser une **interface conceptuelle**, un service métier, un événement ou un identifiant de référence, et non une manipulation arbitraire des tables d'un autre domaine.

## 3.3 Source of truth

Chaque information possède un propriétaire conceptuel.

Exemples :

- identité → IAM ;
- appartenance → Membership ;
- quantité historique → StockMovement ;
- quantité courante → Stock projection ;
- paiement externe → PaymentTransaction ;
- document technique → Core / Files ;
- autorisation → IAM ;
- événement métier → domaine propriétaire + Core / Outbox ;
- événement technique de sécurité → Core / SecurityEvent ;
- audit → Core / AuditLog ;
- message conversationnel → Messaging ;
- opération offline → Sync.

---

# 4. Référentiels et normes

La conception s'appuie principalement sur les familles de références suivantes :

- OWASP Application Security Verification Standard (ASVS) ;
- OWASP API Security Top 10 ;
- NIST Cybersecurity Framework ;
- NIST Digital Identity Guidelines ;
- ISO/IEC 27001 ;
- ISO/IEC 27002 ;
- principes de Privacy by Design ;
- bonnes pratiques de conception transactionnelle et distribuée.

Ces référentiels ne signifient pas que BizCam est certifié conforme. Ils servent de **cadre de conception et de contrôle**.

## 4.1 Principes de sécurité

### Least privilege

Chaque utilisateur reçoit uniquement les privilèges nécessaires.

### Deny by default

L'absence de permission explicite doit conduire au refus.

### Object-level authorization

La permission `sales.read` ne suffit pas. Il faut encore vérifier que la vente demandée appartient au périmètre autorisé.

### Defense in depth

La sécurité est distribuée entre :

- authentification ;
- autorisation ;
- validation ;
- règles métier ;
- contraintes PostgreSQL ;
- audit ;
- monitoring ;
- protection infrastructure.

### Secure by default

Les configurations initiales doivent être sûres.

---

# 5. Domaine IAM & Organization

Le domaine **IAM & Organization** regroupe désormais l'identité, l'appartenance, la structure organisationnelle et l'autorisation.

Cette fusion est volontaire : la hiérarchie d'organisation constitue une partie directe du modèle d'autorisation et ne doit plus être conçue comme un module indépendant de l'IAM.

## 5.1 Vision d'ensemble

```text
User
  │
  └── Membership
        │
        └── Root Organization
              │
              ├── Organization
              │    ├── Organization
              │    └── Organization
              │
              └── Organization
```

`Tenant` reste un terme d'architecture. Une **Organization racine** représente la frontière d'isolation d'un tenant.

Une même personne peut posséder plusieurs Memberships et donc travailler dans plusieurs tenants.

---

## 5.2 Organization

`Organization` est l'entité hiérarchique unique qui représente aussi bien l'organisation racine que ses sous-organisations.

Une Organization peut représenter :

- une entreprise racine ;
- une filiale ;
- une agence ;
- une boutique ;
- un département ;
- un service ;
- un bureau ;
- un site ;
- un entrepôt ;
- une autre unité opérationnelle.

Le concept `Branch` n'existe plus comme entité structurelle.

### Hiérarchie

```text
ACME SARL
│
├── Direction
├── Agence Yaoundé
│   ├── Boutique Centre
│   └── Boutique Bastos
└── Agence Douala
    └── Boutique Akwa
```

Chaque Organization possède conceptuellement :

```text
id
parent_id
root_id
kind
name
code
status
```

### `parent_id`

`parent_id` identifie l'organisation immédiatement parente.

Une organisation racine possède :

```text
parent_id = NULL
```

### `root_id`

`root_id` identifie l'organisation racine du tenant.

Pour :

```text
ACME
└── Yaoundé
    └── Boutique Centre
```

on a :

```text
ACME.root_id = ACME
Yaoundé.root_id = ACME
Boutique Centre.root_id = ACME
```

### Invariants

- une organisation racine a `parent_id = NULL` ;
- une organisation racine a `root_id = id` ;
- toute sous-organisation possède le même `root_id` que son ancêtre racine ;
- aucun cycle hiérarchique n'est autorisé ;
- une organisation ne peut appartenir simultanément à deux tenants ;
- une création ou un déplacement d'organisation est une opération métier contrôlée.

Le champ `kind` décrit la nature fonctionnelle de l'organisation, mais ne détermine jamais ses permissions.

---

## 5.3 Règle de Tenant

Le tenant est obtenu conceptuellement par :

```text
Organization.root_id
```

Une ressource organisationnelle doit pouvoir être reliée à ce root directement ou indirectement.

La frontière absolue de sécurité est donc :

```text
tenant A
    ≠
tenant B
```

Un utilisateur membre de `tenant A` ne doit jamais pouvoir accéder à une ressource de `tenant B`, même lorsqu'il connaît son identifiant.

---

## 5.4 User

`User` représente l'identité globale.

Il ne contient pas :

- les permissions métier ;
- les rôles d'une organisation ;
- les données spécifiques à une organisation.

Un User peut posséder plusieurs Memberships :

```text
User
 ├── Membership → Tenant A
 ├── Membership → Tenant B
 └── Membership → Tenant C
```

---

## 5.5 Membership

`Membership` représente l'appartenance d'un User à une organisation racine.

Elle constitue le contexte d'autorisation principal.

Attributs conceptuels :

```text
user
organization
status
joined_at
revoked_at
```

`organization` désigne la racine du tenant.

États :

```text
INVITED
ACTIVE
SUSPENDED
REVOKED
```

Une Membership active est nécessaire pour obtenir une autorisation organisationnelle.

Une Membership ne possède plus directement de rôle.

---

## 5.6 Role

Un Role regroupe un ensemble explicite de permissions.

Deux catégories :

```text
SYSTEM
ORGANIZATION
```

Exemples :

```text
OWNER
ADMIN
MANAGER
ACCOUNTANT
CASHIER
SALES_MANAGER
STOCK_MANAGER
```

Un rôle organisationnel appartient à un tenant précis.

Un rôle système est défini par BizCam et ne peut pas être librement modifié par les utilisateurs d'un tenant.

---

## 5.7 Permission

Une Permission représente une capacité atomique explicite.

Exemples :

```text
sales.orders.read
sales.orders.create
sales.orders.update
sales.orders.cancel

catalog.products.read
catalog.products.create
catalog.products.update

inventory.stock.read
inventory.stock.adjust

iam.members.read
iam.members.create
iam.members.update
iam.members.revoke

iam.roles.read
iam.roles.create
iam.roles.update
iam.roles.assign
iam.roles.delegate
```

### Aucun wildcard

Le moteur ne supporte jamais :

```text
*
sales.*
sales.orders.*
```

Il ne supporte pas non plus :

- regex ;
- wildcard intermédiaire ;
- expansion automatique ;
- héritage implicite des permissions.

Chaque permission accordée à un rôle est explicite.

### Deny by default

Une permission non explicitement attribuée produit un refus.

L'ajout ultérieur d'une nouvelle permission ne donne donc aucun privilège supplémentaire aux rôles existants tant qu'elle n'a pas été explicitement attribuée.

### Platform only

Certaines permissions peuvent être marquées `platform_only`.

Exemples :

```text
platform.organizations.create
platform.organizations.delete
platform.billing.manage
platform.users.impersonate
```

Elles ne peuvent pas être obtenues via le RBAC d'un tenant.

---

## 5.8 RolePermission

La relation entre Role et Permission est explicite :

```text
Role
  │
  └── RolePermission
        │
        └── Permission
```

Il n'existe aucune notion de pattern ou de wildcard.

---

## 5.9 RoleAssignment

`RoleAssignment` représente l'attribution concrète d'un rôle à une Membership sur une Organization.

```text
membership
role
organization
propagate
created_by
created_at
expires_at
revoked_at
```

Exemple :

```text
Alice
 └── Membership → ACME
       └── RoleAssignment
             role = MANAGER
             organization = Yaoundé
             propagate = true
```

---

## 5.10 Propagation

`propagate` est le seul mécanisme de propagation organisationnelle des rôles.

### `propagate = false`

Le rôle s'applique uniquement à l'organisation cible.

```text
MANAGER
organization = Yaoundé
propagate = false
```

Couvre :

```text
Yaoundé
```

mais pas :

```text
Boutique Centre
Boutique Bastos
```

### `propagate = true`

Le rôle s'applique à l'organisation cible et à ses descendants.

```text
MANAGER
organization = Yaoundé
propagate = true
```

Couvre :

```text
Yaoundé
├── Boutique Centre
└── Boutique Bastos
```

mais pas :

```text
Douala
```

La propagation appartient à l'affectation, et non au rôle lui-même.

Le même rôle peut donc être attribué avec des périmètres différents à plusieurs utilisateurs.

---

## 5.11 Rank

Chaque rôle possède un niveau d'autorité `rank`.

Exemple :

```text
OWNER        1000
ADMIN         800
MANAGER       600
ACCOUNTANT    400
CASHIER       200
```

Le rank sert principalement à protéger la délégation et la modification des rôles.

Il ne remplace jamais les permissions.

La règle V1 est :

```text
target_role.rank < actor_max_rank
```

L'objectif est d'empêcher un acteur de déléguer un rôle de niveau égal ou supérieur au sien.

---

## 5.12 Délégation

Une attribution de rôle doit être vérifiée par Django.

Conditions minimales :

1. l'acteur possède une Membership active dans le même tenant ;
2. le rôle cible est global ou appartient au même tenant ;
3. l'acteur possède `iam.roles.assign` ;
4. l'acteur possède `iam.roles.delegate` ;
5. l'organisation cible est couverte par le périmètre de l'acteur ;
6. le rank du rôle cible est strictement inférieur au niveau maximal de l'acteur pour ce périmètre.

Les opérations suivantes doivent être refusées lorsqu'elles dépassent le pouvoir de délégation :

```text
Employee → OWNER
Employee → ADMIN
Employee → rôle de même rank
Employee → création d'un rôle capable de s'auto-élever
Employee → modification de son propre RoleAssignment
Employee → élargissement non autorisé de propagate
```

---

## 5.13 Autorisation complète

Le chemin d'autorisation est :

```text
User
  ↓
Membership
  ↓
Tenant root
  ↓
RoleAssignment
  ↓
Organization scope
  ↓
Role
  ↓
RolePermission
  ↓
Permission
  ↓
Object-level authorization
  ↓
Business rules
  ↓
ALLOW / DENY
```

Pour une demande ciblant une Organization donnée :

1. résoudre la permission ;
2. refuser si la permission est inconnue ou inactive ;
3. refuser les permissions `platform_only` dans le contexte RBAC tenant ;
4. déterminer le `root_id` de l'organisation cible ;
5. retrouver la Membership active de l'utilisateur dans ce tenant ;
6. examiner les RoleAssignments actives et non expirées ;
7. déterminer si leur Organization couvre l'organisation cible ;
8. tenir compte de `propagate` ;
9. vérifier la présence explicite de la permission dans `RolePermission` ;
10. appliquer ensuite l'autorisation au niveau objet ;
11. appliquer enfin les règles métier.

---

## 5.14 Object-level authorization

Une permission comme :

```text
sales.orders.read
```

n'autorise pas automatiquement l'accès à toutes les ventes.

Le système doit encore déterminer l'Organization de la vente et vérifier que celle-ci appartient au périmètre couvert par la RoleAssignment.

Connaître un identifiant d'objet n'est jamais une preuve d'autorisation.

---

## 5.15 Session

`Session` représente une authentification active.

Elle permet notamment :

- l'expiration ;
- la révocation ;
- la traçabilité ;
- le rattachement à un appareil.

Une session ne doit pas devenir une copie permanente des permissions.

---

## 5.16 Device

`Device` représente un appareil logique.

Responsabilités :

- suivi des appareils mobiles ;
- révocation ciblée ;
- association éventuelle aux opérations offline ;
- traçabilité.

---

## 5.17 MFADevice

`MFADevice` représente un authentificateur MFA.

Les secrets MFA sont des données hautement sensibles.

Ils ne doivent jamais être :

- retournés par les API ;
- enregistrés dans les logs ;
- exposés inutilement aux autres composants.

---

# 6. Domaine Catalog

## 7.1 Category

Responsabilité : classification des produits.

Relations :

```text
Category 1 ─── N Product
Category 1 ─── N Category
```

Une catégorie peut être hiérarchique.

---

## 7.2 Product

### Responsabilité

Définir un produit commercialisable, achetable ou stockable.

### Ne doit pas

- stocker directement la quantité disponible ;
- gérer les paiements ;
- gérer les ventes ;
- gérer les fichiers binaires.

### Relations

```text
Product
 ├── Category
 ├── ProductVariant
 ├── ProductPrice
 ├── Stock
 ├── SaleLine
 └── PurchaseOrderLine
```

### Invariants

- référence unique dans le contexte organisationnel ;
- produit actif avant utilisation commerciale ;
- unité de mesure cohérente ;
- prix non négatif selon la règle métier.

---

## 7.3 ProductVariant

Permet de représenter :

```text
T-shirt
 ├── Rouge / M
 ├── Rouge / L
 ├── Bleu / M
 └── Bleu / L
```

Une variante peut posséder :

- SKU ;
- code-barres ;
- attributs ;
- prix ;
- stock distinct.

---

## 7.4 UnitOfMeasure

Responsabilité : définir les unités.

Exemples :

- pièce ;
- carton ;
- kg ;
- litre ;
- mètre ;
- sac.

---

## 7.5 ProductUnit

Permet les conversions :

```text
1 carton = 24 pièces
1 sac = 50 kg
```

Les conversions doivent être explicites et déterministes.

---

## 7.6 Tax

Responsabilité : définir une règle fiscale applicable à une opération.

Les taux et règles doivent être historisables lorsque nécessaire afin qu'un document ancien reste interprétable selon la règle applicable au moment de la transaction.

---

# 8. Domaine CRM

## 8.1 Customer

Responsabilité : représenter le client.

Peut être :

- personne physique ;
- organisation ;
- client occasionnel.

### Relations

```text
Customer
 ├── CustomerContact
 ├── CustomerAddress
 ├── Sale
 ├── Invoice
 └── Payment
```

---

## 8.2 CustomerContact

Permet plusieurs contacts pour un client organisationnel.

---

## 8.3 CustomerAddress

Responsabilité :

- facturation ;
- livraison ;
- adresse principale.

Une adresse historique liée à une facture ne doit pas changer rétroactivement le document historique.

---

## 8.4 CustomerActivity

Événements CRM :

- création ;
- contact ;
- achat ;
- note ;
- interaction.

Ne doit pas devenir une copie de l'AuditLog.

---

# 9. Domaine Commerce

## 9.1 Sale

`Sale` est un **Aggregate Root**.

Responsabilité :

- représenter la transaction commerciale ;
- coordonner ses lignes ;
- gérer son statut ;
- calculer les montants ;
- produire les événements métier.

Ne doit pas :

- manipuler directement les APIs de paiement ;
- envoyer directement un SMS ;
- gérer les fichiers ;
- implémenter la comptabilité générale.

### Cycle de vie

```text
DRAFT
  ↓
CONFIRMED
  ↓
PARTIALLY_PAID
  ↓
PAID
  ↓
COMPLETED
```

Transitions possibles :

```text
DRAFT → CANCELLED
CONFIRMED → CANCELLED
PAID → REFUNDED / PARTIALLY_REFUNDED
```

### Invariants

1. Une vente appartient à une organisation.
2. Une vente confirmée possède au moins une ligne.
3. Une ligne possède une quantité positive.
4. Une vente confirmée n'est plus modifiable librement.
5. Une annulation est auditée.
6. Un remboursement ne dépasse pas le montant remboursable.

### Événements

- SaleCreated ;
- SaleConfirmed ;
- SaleCancelled ;
- SalePaid ;
- SaleRefunded.

---

## 9.2 SaleLine

Responsabilité :

- produit ;
- quantité ;
- prix unitaire ;
- remise ;
- taxe ;
- sous-total.

Une ligne doit conserver les valeurs transactionnelles nécessaires pour préserver l'historique, même si le produit change ensuite.

---

## 9.3 Discount

Une remise peut être :

- fixe ;
- proportionnelle ;
- promotionnelle ;
- manuelle ;
- soumise à permission.

Une remise importante peut nécessiter une permission spéciale.

---

## 9.4 Return

Responsabilité : représenter le retour d'une marchandise vendue.

Le retour ne doit pas simplement supprimer la vente.

Il produit un fait métier distinct.

---

# 10. Domaine Procurement

## 10.1 Supplier

Représente un fournisseur.

Relations :

```text
Supplier
 ├── PurchaseOrder
 ├── SupplierInvoice
 └── Payment
```

---

## 10.2 PurchaseOrder

Cycle :

```text
DRAFT
→ SUBMITTED
→ APPROVED
→ PARTIALLY_RECEIVED
→ RECEIVED
→ CLOSED
```

Une commande peut être reçue partiellement.

---

## 10.3 PurchaseOrderLine

Responsabilité :

- produit ;
- quantité commandée ;
- prix attendu ;
- taxes ;
- quantité reçue.

---

## 10.4 GoodsReceipt

Représente la réception physique.

La réception est l'événement qui doit déclencher les mouvements de stock correspondants.

---

## 10.5 SupplierInvoice

Représente la facture du fournisseur.

Elle est distincte de PurchaseOrder :

```text
PurchaseOrder ≠ SupplierInvoice
```

Une commande peut être :

- partiellement reçue ;
- facturée différemment ;
- reçue sans facture immédiate.

---

# 11. Domaine Inventory

## 11.1 Warehouse

Responsabilité : représenter un emplacement logistique.

---

## 11.2 Stock

`Stock` est une **projection**.

Il représente la quantité actuelle connue pour :

```text
Organization
+
Warehouse
+
Product/Variant
```

Il ne constitue pas l'historique.

---

## 11.3 StockMovement

`StockMovement` est le journal des mouvements.

Types :

- SALE ;
- PURCHASE ;
- TRANSFER_IN ;
- TRANSFER_OUT ;
- RETURN ;
- ADJUSTMENT ;
- INVENTORY_COUNT ;
- INITIAL_BALANCE.

### Invariant

Toute variation significative doit avoir une cause explicable.

---

## 11.4 StockTransfer

Représente un transfert :

```text
Warehouse A
    ↓
Transfer
    ↓
Warehouse B
```

Un transfert doit produire au minimum :

- sortie de A ;
- entrée dans B.

Les deux mouvements doivent être liés au même transfert.

---

## 11.5 InventoryCount

Représente une session d'inventaire.

Étapes :

```text
PLANNED
→ OPEN
→ COUNTING
→ REVIEW
→ POSTED
→ CLOSED
```

Les écarts produisent des ajustements explicites.

---

## 11.6 StockReservation

Permet de réserver une quantité pour une opération future.

La réservation n'est pas nécessairement une sortie physique.

---

# 12. Domaine Finance

## 12.1 Payment

`Payment` représente le fait financier métier.

Exemple :

```text
Sale = 100 000 XAF
Payment = 100 000 XAF
```

---

## 12.2 PaymentTransaction

Représente l'interaction technique avec un prestataire.

```text
Payment
   ↓
PaymentTransaction
   ↓
Provider
```

Elle peut être :

```text
INITIATED
PENDING
SUCCESS
FAILED
EXPIRED
CANCELLED
```

---

## 12.3 Idempotence des paiements

Chaque opération externe doit posséder une référence d'idempotence.

Une seconde requête avec la même clé ne doit pas créer un second paiement.

---

## 12.4 Invoice

Responsabilité :

- document de facturation ;
- lignes ;
- totaux ;
- taxes ;
- état ;
- références.

Une facture finalisée doit être traitée comme un document historique.

---

## 12.5 Refund

Responsabilité :

- montant remboursé ;
- paiement source ;
- motif ;
- état ;
- référence externe.

Un remboursement est un événement financier, pas une suppression du paiement original.

---

# 13. Domaine Accounting

## 13.1 ChartOfAccounts

Plan comptable.

Peut être :

- standard ;
- personnalisé.

---

## 13.2 Account

Représente un compte.

Catégories conceptuelles :

- asset ;
- liability ;
- equity ;
- revenue ;
- expense.

---

## 13.3 Journal

Regroupe les écritures par nature.

---

## 13.4 JournalEntry

Représente une pièce comptable.

Une pièce postée est immuable sur les éléments fondamentaux.

---

## 13.5 JournalEntryLine

Une ligne contient :

- compte ;
- débit ;
- crédit ;
- libellé ;
- référence.

### Invariant fondamental

```text
Σ Débits = Σ Crédits
```

---

# 14. Domaine Cash

## 14.1 CashRegister

Représente une caisse physique ou logique.

---

## 14.2 CashSession

Cycle :

```text
OPEN
→ ACTIVE
→ COUNTING
→ RECONCILING
→ CLOSED
```

---

## 14.3 CashMovement

Types :

- SALE ;
- DEPOSIT ;
- WITHDRAWAL ;
- EXPENSE ;
- ADJUSTMENT.

---

## 14.4 CashReconciliation

Compare :

```text
solde théorique
vs
solde compté
```

Un écart doit être explicable et éventuellement approuvé.

---

# 15. Domaine Expenses

## 15.1 Expense

Représente une dépense de l'organisation.

Attributs conceptuels :

- catégorie ;
- montant ;
- devise ;
- date ;
- bénéficiaire ;
- description ;
- organisation ;
- justificatif ;
- état d'approbation.

---

## 15.2 ExpenseApproval

Permet la séparation des responsabilités.

Exemple :

```text
Creator ≠ Approver
```

pour les dépenses dépassant un seuil.

---

# 16. Domaine Subscription

## 16.1 Plan

Définit une offre BizCam.

Exemples conceptuels :

- Free ;
- Starter ;
- Business ;
- Enterprise.

---

## 16.2 PlanFeature

Associe des fonctionnalités à un plan.

---

## 16.3 Subscription

Représente la souscription d'une organisation.

---

## 16.4 UsageMetric

Mesure :

- nombre d'utilisateurs ;
- produits ;
- transactions ;
- stockage ;
- appels API ;
- organisations descendantes.

Les quotas SaaS sont distincts des permissions.

---

# 17. Domaine Notification

## 17.1 Notification

Représente l'intention de notifier.

Canaux possibles :

- in-app ;
- email ;
- SMS ;
- push ;
- WhatsApp ou intégration future.

---

## 17.2 NotificationDelivery

Une notification peut avoir plusieurs tentatives.

```text
Notification
 ├── EmailDelivery
 ├── PushDelivery
 └── SmsDelivery
```

Conceptuellement, les implémentations peuvent être unifiées.

---

# 18. Domaine Messaging — conception complète, développement V2+

## 18.1 Objectif

La Messagerie fournit un espace conversationnel interne à BizCam.

Elle doit permettre à terme :

- conversations individuelles ;
- groupes ;
- conversations liées à une organisation ;
- conversations liées à un objet métier ;
- pièces jointes ;
- mentions ;
- réactions ;
- états de lecture ;
- notifications ;
- recherche ;
- modération ;
- archivage.

---

## 18.2 Conversation

### Responsabilité

Représenter le contexte conversationnel.

Types :

```text
DIRECT
GROUP
ORGANIZATION
ORGANIZATION
CONTEXTUAL
SYSTEM
```

Une conversation `CONTEXTUAL` peut être liée conceptuellement à :

- une vente ;
- un achat ;
- une tâche ;
- un ticket ;
- un client ;
- un projet.

Elle ne doit cependant pas créer un couplage fort avec chaque module.

---

## 18.3 ThreadMember

Responsabilité :

- participation ;
- rôle éventuel ;
- date d'entrée ;
- date de sortie ;
- statut.

États :

```text
INVITED
ACTIVE
LEFT
REMOVED
```

---

## 18.4 Message

Responsabilité :

- contenu ;
- auteur ;
- conversation ;
- timestamp ;
- type ;
- état.

Types :

```text
TEXT
SYSTEM
EVENT
FILE
```

---

## 18.5 MessageAttachment

Ne contient pas le binaire.

Il référence `core.files`.

```text
Message
  ↓
MessageAttachment
  ↓
File
```

---

## 18.6 MessageMention

Permet :

```text
@Albert
@StockManager
```

Une mention peut déclencher une notification.

---

## 18.7 MessageReaction

Permet des réactions.

La liste des réactions doit être contrôlée pour éviter les abus et les explosions de volume.

---

## 18.8 MessageReadState

Permet de représenter :

- dernier message lu ;
- timestamp de lecture ;
- éventuellement compteur non lu.

---

## 18.9 MessageEditHistory

Si l'édition est autorisée, l'historique doit être conservé selon la politique définie.

Une modification d'un message ne doit pas effacer silencieusement le fait historique.

---

## 18.10 Sécurité de la Messagerie

Une conversation est une ressource protégée.

Connaître :

```text
conversation_id
```

ne doit jamais suffire pour la lire.

Contrôle :

```text
User
 ↓
Membership
 ↓
Organization
 ↓
Conversation
 ↓
ThreadMember
```

---

## 18.11 Rétention

La conception doit prévoir :

- suppression logique ;
- archivage ;
- conservation réglementaire éventuelle ;
- suppression des pièces jointes ;
- purge des données selon politique.

---

## 18.12 Anti-abus

La V2 devra considérer :

- rate limiting ;
- taille maximale des messages ;
- nombre de pièces jointes ;
- contrôle MIME ;
- antivirus ;
- anti-spam ;
- blocage d'utilisateur ;
- signalement.

---

# 19. Domaine Core — Files

## 19.1 File

Représente les métadonnées d'un fichier.

Exemples :

- facture PDF ;
- photo produit ;
- justificatif ;
- pièce jointe de message.

---

## 19.2 StorageObject

Abstraction du stockage physique.

Le chemin de stockage ne doit pas être considéré comme une information métier.

---

## 19.3 FileVersion

Permet de conserver plusieurs versions si nécessaire.

---

## 19.4 Sécurité fichiers

Contrôles :

- taille maximale ;
- type MIME ;
- extension ;
- hash ;
- scan antivirus ;
- autorisation ;
- URL signées ;
- expiration.

---

# 20. Domaine Integrations

## 20.1 Integration

Représente une intégration activée par une organisation.

---

## 20.2 Provider

Représente un fournisseur externe.

Exemples génériques :

- paiement ;
- email ;
- SMS ;
- stockage ;
- comptabilité.

---

## 20.3 Credential

Référence un secret.

Le secret réel doit être protégé par une stratégie appropriée.

---

## 20.4 WebhookEndpoint

Responsabilité :

- recevoir ou envoyer des événements ;
- authentification ;
- statut ;
- configuration.

---

## 20.5 WebhookDelivery

Suivi :

```text
PENDING
→ SENT
→ ACKNOWLEDGED

ou

PENDING
→ FAILED
→ RETRYING
→ DEAD
```

---

# 21. Domaine Core — Events & Outbox

## 21.1 Pourquoi Outbox ?

Sans Outbox :

```text
DB transaction
     ↓
commit
     ↓
send email
     ↓
failure
```

La base est cohérente mais le système externe n'a pas été informé.

Avec Outbox :

```text
transaction
 ├── business data
 └── outbox event
        ↓
      commit
        ↓
      Huey
        ↓
   traitement externe
```

---

## 21.2 OutboxMessage

Responsabilités :

- type d'événement ;
- aggregate type ;
- aggregate id ;
- payload ;
- statut ;
- retry count ;
- next attempt ;
- timestamps.

États :

```text
PENDING
PROCESSING
PROCESSED
FAILED
DEAD
```

---

## 21.3 ProcessedMessage

`ProcessedMessage` appartient à `core`. Il sert à mémoriser les identifiants d'événements ou messages déjà traités par un consommateur idempotent.

Responsabilités :

- empêcher le double traitement ;
- conserver l'identifiant du message ;
- identifier le consommateur ;
- conserver le timestamp de traitement ;
- éventuellement conserver le résultat technique minimal nécessaire au diagnostic.

La décision de rejouer, d'ignorer ou de mettre un message en erreur reste une responsabilité de l'application Django consommatrice.

---

## 21.3 Huey

Huey exécute les tâches asynchrones.

Exemples :

- email ;
- SMS ;
- génération PDF ;
- synchronisation ;
- webhook ;
- analytics ;
- traitement de fichiers.

PostgreSQL reste la persistance principale.

**Validation technique (V1.1)** : Huey propose une classe `PostgresHuey` native (LISTEN/NOTIFY, nécessite psycopg 3.2 ou supérieur), qui permet un défilement des tâches à faible latence sans polling ni dépendance à Redis. Ce choix, déjà acté en ANNEXE D, est donc réalisable sans réserve technique. Voir ANNEXE G.2 pour la configuration concrète.

---

# 22. Domaine Offline / Synchronisation

## 22.1 Objectif

Permettre à une application mobile de fonctionner avec une connexion intermittente.

---

## 22.2 MobileOperation

Responsabilités :

- identifiant client ;
- appareil ;
- opération ;
- payload ;
- état de synchronisation ;
- résultat ;
- erreur éventuelle.

---

## 22.3 Idempotence

Exemple :

```text
client_operation_id = DEVICE-123-00001
```

Si la même opération arrive trois fois :

```text
1 → execute
2 → already processed
3 → already processed
```

---

## 22.4 SyncConflict

Types :

- stale version ;
- incompatible state ;
- authorization changed ;
- duplicate operation ;
- business conflict.

Les conflits financiers et de stock doivent être traités avec des règles métier explicites.

---

# 23. Domaine Core — Audit & Security Events

## 23.1 AuditLog

Représente une trace d'action métier.

Exemples :

- utilisateur invité ;
- rôle modifié ;
- vente annulée ;
- stock ajusté ;
- facture finalisée.

---

## 23.2 SecurityEvent

Événements :

- LOGIN_FAILED ;
- LOGIN_SUCCESS ;
- MFA_ENABLED ;
- MFA_FAILED ;
- PASSWORD_CHANGED ;
- SESSION_REVOKED ;
- PERMISSION_DENIED ;
- ACCOUNT_LOCKED.

---

## 23.3 Règles

Les logs doivent :

- être structurés ;
- contenir un correlation id ;
- minimiser les données sensibles ;
- être protégés contre la modification ;
- être accessibles uniquement aux rôles autorisés.

---

# 24. Reporting et Analytics

## 24.1 Objectif

Transformer les transactions en informations décisionnelles.

Indicateurs :

- chiffre d'affaires ;
- marge ;
- ventes par produit ;
- ventes par organisation ;
- stock dormant ;
- rotation ;
- dépenses ;
- encaissements ;
- créances ;
- performance commerciale.

---

## 24.2 Principe

Le reporting ne doit pas modifier les données transactionnelles.

Les calculs lourds peuvent être déportés vers Huey.

---

# 25. Modèle d'autorisation complet

Le modèle combine :

```text
Authentication
      +
Membership
      +
RoleAssignment
      +
Role
      +
Permission explicite
      +
Organization hierarchy
      +
propagate
      +
Object-level authorization
      +
Business rules
```

Il n'existe plus de `Organization scope` ni de modèle de permissions par wildcard.

## 25.1 Exemple

Pour :

```text
POST /sales/{id}/cancel
```

le système vérifie :

1. utilisateur authentifié ;
2. Membership active ;
3. résolution du tenant de la vente ;
4. RoleAssignments applicables ;
5. couverture de l'Organization par `propagate` ;
6. permission explicite `sales.orders.cancel` ;
7. vente existante ;
8. autorisation objet ;
9. statut annulable ;
10. éventuel seuil métier ;
11. audit.

## 25.2 Règles absolues

```text
Permission absente
    → DENY

Membership absente/inactive
    → DENY

RoleAssignment révoquée/expirée
    → DENY

Organization hors périmètre
    → DENY

Tenant différent
    → DENY

Permission platform_only via RBAC tenant
    → DENY
```

## 25.3 Absence de cache en V1

Le moteur d'autorisation est d'abord implémenté sans cache.

La priorité est :

```text
Correctness
Security
Tests
Performance
```

Une optimisation de cache pourra être introduite uniquement après mesure et avec une stratégie d'invalidation couvrant les changements IAM.

# 26. Données et classification

## 26.1 Public

Données destinées à être publiées.

## 26.2 Internal

Données internes non publiques.

## 26.3 Confidential

Clients, ventes, rapports, données commerciales.

## 26.4 Highly Sensitive

- mots de passe ;
- secrets MFA ;
- tokens ;
- credentials ;
- clés privées ;
- données de paiement sensibles.

Ces données ne doivent pas être exposées par :

- API ;
- logs ;
- événements ;
- exports non protégés.

---

# 27. Cycle de vie des données

Chaque domaine doit définir :

```text
Creation
   ↓
Active
   ↓
Historical
   ↓
Archived
   ↓
Deleted/Purged
```

La suppression physique ne doit pas être utilisée lorsque la conservation d'un fait historique est nécessaire.

---

# 28. API Architecture — Django Ninja

## 28.1 Structure conceptuelle

```text
api/
 ├── v1/
 │   ├── auth/
 │   ├── organizations/
 │   ├── catalog/
 │   ├── customers/
 │   ├── sales/
 │   ├── inventory/
 │   ├── finance/
 │   ├── expenses/
 │   ├── notifications/
 │   └── ...
```

## 28.2 Responsabilité des endpoints

Une route API doit :

1. authentifier ;
2. valider ;
3. autoriser ;
4. appeler le service ;
5. sérialiser la réponse.

La logique métier principale ne doit pas être enfouie dans les handlers.

---

# 29. Architecture Django par packages (apps)

BizCam sera organisé comme un **modular monolith Django composé d'applications autonomes**.

Le découpage en apps n'est pas un simple découpage technique des tables. Chaque app possède un **périmètre fonctionnel clair**, ses modèles, ses services, ses selectors lorsque des requêtes complexes le justifient, ses schémas API et ses tests. Il n'existe pas de couche Repository générique dans BizCam : l'ORM Django est utilisé directement depuis les services et les selectors.

La première app du projet est `core`.

## 29.1 App `core` — fondation transverse

`core` est l'app Django de base du système. Elle ne porte pas les opérations commerciales et ne doit pas devenir un "God App".

Elle fournit les primitives techniques communes utilisées par les autres apps.

### Responsabilités de `core`

```text
core/
├── files
├── audit_logs
├── security_events
├── outbox_messages
├── processed_messages
├── common infrastructure
└── shared persistence utilities
```

### Modèles appartenant à `core`

```text
File
FileAttachment
AuditLog
SecurityEvent
OutboxMessage
ProcessedMessage
```

`core` peut également contenir les abstractions techniques sans modèle persistant :

- UUID / timestamps communs ;
- identifiants de corrélation ;
- contexte de requête ;
- primitives d'idempotence ;
- abstractions de stockage ;
- sérialisation d'événements ;
- utilitaires de sécurité ;
- mécanismes communs de validation technique ;
- contrats d'événements ;
- base des tâches Huey ;
- outils de monitoring.

### Ce que `core` ne doit pas contenir

`core` ne doit pas posséder :

- `Sale` ;
- `Product` ;
- `Customer` ;
- `Stock` ;
- `Payment` ;
- `Invoice` ;
- `Role` ;
- `Permission` ;
- `Organization`.

Les règles métier restent dans les apps propriétaires.

### Règle d'import

```text
core
  ↑
  │
toutes les autres apps
```

`core` ne doit dépendre d'aucune app métier.

Une app métier peut utiliser `core`, mais `core` ne doit jamais importer `sales`, `inventory`, `finance`, etc.

---

## 29.2 App `iam` — identité, organisation et autorisation

`iam` fusionne définitivement les responsabilités précédemment séparées entre IAM et Organization.

```text
iam/
├── User
├── Organization
├── Membership
├── Role
├── Permission
├── RolePermission
├── RoleAssignment
├── Session
├── Device
├── MFADevice
└── PasswordResetToken
```

### Responsabilités

- identité globale ;
- hiérarchie Organization ;
- appartenance au tenant ;
- rôles ;
- permissions atomiques ;
- affectations de rôles ;
- propagation ;
- autorisation ;
- délégation ;
- sessions ;
- appareils ;
- MFA.

`iam` dépend de `core`, mais `core` ne dépend pas de `iam`.

---

## 29.3 App `catalog`

```text
catalog/
├── Category
├── Product
├── ProductVariant
├── UnitOfMeasure
├── ProductUnit
└── Tax
```

Responsabilités : catalogue, classification, unités, conversions, taxes et définition des produits.

---

## 29.4 App `crm`

```text
crm/
├── Customer
├── CustomerContact
├── CustomerAddress
└── CustomerActivity
```

Responsabilités : clients, contacts, adresses et historique CRM.

---

## 29.5 App `inventory`

```text
inventory/
├── Warehouse
├── Stock
├── StockMovement
├── StockReservation
├── StockTransfer
├── InventoryCount
└── InventoryCountItem
```

Responsabilités : stock courant, historique des mouvements, réservations, transferts et inventaires.

`Stock` reste une projection ; `StockMovement` reste la source historique.

---

## 29.6 App `sales`

```text
sales/
├── Sale
├── SaleLine
├── SaleDiscount
├── SaleReturn
└── SaleReturnLine
```

Responsabilités : cycle de vente, lignes, remises et retours.

---

## 29.7 App `procurement`

```text
procurement/
├── Supplier
├── PurchaseOrder
├── PurchaseOrderLine
├── GoodsReceipt
├── GoodsReceiptLine
├── SupplierInvoice
└── SupplierInvoiceLine
```

Responsabilités : fournisseurs, achats, commandes, réceptions et factures fournisseurs.

---

## 29.8 App `finance`

```text
finance/
├── PaymentProvider
├── Payment
├── PaymentTransaction
├── PaymentWebhook
├── Invoice
├── InvoiceLine
├── Refund
└── InvoiceSequence
```

Responsabilités : paiements, transactions de paiement, facturation, remboursements et numérotation des factures.

Les données sensibles liées aux fournisseurs de paiement restent contrôlées par l'app `finance`; les fichiers sensibles et l'audit technique restent dans `core`.

---

## 29.9 App `cash`

```text
cash/
├── CashRegister
├── CashSession
├── CashMovement
└── CashReconciliation
```

Responsabilités : gestion des caisses et rapprochement.

---

## 29.10 App `expenses`

```text
expenses/
├── ExpenseCategory
├── Expense
└── ExpenseApproval
```

Responsabilités : dépenses et processus d'approbation.

---

## 29.11 App `subscriptions`

```text
subscriptions/
├── Plan
├── PlanFeature
├── Subscription
└── UsageMetric
```

Responsabilités : abonnement SaaS, plans, fonctionnalités et quotas.

L'abonnement ne doit pas être confondu avec l'autorisation IAM.

---

## 29.12 App `notifications`

```text
notifications/
├── Notification
├── NotificationDelivery
└── NotificationPreference
```

Responsabilités : intention de notification, livraison multicanal et préférences.

Cette app peut dépendre de `core` pour l'Outbox et de `iam` pour les destinataires, mais ne doit pas être responsable du mécanisme général d'événements.

---

## 29.13 App `sync`

```text
sync/
├── MobileOperation
└── SyncConflict
```

Responsabilités : offline-first, idempotence des opérations mobiles et résolution des conflits.

---

## 29.14 App `reporting`

```text
reporting/
└── ReportExport
```

Responsabilités : projections, exports et indicateurs.

Les calculs lourds peuvent être exécutés par Huey.

---

## 29.15 App `integrations`

```text
integrations/
├── Integration
├── Credential
├── WebhookEndpoint
└── WebhookDelivery
```

Responsabilités : intégrations externes, credentials protégés et webhooks.

`PaymentProvider` reste dans `finance` lorsqu'il représente spécifiquement un fournisseur de paiement métier ; les intégrations génériques externes restent dans `integrations`.

---

## 29.16 App `accounting`

```text
accounting/
├── Account
├── Journal
├── JournalEntry
├── JournalEntryLine
└── FiscalYear
```

Responsabilités : comptabilité et période fiscale.

---

## 29.17 App `messaging` — V2+

```text
messaging/
├── Conversation
├── ThreadMember
├── Message
├── MessageAttachment
├── MessageMention
├── MessageReaction
├── MessageReadState
└── MessageEditHistory
```

Responsabilités : conversations, messages, mentions, réactions et lecture.

Les fichiers binaires ne sont jamais stockés dans `messaging`. `MessageAttachment` référence `core.files`.

---

## 29.18 Structure interne standard d'une app métier

Une app doit rester modulaire sans devenir un ensemble de fichiers arbitraires.

Structure recommandée :

```text
app_name/
├── apps.py
├── admin.py
├── models/
│   ├── __init__.py
│   └── ...
├── schemas/
│   ├── __init__.py
│   └── ...
├── api/
│   ├── __init__.py
│   └── ...
├── services/
│   ├── __init__.py
│   └── ...
├── selectors/
│   ├── __init__.py
│   └── ...
├── permissions.py
├── events.py
├── tasks.py
└── tests/
    ├── unit/
    ├── integration/
    └── api/
```

Une petite app peut conserver des fichiers simples (`models.py`, `services.py`, etc.). L'organisation en sous-packages devient obligatoire uniquement lorsque la taille du domaine le justifie.

### Accès aux données : ORM Django, QuerySets et Selectors

BizCam n'introduit pas de couche Repository abstraite. Django ORM est déjà l'abstraction de persistance utilisée par le projet.

Règles :

- les opérations CRUD simples utilisent directement `Model.objects` ;
- les requêtes réutilisables sur un modèle sont encapsulées dans des `QuerySet`/Managers ;
- les requêtes multi-modèles, de reporting ou de sélection complexes sont placées dans `selectors/` sous forme de fonctions ;
- les Services orchestrent les opérations métier et peuvent appeler directement l'ORM ou les selectors ;
- aucune signature de service ne reçoit de paramètre `*_repository=None` ;
- une abstraction supplémentaire n'est introduite que si un besoin concret apparaît (backend multiple, source externe, cache spécialisé ou autre frontière technique réelle).

Cette décision est volontaire : elle évite une surcouche de classes qui ne fournit aucune substitution réelle de backend et réduit le couplage artificiel entre Services et persistance.

---

## 29.19 Règles de dépendances entre apps

La règle générale est :

```text
core
  ↑
  └── iam
       ↑
       ├── catalog
       ├── crm
       ├── inventory
       ├── sales
       ├── procurement
       ├── finance
       ├── cash
       ├── expenses
       ├── subscriptions
       ├── notifications
       ├── sync
       ├── reporting
       ├── integrations
       ├── accounting
       └── messaging
```

Cette représentation est volontairement simplifiée : certaines apps métier peuvent dépendre d'autres domaines métier lorsque le contrat conceptuel l'exige.

La règle absolue est qu'une app ne doit pas contourner l'API interne d'une autre app pour manipuler directement ses invariants.

Exemple incorrect :

```text
sales.services
    ↓
UPDATE inventory_stock
```

Exemple correct :

```text
sales.services
    ↓
Inventory application service / domain command
    ↓
StockMovement
```

ou, lorsque la transaction le permet :

```text
sales transaction
    ├── Sale
    ├── Inventory service
    └── Outbox event → core
```

---

## 29.20 Ordre dans `INSTALLED_APPS`

Le projet doit charger les apps selon une hiérarchie lisible.

Exemple :

```python
INSTALLED_APPS = [
    # Django
    ...,

    # Foundation
    "apps.core",

    # Identity & organization
    "apps.iam",

    # Business domains
    "apps.catalog",
    "apps.crm",
    "apps.inventory",
    "apps.sales",
    "apps.procurement",
    "apps.finance",
    "apps.accounting",
    "apps.cash",
    "apps.expenses",
    "apps.subscriptions",

    # Platform / collaboration
    "apps.notifications",
    "apps.sync",
    "apps.reporting",
    "apps.integrations",
    "apps.messaging",
]
```

L'ordre de `INSTALLED_APPS` n'est pas une garantie de dépendance Python. Les dépendances doivent être explicites dans les imports et les migrations.

---

## 29.21 Principe de propriété des modèles

Chaque modèle possède un propriétaire unique.

Exemple :

| Modèle | App propriétaire |
|---|---|
| File | core |
| FileAttachment | core |
| AuditLog | core |
| SecurityEvent | core |
| OutboxMessage | core |
| ProcessedMessage | core |
| User | iam |
| Organization | iam |
| Membership | iam |
| Role | iam |
| Permission | iam |
| RolePermission | iam |
| RoleAssignment | iam |
| Session | iam |
| Device | iam |
| MFADevice | iam |
| Product | catalog |
| Customer | crm |
| Warehouse | inventory |
| Sale | sales |
| PurchaseOrder | procurement |
| Payment | finance |
| Invoice | finance |
| CashSession | cash |
| Expense | expenses |
| Subscription | subscriptions |
| Notification | notifications |
| MobileOperation | sync |
| ReportExport | reporting |
| Integration | integrations |
| JournalEntry | accounting |
| Conversation | messaging |

Cette table devient une référence de conception avant toute génération de modèle Django.

---

## 29.22 Principe de migration

Chaque app possède ses propres migrations Django.

Les migrations ne doivent pas devenir un moyen de placer des règles métier dans PostgreSQL.

Elles doivent principalement créer :

- tables ;
- colonnes ;
- clés étrangères ;
- contraintes structurelles ;
- index ;
- extensions explicitement nécessaires à la persistance.

La logique de migration de données complexe doit être écrite dans une migration Django dédiée lorsque nécessaire, testée et documentée.

---

# 30. Transactions PostgreSQL

Les opérations critiques doivent utiliser des transactions.

Exemple conceptuel :

```text
transaction.atomic()
    |
    ├── validate sale
    ├── reserve/update stock
    ├── create payment fact
    ├── create audit
    └── create outbox
commit
```

L'événement ne doit pas être publié avant le commit si sa validité dépend de la transaction.

---

# 31. Concurrence

Situations critiques :

- deux ventes consomment le même stock ;
- deux paiements utilisent la même référence ;
- deux sessions modifient une même ressource ;
- deux opérations offline arrivent simultanément.

Les stratégies possibles :

- contraintes uniques ;
- transactions ;
- verrouillage de lignes ;
- versioning optimiste ;
- idempotence.

---

# 32. PostgreSQL et rôle du schéma SQL

PostgreSQL est le système de persistance principal.

Le schéma SQL est **structurel et documentaire**. Il ne porte pas la logique métier de BizCam.

## 32.1 Ce qui appartient au SQL

Le SQL peut définir :

- tables ;
- colonnes ;
- types ;
- clés primaires ;
- clés étrangères ;
- contraintes d'unicité ;
- contraintes structurelles minimales ;
- index ;
- commentaires de documentation.

## 32.2 Ce qui appartient à Django

Toute la logique applicative et métier doit être implémentée dans Django.

Cela inclut notamment :

- autorisation ;
- validation métier ;
- propagation des rôles ;
- résolution de la hiérarchie ;
- contrôle de tenant ;
- délégation des rôles ;
- calculs ;
- transitions d'état ;
- idempotence ;
- orchestration des événements ;
- déclenchement Outbox ;
- gestion des conflits ;
- règles de suppression ;
- politique d'accès aux objets.

## 32.3 Interdictions dans le schéma SQL

Le schéma SQL ne doit pas contenir :

- fonctions métier PostgreSQL ;
- triggers métier ;
- procédures stockées ;
- `DO $$ ... $$` pour automatiser l'application des règles ;
- Row Level Security ;
- policies d'autorisation ;
- logique de propagation organisationnelle ;
- calculs métier ;
- mécanismes d'autorisation cachés.

Les exemples SQL de ce document servent à décrire la structure ou les requêtes conceptuelles nécessaires à l'implémentation Django ; ils ne constituent pas une implémentation métier à exécuter telle quelle.

## 32.4 PostgreSQL et intégrité

PostgreSQL reste responsable de la cohérence structurelle des données.

Cependant, une contrainte SQL ne doit pas être utilisée comme substitut à une règle métier lorsque celle-ci doit être évaluée par Django.

---
# 33. Indexation

Les requêtes fréquentes doivent prendre en compte :

```text
organization_id
root_id
parent_id
status
created_at
updated_at
external_reference
```

Pour l'IAM :

```text
(user_id, organization_id)
membership_id
(role_id, organization_id)
organization_id
permission_id
```

Les index composites sont définis à partir des vrais patterns de requête Django.

La priorité est d'indexer les chemins d'autorisation et les recherches tenant-aware sans multiplier les index inutiles.

---
# 34. Suppression

Trois stratégies :

### Hard delete

Pour des données purement techniques sans obligation de conservation.

### Soft delete

Pour certaines ressources métier.

### Immutable historical record

Pour les documents ou événements qui doivent rester traçables.

Il ne faut pas appliquer un soft delete universel.

---

# 35. Messagerie et architecture globale

La Messagerie doit être préparée dès maintenant.

Elle dépendra conceptuellement de :

```text
IAM
Files
Notifications
Audit
Events
```

mais ne doit pas dépendre directement des implémentations internes de Sales, Inventory ou Finance.

Une conversation contextualisée peut référencer un objet métier générique :

```text
context_type
context_id
```

avec une politique d'autorisation fournie par le domaine propriétaire.

---

# 36. Threat Model

## 36.1 Menaces principales

- accès inter-tenant ;
- BOLA ;
- escalade de privilèges ;
- vol de session ;
- brute force ;
- fuite de secrets ;
- webhook forgé ;
- double paiement ;
- fraude au stock ;
- injection ;
- téléchargement de fichier malveillant ;
- abus de messagerie ;
- manipulation offline ;
- exfiltration par export.

## 36.2 Mesures

Pour chaque menace :

```text
Prevent
Detect
Respond
Recover
```

---

# 37. Sécurité des fichiers

Les fichiers utilisateurs sont considérés comme non fiables.

Pipeline :

```text
Upload
 ↓
Authentication
 ↓
Authorization
 ↓
Size validation
 ↓
MIME validation
 ↓
Hash
 ↓
Antivirus
 ↓
Object storage
 ↓
Metadata DB
```

Les URLs de téléchargement peuvent être temporaires et signées.

---

# 38. Sécurité des APIs

Contrôles :

- authentification ;
- autorisation objet ;
- validation de schéma ;
- rate limiting ;
- pagination ;
- taille maximale ;
- timeouts ;
- idempotency keys ;
- gestion des erreurs ;
- journalisation ;
- inventaire des endpoints.

---

# 39. Notifications vs Messagerie

Une distinction stricte est nécessaire.

### Notification

```text
"Votre vente a été confirmée."
```

### Message

```text
"@Paul, peux-tu vérifier la livraison ?"
```

La notification peut être dérivée d'un événement.

La Messagerie constitue un contenu conversationnel persistant.

---

# 40. Événements métier principaux

## Commerce

- SaleCreated
- SaleConfirmed
- SaleCancelled
- SalePaid
- SaleRefunded

## Inventory

- StockMoved
- StockAdjusted
- TransferCreated
- TransferCompleted
- InventoryCountPosted

## Finance

- PaymentInitiated
- PaymentSucceeded
- PaymentFailed
- RefundCreated

## IAM

- UserInvited
- MembershipActivated
- RoleChanged
- SessionRevoked
- MFAEnabled

## Messaging

- ConversationCreated
- MemberAdded
- MessageCreated
- MessageMentioned
- MessageRead

---

# 41. Tests

## 41.1 Unit tests

Tester les invariants métier sans HTTP.

## 41.2 Integration tests

Tester PostgreSQL, transactions et contraintes.

## 41.3 API tests

Tester :

- status codes ;
- schemas ;
- authorization ;
- tenant isolation.

## 41.4 Security tests

Tester systématiquement :

```text
User A → Organization A
User A → Organization B
```

Le second doit être refusé.

## 41.5 Concurrency tests

Particulièrement :

- stock ;
- paiements ;
- réservation ;
- synchronisation.

---

# 42. Observabilité

Chaque requête doit pouvoir être corrélée.

Concept :

```text
correlation_id
request_id
actor_id
organization_id
operation
duration
status
```

Ne jamais inclure de secrets dans les logs.

---

# 43. Monitoring métier

Métriques :

- ventes/heure ;
- paiements échoués ;
- stock ajusté ;
- webhooks échoués ;
- tâches Huey échouées ;
- messages non lus ;
- erreurs API ;
- connexions refusées.

---

# 44. Backup et Disaster Recovery

PostgreSQL :

- sauvegardes automatiques ;
- restauration testée ;
- politique de rétention ;
- séparation des accès ;
- chiffrement.

Les objectifs RPO/RTO doivent être définis avant une exploitation critique.

---

# 45. Roadmap d'implémentation par apps Django

La roadmap d'implémentation suit désormais le découpage en apps.

## Phase 0 — `core`

Fondation technique obligatoire :

```text
core
├── common/base primitives
├── files
├── audit_logs
├── security_events
├── outbox_messages
└── processed_messages
```

Objectifs :

- modèles de base et conventions communes ;
- stockage et métadonnées de fichiers ;
- audit technique ;
- événements de sécurité ;
- Transactional Outbox ;
- déduplication des messages déjà traités ;
- contrats techniques utilisés par les autres apps ;
- intégration Huey ;
- tests fondamentaux.

`core` doit rester indépendant des domaines métier.

## Phase 1 — `iam`

```text
User
Organization
Membership
Role
Permission
RolePermission
RoleAssignment
Session
Device
MFADevice
PasswordResetToken
```

Ordre :

```text
User
 ↓
Organization
 ↓
Membership
 ↓
Permission
 ↓
Role + RolePermission
 ↓
RoleAssignment + propagate
 ↓
Authorization service
 ↓
Delegation service
 ↓
Object authorization
 ↓
Security tests
```

Cette phase établit l'isolation multi-tenant avant toute fonctionnalité métier.

## Phase 2 — `catalog`

Produits, variantes, catégories, unités, conversions et taxes.

## Phase 3 — `inventory`

Entrepôts, stock, mouvements, transferts, réservations et inventaires.

## Phase 4 — `crm`

Clients, contacts, adresses et activités CRM.

## Phase 5 — `sales`

Ventes, lignes, remises et retours.

Cette phase introduit les premiers flux inter-domaines importants avec `inventory`, `crm` et `core.outbox`.

## Phase 6 — `finance`

Paiements, fournisseurs de paiement, transactions techniques, factures, remboursements et séquences de facturation.

## Phase 7 — `cash`

Caisses, sessions et rapprochements.

## Phase 8 — `expenses`

Dépenses et approbations.

## Phase 9 — `subscriptions`

Plans, fonctionnalités, abonnements et métriques d'usage.

## Phase 10 — `notifications`

Notifications, livraisons et préférences.

## Phase 11 — `sync`

Offline-first, opérations mobiles et résolution des conflits.

## Phase 12 — `reporting`

Exports et indicateurs.

## Phase 13 — `procurement`

Fournisseurs, commandes d'achat, réceptions et factures fournisseurs.

## Phase 14 — `accounting`

Plan comptable, exercices, journaux et écritures.

## Phase 15 — `integrations`

Intégrations externes, credentials et webhooks.

## Phase 16 — `messaging` (V2+)

Messagerie opérationnelle complète.

---

## 45.1 Ordre de validation d'une app

Avant de considérer une app terminée :

```text
Models
 ↓
Migration
 ↓
Selectors
 ↓
Domain/Application Services
 ↓
Permissions
 ↓
API Django Ninja
 ↓
Events / Outbox
 ↓
Tasks Huey
 ↓
Audit
 ↓
Unit tests
 ↓
Integration tests
 ↓
Security tests
```

Toutes les règles métier restent dans les services Django et les tests associés.

---

# 46. Matrice apps → dépendances

| App | Dépend de | Produit / utilise |
|---|---|---|
| `core` | Django, PostgreSQL, infrastructure | Files, AuditLog, SecurityEvent, OutboxMessage, ProcessedMessage |
| `iam` | `core` | Identity / Access / Organization events |
| `catalog` | `iam`, `core` | Product / Catalog events |
| `crm` | `iam`, `core` | Customer events |
| `inventory` | `iam`, `catalog`, `core` | Stock events |
| `sales` | `iam`, `catalog`, `crm`, `inventory`, `core` | Sales events |
| `procurement` | `iam`, `catalog`, `inventory`, `core` | Procurement events |
| `finance` | `iam`, `sales`, `crm`, `core` | Payment / Invoice events |
| `accounting` | `iam`, `finance`, `sales`, `core` | Accounting events |
| `cash` | `iam`, `sales`, `finance`, `core` | Cash events |
| `expenses` | `iam`, `finance`, `core` | Expense events |
| `subscriptions` | `iam`, `core` | Subscription / Usage events |
| `notifications` | `iam`, `core` | Delivery events |
| `sync` | `iam`, business apps, `core` | Sync events |
| `reporting` | business apps, `core` | Export / reporting jobs |
| `integrations` | `core` + domain contracts | Webhook / integration events |
| `messaging` | `iam`, `core` | Message events |

### Règles

1. `core` ne dépend d'aucune app métier.
2. `iam` ne dépend d'aucun domaine commercial.
3. Une app peut publier via `core.outbox` sans connaître le consommateur final.
4. Une app ne doit pas écrire directement dans les tables internes d'une autre app.
5. Les dépendances croisées doivent passer par un service applicatif, un contrat ou un événement.
6. Les références FK inter-app sont autorisées lorsqu'elles représentent une relation structurelle stable ; elles ne remplacent pas les services de domaine.

---

# 47. Règles transversales

## 47.1 Règles de packaging

- `core` est la première app et la fondation transverse.
- `core` ne doit jamais importer une app métier.
- `iam` est l'unique propriétaire de User, Organization, Membership et Authorization.
- `files`, `audit_logs`, `security_events`, `outbox_messages` et `processed_messages` appartiennent à `core`.
- Un module métier qui a besoin d'un fichier dépend de `core.files`, jamais d'un stockage physique directement.
- Un module métier qui doit produire un événement utilise `core.outbox`.
- Un consommateur asynchrone idempotent utilise `core.processed_messages`.
- Les événements de sécurité utilisent `core.security_events` ; les événements métier sont produits par leur app propriétaire et persistés via `core.outbox`.
- `core` fournit des mécanismes ; il ne décide pas des règles commerciales.


1. Aucun domaine ne contourne IAM.
2. Aucun endpoint ne suppose qu'un ID connu est autorisé.
3. Aucun secret ne doit entrer dans un log.
4. Aucun paiement externe ne doit être traité comme synchrone et infaillible.
5. Aucun changement de stock critique ne doit être non traçable.
6. Aucun événement critique ne doit dépendre d'un appel externe dans la même transaction.
7. Les opérations offline doivent être idempotentes.
8. Les données historiques importantes ne doivent pas être écrasées.
9. Les exports sont soumis à autorisation.
10. Les fonctionnalités futures ne doivent pas compromettre les frontières actuelles.

---

# 48. Checklist de conception d'une nouvelle entité

Avant d'ajouter une entité :

- Quelle est sa responsabilité ?
- Quelle app Django la possède ?
- Quel domaine conceptuel la possède ?
- Est-elle une Aggregate Root ?
- Qui peut la créer ?
- Qui peut la modifier ?
- Qui peut la supprimer ?
- Quelles sont ses relations ?
- Quel est son cycle de vie ?
- Quels sont ses invariants ?
- Quelles données sont sensibles ?
- Quel est son tenant scope ?
- Quel est son organization scope ?
- Quels événements produit-elle ?
- Quels événements consomme-t-elle ?
- Est-elle auditée ?
- Doit-elle être idempotente ?
- Doit-elle être offline-compatible ?
- Quelle politique de conservation s'applique ?
- Quels contrôles de sécurité s'appliquent ?

---

# 49. Checklist de revue sécurité

Pour chaque fonctionnalité :

```text
[ ] Authentification
[ ] Authorization
[ ] Object-level authorization
[ ] Tenant isolation
[ ] Organization hierarchy isolation
[ ] Input validation
[ ] Output filtering
[ ] Rate limiting
[ ] Audit
[ ] Sensitive data handling
[ ] Error handling
[ ] Idempotence
[ ] Concurrency
[ ] Logging
[ ] Monitoring
[ ] Backup implications
```

---

# 50. Glossaire

**Aggregate Root** — Entité contrôlant un ensemble cohérent d'objets métier.

**BOLA** — Broken Object Level Authorization.

**Organization** — Organisation racine ou sous-organisation de la hiérarchie BizCam.

**Core** — App Django transverse contenant les primitives techniques communes : fichiers, audit, événements de sécurité, Outbox et déduplication des messages.

**App Django** — Module fonctionnel autonome du modular monolith BizCam possédant ses modèles, services, API et tests.

**Business Event** — Fait métier qui s'est produit.

**Huey** — Bibliothèque Python de tâches asynchrones utilisée par BizCam.

**IAM** — Identity and Access Management.

**Idempotence** — Capacité à rejouer une opération sans produire un effet supplémentaire.

**Membership** — Appartenance d'un utilisateur à une Organization racine (tenant).

**Multi-tenant** — Architecture isolant plusieurs organisations dans la même plateforme.

**Outbox** — Mécanisme de persistance transactionnelle des événements avant traitement asynchrone.

**RBAC** — Role-Based Access Control.

**Tenant** — Contexte d'isolation correspondant à une Organization racine.

**Django Ninja** — Framework d'API pour Django/Python.

**StockMovement** — Écriture historique expliquant une variation de stock.

**RoleAssignment** — Attribution d'un Role à une Membership sur une Organization donnée, avec une politique de propagation.

**propagate** — Attribut d'une RoleAssignment indiquant si le rôle s'étend aux Organizations descendantes.

**RolePermission** — Association explicite entre un Role et une Permission atomique.

**platform_only** — Indique qu'une Permission est réservée à la plateforme et ne peut pas être accordée via le RBAC d'un tenant.

**PaymentTransaction** — Interaction technique avec un fournisseur de paiement.

---

# 51. Conclusion

BizCam doit être construit comme une **plateforme métier modulaire et sécurisée**, et non comme une collection de tables.

La conception repose sur quatre couches :

```text
┌──────────────────────────────────────┐
│            Business domains          │
│ Sales / Stock / Finance / CRM / ... │
├──────────────────────────────────────┤
│          Platform capabilities       │
│ Core / Files / Outbox / Notifications │
├──────────────────────────────────────┤
│           Security & IAM             │
│ IAM / Organization / Authorization │
├──────────────────────────────────────┤
│          Infrastructure              │
│ Django / PostgreSQL / Huey / Storage │
└──────────────────────────────────────┘
```

La Messagerie appartient à la plateforme cible et doit donc être conçue dès maintenant, même si son implémentation est repoussée.

Le prochain niveau de conception consiste à transformer ce document en **modèle logique exhaustif**, avec pour chaque entité :

- identifiant ;
- attributs ;
- types conceptuels ;
- contraintes ;
- cardinalités ;
- index ;
- clés étrangères ;
- invariants ;
- stratégies de suppression ;
- stratégie de concurrence ;
- permissions ;
- événements ;
- mappings Django ;
- mappings PostgreSQL ;
- cas de tests.

Cette étape devra être réalisée avant la génération définitive des modèles Django et des migrations.


---

# ANNEXE A — Fiche normative à appliquer à chaque entité

> **Note de packaging :** chaque fiche d'entité doit maintenant préciser également l'**app Django propriétaire** du modèle. Une entité ne peut être possédée que par une seule app.


Pour éviter les modélisations superficielles, chaque entité BizCam devra disposer d'une fiche suivant le canevas ci-dessous.

## A.1 Identification

| Champ | Description |
|---|---|
| Nom | Nom métier |
| Domaine | Domaine propriétaire |
| Type | Entity / Aggregate Root / Value Object / Projection |
| Scope | Global / IAM & Organization / User |
| V1 | Oui / Non |
| Sensibilité | Public / Internal / Confidential / Highly Sensitive |

## A.2 Responsabilité

Décrire précisément le problème métier que l'entité représente.

## A.3 Responsabilités positives

Lister ce que l'entité doit faire ou porter.

## A.4 Responsabilités négatives

Lister explicitement ce qu'elle ne doit pas faire.

Cette section est essentielle pour empêcher le "God Model".

## A.5 Relations

Documenter :

- relation ;
- cardinalité ;
- optionalité ;
- ownership ;
- direction ;
- impact de suppression.

## A.6 Cycle de vie

Définir les états et transitions autorisées.

## A.7 Invariants

Chaque règle qui doit toujours être vraie doit être écrite explicitement.

## A.8 Autorisation

Décrire :

- qui peut lire ;
- qui peut créer ;
- qui peut modifier ;
- qui peut supprimer ;
- quelles permissions sont nécessaires ;
- quelles restrictions objet/organisation s'appliquent.

## A.9 Audit

Définir les actions qui nécessitent une trace.

## A.10 Événements

Définir :

- événements produits ;
- événements consommés ;
- caractère obligatoire ou optionnel ;
- comportement en cas d'échec.

## A.11 Données sensibles

Identifier les champs nécessitant :

- chiffrement ;
- masquage ;
- restriction ;
- rétention spécifique.

## A.12 Concurrence

Identifier les opérations pouvant entrer en conflit.

## A.13 Offline

Déterminer si l'entité peut être manipulée hors connexion.

## A.14 API

Lister les opérations API sans figer prématurément les détails HTTP.

## A.15 Persistance

Définir les contraintes conceptuelles qui devront devenir des contraintes PostgreSQL.

## A.16 Tests

Lister les cas :

- nominal ;
- erreur ;
- sécurité ;
- concurrence ;
- idempotence ;
- tenant isolation.

---

# ANNEXE B — Principes de séparation des responsabilités

Un module est correctement séparé si :

1. il possède un vocabulaire métier identifiable ;
2. il possède des règles qui lui appartiennent ;
3. il possède un propriétaire conceptuel ;
4. les autres modules le consomment via contrats ;
5. ses données ne sont pas manipulées directement par tous les autres modules.

Exemple incorrect :

```text
SaleService
    ↓
UPDATE inventory_stock
```

Exemple préférable :

```text
SaleService
    ↓
SaleConfirmed
    ↓
Inventory application service
    ↓
StockMovement
```

Lorsque la cohérence transactionnelle l'exige, plusieurs opérations peuvent toutefois participer à une même transaction PostgreSQL.

---

# ANNEXE C — Architecture logique cible

```text
                           CLIENTS
                 ┌────────────┼────────────┐
                 │            │            │
                Web         Mobile       API clients
                 │            │            │
                 └────────────┼────────────┘
                              ↓
                     Django Ninja API
                              ↓
        ┌─────────────────────┴─────────────────────┐
        │                                           │
     apps.core                                  apps.iam
        │                                           │
        │                              User / Organization / IAM
        │                                           │
        └─────────────────────┬─────────────────────┘
                              ↓
                  Business Django apps
      ┌───────────┬───────────┼───────────┬───────────┐
      │           │           │           │           │
   Catalog      CRM       Inventory      Sales      Finance
      │           │           │           │           │
      └───────────┴───────────┴───────────┴───────────┘
                              ↓
                         PostgreSQL
                              │
             ┌────────────────┼─────────────────┐
             │                │                 │
        core.outbox    core.audit_logs    core.security_events
             │
             ▼
            Huey
             │
       Notifications / Sync / Integrations / Reporting
```

`core` est présent au centre comme fondation transverse, mais ne remplace pas les apps métier et ne possède aucune règle commerciale.


---

# ANNEXE D — Décisions d'architecture initiales

| Décision | Choix |
|---|---|
| Backend | Django/Python |
| API | Django Ninja |
| ORM | Django ORM |
| DB | PostgreSQL |
| Async | Huey |
| Queue/persistance | PostgreSQL comme choix principal selon besoins Huey |
| Architecture | Modular monolith |
| Multi-tenant | Isolation logique forte |
| Authorization | RBAC + object/organization scope |
| Events | Transactional Outbox |
| Core / Files | Object storage |
| Mobile | Offline-aware |
| Messaging | Conception cible, V2+ |
| Accounting | Partie double conceptuelle |
| Core / Audit | Séparé du journal métier |
| Payments | Payment séparé de PaymentTransaction |
| Génération d'UUID | `gen_random_uuid()` natif PostgreSQL 13+, aucune extension requise |
| Isolation base de données | Isolation applicative Django au niveau tenant + contraintes PostgreSQL structurelles |
| Conteneurisation | Docker |
| Reverse proxy | Caddy |
| Stockage objet | S3-compatible (Backblaze B2 / Scaleway) |
| Monitoring | Sentry |

---

# ANNEXE E — Ordre recommandé d'implémentation

**Règle importante : le SQL n'est pas le lieu d'implémentation de la logique BizCam.**

Les migrations Django construiront le schéma PostgreSQL, mais les règles de domaine, d'autorisation, de propagation et d'orchestration seront implémentées et testées dans Django.

L'ordre recommandé est :

1. **`core`** — fondation technique : Files, AuditLog, SecurityEvent, OutboxMessage, ProcessedMessage et primitives communes.
2. **`iam`** — User, Organization, Membership, Role, Permission, RolePermission, RoleAssignment, sessions et MFA.
3. **`catalog`** — produits, variantes, unités, taxes.
4. **`inventory`** — entrepôts, stock, mouvements, transferts, inventaires.
5. **`crm`** — clients et activités.
6. **`sales`** — ventes et retours.
7. **`finance`** — paiements et facturation.
8. **`cash`** — caisses.
9. **`expenses`** — dépenses.
10. **`subscriptions`** — plans et abonnements.
11. **`notifications`** — notifications et livraisons.
12. **`sync`** — fondation offline et conflits.
13. **`procurement`** — achats et réceptions.
14. **`accounting`** — comptabilité.
15. **`reporting`** — exports et indicateurs.
16. **`integrations`** — intégrations externes et webhooks.
17. **`messaging`** — V2+.

### Sous-étapes obligatoires de `core`

```text
Conventions de modèles
 ↓
File / Storage abstraction
 ↓
AuditLog
 ↓
SecurityEvent
 ↓
OutboxMessage
 ↓
ProcessedMessage
 ↓
Huey integration
 ↓
Core tests
```

### Sous-étapes obligatoires de `iam`

```text
User
 ↓
Organization
 ↓
Membership
 ↓
Permission catalog
 ↓
Role + RolePermission
 ↓
RoleAssignment + propagate
 ↓
Authorization service
 ↓
Delegation service
 ↓
Object authorization
 ↓
Security tests
```

La génération des modèles Django ne doit pas introduire de logique cachée dans `save()`, les signaux ou les migrations pour remplacer les services métier.

---

# ANNEXE F — Critères de maturité du modèle

Le modèle conceptuel pourra être considéré comme prêt pour le modèle physique lorsque :

- chaque entité possède un propriétaire ;
- chaque relation possède une cardinalité ;
- chaque Aggregate Root possède ses invariants ;
- chaque domaine possède ses frontières ;
- chaque opération critique possède une stratégie transactionnelle ;
- chaque donnée sensible possède une politique ;
- chaque endpoint possède un modèle d'autorisation ;
- les événements importants sont identifiés ;
- l'idempotence est définie pour les opérations distribuées ;
- le multi-tenant est démontré ;
- la suppression et la conservation sont définies ;
- la Messagerie peut être ajoutée sans casser les autres domaines ;
- les modèles Django peuvent être dérivés sans introduire de nouvelles règles métier implicites.

---

# ANNEXE G — Règles d'implémentation technique validées

Cette annexe remplace les anciens patterns qui proposaient d'implémenter une partie de la sécurité dans PostgreSQL.

## G.1 Rôle de PostgreSQL

PostgreSQL fournit :

- persistance ;
- intégrité référentielle ;
- unicité ;
- index ;
- transactions ;
- contraintes structurelles explicitement retenues.

PostgreSQL ne fournit pas la logique d'autorisation BizCam.

En particulier, V1 ne doit pas utiliser :

- RLS ;
- policies d'autorisation ;
- triggers de sécurité ;
- fonctions métier ;
- procédures stockées ;
- `DO $$` pour installer automatiquement des règles.

## G.2 Rôle de Django

Django est responsable de :

- résolution de l'utilisateur ;
- résolution de la Membership ;
- résolution du tenant ;
- navigation de la hiérarchie Organization ;
- calcul de la couverture `propagate` ;
- résolution des RoleAssignments actives ;
- résolution des permissions explicites ;
- délégation ;
- validation métier ;
- object-level authorization ;
- audit ;
- création des événements Outbox.

## G.3 Huey

Huey exécute les traitements asynchrones.

PostgreSQL reste la persistance principale des données et de l'Outbox.

Le mécanisme exact de queue retenu dépend de la configuration Huey validée pour l'environnement cible ; il ne faut pas introduire Redis uniquement pour satisfaire le modèle d'autorisation.

## G.4 Hiérarchie Organization

La première implémentation utilise :

```text
parent_id
root_id
```

La vérification des descendants est effectuée par Django, éventuellement à l'aide d'une requête PostgreSQL récursive appelée depuis le service Django.

La requête SQL est alors un outil de lecture de données et non une logique métier persistée dans la base.

## G.5 Cache d'autorisation

Aucun cache d'autorisation en V1.

Toute optimisation ultérieure doit conserver un mécanisme d'invalidation fiable lors de :

```text
RoleAssignment created/revoked
Membership revoked/suspended
RolePermission added/removed
Role changed/deactivated
Organization hierarchy changed
```

---

# ANNEXE H — État du modèle physique et stratégie de convergence

## H.1 Schéma physique de référence

Le fichier SQL BizCam mis à jour constitue un **modèle physique de référence structurelle**.

Il reflète les décisions suivantes :

```text
Organization hiérarchique
IAM & Organization fusionnés
Membership tenant-scoped
Role
Permission atomique
RolePermission
RoleAssignment
propagate
Session
Device
MFADevice
```

Il ne constitue pas une implémentation de la logique métier.

## H.2 Suppressions par rapport à l'ancien modèle

Les éléments suivants ne font plus partie du modèle cible :

```text
Organization
membership_organisations descendantes
memberships.role_id
role_patterns
scope_mode
wildcards
RLS
policies PostgreSQL
triggers métier
fonctions métier SQL
```

## H.3 Convergence des références Organization

Les domaines métier doivent utiliser `organization_id` lorsqu'une ressource appartient à une Organization.

Les anciennes références `branch_id` doivent être supprimées et remplacées par le rattachement organisationnel approprié.

Le tenant racine est obtenu via :

```text
resource.organization.root_id
```

lorsque la ressource est rattachée directement à une Organization.

## H.4 Migration conceptuelle

Lorsqu'une ancienne Organization existe :

```text
Organization
└── Organization
```

elle est transformée en :

```text
Organization
└── Organization
```

La migration doit être réalisée par une procédure Django contrôlée et testée.

## H.5 SQL comme documentation

Lorsque ce document présente un extrait SQL destiné à expliquer une relation, une requête ou une structure, cet extrait doit être interprété comme :

```text
documentation technique
+
support de génération des migrations
```

et non comme l'endroit où placer les règles métier.

---

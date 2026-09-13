-- ============================================================================
-- BizCam — Schéma PostgreSQL complet organisé par applications Django
-- Version : 3.0 — Architecture par packages/apps
-- Technologies : Django / Django Ninja / Huey / PostgreSQL
-- ============================================================================
--
-- ORDRE DES APPS
-- 01. core          : fondations techniques/transverses
-- 02. iam           : identité, organisation et autorisation
-- 03. subscriptions
-- 04. catalog
-- 05. crm
-- 06. inventory
-- 07. sales
-- 08. finance
-- 09. cash
-- 10. expenses
-- 11. notifications
-- 12. reporting
-- 13. sync
-- 14. procurement
-- 15. accounting
-- 16. integrations
-- 17. messaging (V2+)
--
-- PRINCIPES
-- 1. Une section = une app Django propriétaire des modèles qu'elle crée.
-- 2. core est la première app technique : files, audit, security events, outbox,
--    processed messages et référentiels transverses.
-- 3. iam regroupe Organization et l'ensemble de l'IAM.
-- 4. Les permissions sont atomiques et explicites ; aucun wildcard/pattern.
-- 5. RoleAssignment porte organization_id + propagate.
-- 6. Toute logique métier, autorisation, hiérarchie, propagation, délégation,
--    calcul, traitement Outbox/Huey et validation applicative est implémentée
--    dans Django. Le SQL est uniquement déclaratif.
-- 7. Les ALTER TABLE à la fin servent uniquement à compléter les FK croisées
--    entre apps et à conserver un ordre de création lisible par package.
-- 8. Aucun trigger, fonction PL/pgSQL, procédure, RLS ou policy PostgreSQL.
-- ============================================================================

-- ============================================================================
-- 01. APP DJANGO: CORE
-- ============================================================================

-- 1. APP DJANGO: CORE — RÉFÉRENTIELS TRANSVERSES
-- ============================================================

CREATE TABLE currencies (
    code VARCHAR(3) PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    symbol VARCHAR(10),
    minor_unit SMALLINT NOT NULL DEFAULT 2,
    is_active BOOLEAN NOT NULL DEFAULT TRUE
);

-- La devise par défaut de l'organisation peut être stockée dans organizations.currency.
-- Les montants transactionnels portent leur propre currency_code.

-- ============================================================


-- 1. APP DJANGO: CORE — FILES
-- ============================================================

CREATE TABLE files (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL,

-- Nom du profil défini dans BIZCAM_FILE_PROFILES (settings)
profile VARCHAR(100) NOT NULL,

-- Clé unique dans le storage Django (générée par l'application)
storage_key VARCHAR(500) NOT NULL UNIQUE,
name VARCHAR(255) NOT NULL,
mime_type VARCHAR(255) NOT NULL,
size BIGINT NOT NULL,

-- Checksum SHA-256 (informatif, ne sert pas à la clé)
checksum VARCHAR(64) NOT NULL,
metadata JSONB DEFAULT '{}',
is_public BOOLEAN DEFAULT FALSE,

-- Dimensions extraites pour les images (Pillow)
width INTEGER, height INTEGER,

-- Statut (ACTIVE / DELETED)
status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
created_by_id UUID,
created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
deleted_at TIMESTAMPTZ,

-- Index
CONSTRAINT uq_files_storage_key UNIQUE (storage_key)
);

CREATE INDEX idx_files_organization ON files (organization_id);

CREATE INDEX idx_files_profile ON files (profile);

CREATE INDEX idx_files_organization_status ON files (organization_id, status);

CREATE INDEX idx_files_checksum ON files (checksum);

-- Table d'attachement polymorphique (GenericForeignKey)

CREATE TABLE file_attachments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL,

    file_id UUID NOT NULL REFERENCES files(id) ON DELETE CASCADE,

-- Polymorphic target (Django ContentType)
content_type_id INTEGER NOT NULL,
object_id UUID NOT NULL,
role VARCHAR(100) NOT NULL DEFAULT 'default',
sort_order INTEGER NOT NULL DEFAULT 0,
metadata JSONB DEFAULT '{}',
created_by_id UUID,
created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
-- Un fichier ne peut être attaché qu'une seule fois à une cible avec un rôle donné
CONSTRAINT uq_file_attachment_target_role UNIQUE (file_id, content_type_id, object_id, role)
);

CREATE INDEX idx_fileattachments_organization ON file_attachments (organization_id);

CREATE INDEX idx_fileattachments_file ON file_attachments (file_id);

CREATE INDEX idx_fileattachments_target ON file_attachments (content_type_id, object_id);

CREATE INDEX idx_fileattachments_org_target ON file_attachments (
    organization_id,
    content_type_id,
    object_id
);


-- ============================================================


-- 1. APP DJANGO: CORE — AUDIT & SECURITY EVENTS
-- ============================================================

CREATE TABLE audit_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL,
    user_id UUID,
    action VARCHAR(50) NOT NULL,
    entity VARCHAR(100),
    entity_id UUID,
    payload_before JSONB,
    payload_after JSONB,
    ip_address INET,
    user_agent TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_audit_logs_organization_entity ON audit_logs(organization_id, entity, entity_id);
CREATE INDEX idx_audit_logs_created_at ON audit_logs(created_at DESC);

CREATE TABLE security_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID,   -- NULL possible : événement pré-authentification
    user_id UUID,
    event_type VARCHAR(50) NOT NULL,   -- LOGIN_FAILED, MFA_FAILED, PERMISSION_DENIED, ACCOUNT_LOCKED, OUTBOX_MESSAGE_DEAD...
    ip_address INET,
    user_agent TEXT,
    metadata JSONB DEFAULT '{}',
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_security_events_organization ON security_events(organization_id, created_at DESC);
CREATE INDEX idx_security_events_type ON security_events(event_type);


-- ============================================================


-- 1. APP DJANGO: CORE — EVENTS / OUTBOX
-- ============================================================
-- Reprend exactement le modèle de BizCam_Design_Patterns_Django.md section 6.3.

CREATE TABLE outbox_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL,
    aggregate_type VARCHAR(100) NOT NULL,
    aggregate_id UUID NOT NULL,
    sequence_number BIGINT NOT NULL,
    event_type VARCHAR(150) NOT NULL,
    payload JSONB NOT NULL,
    criticality VARCHAR(20) NOT NULL DEFAULT 'STANDARD',   -- CRITICAL, STANDARD, LOW
    dispatch_hint VARCHAR(10) NOT NULL DEFAULT 'IMMEDIATE',  -- IMMEDIATE, BATCH
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING',   -- PENDING, PROCESSING, PROCESSED, FAILED, DEAD
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 8,
    available_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    locked_at TIMESTAMPTZ,
    locked_by VARCHAR(100),
    last_error TEXT,
    correlation_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),   -- jamais modifié après écriture (fait historique)
    processed_at TIMESTAMPTZ,
    CONSTRAINT uq_outbox_aggregate_sequence UNIQUE (aggregate_type, aggregate_id, sequence_number)
);
CREATE INDEX idx_outbox_status_available ON outbox_messages(status, available_at);
CREATE INDEX idx_outbox_aggregate ON outbox_messages(aggregate_type, aggregate_id, sequence_number);

CREATE TABLE processed_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    message_id UUID NOT NULL REFERENCES outbox_messages(id) ON DELETE CASCADE,
    handler_name VARCHAR(255) NOT NULL,
    status VARCHAR(20) NOT NULL,   -- SUCCESS, FAILED
    last_error TEXT,
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT uq_processed_message_handler UNIQUE (message_id, handler_name)
);



-- ============================================================

-- ============================================================================
-- 02. APP DJANGO: IAM
-- ============================================================================

-- 2. APP DJANGO: IAM — IDENTITY, ORGANIZATION & AUTHORIZATION
-- ============================================================
-- 
-- Architecture :
--   - User est une identité globale.
--   - Organization est l'unique unité organisationnelle et peut être
--     racine ou sous-organisation via parent_id.
--   - Tenant est un concept d'architecture : il correspond à l'Organization
--     racine identifiée par root_id.
--   - Membership représente l'appartenance d'un User au tenant racine.
--   - RoleAssignment porte le rôle, l'organisation d'ancrage et la
--     propagation éventuelle via propagate.
--   - Les permissions sont atomiques et toujours attribuées explicitement.
--   - Toute logique de hiérarchie, autorisation, délégation, propagation,
--     révocation effective et validation métier est implémentée dans Django.
--   - Ce fichier ne contient volontairement aucune fonction, trigger, RLS,
--     policy, procédure ou autre logique procédurale PostgreSQL.

CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email VARCHAR(255),
    phone VARCHAR(50),
    password_hash VARCHAR(255) NOT NULL,
    first_name VARCHAR(100),
    last_name VARCHAR(100),
    avatar_file_id UUID,
    is_active BOOLEAN DEFAULT TRUE,
    is_superuser BOOLEAN DEFAULT FALSE,
    last_login_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE UNIQUE INDEX uq_users_email_present ON users(email) WHERE email IS NOT NULL;
CREATE UNIQUE INDEX uq_users_phone_present ON users(phone) WHERE phone IS NOT NULL;

CREATE TABLE organizations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    parent_id UUID REFERENCES organizations(id) ON DELETE RESTRICT,
    root_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
    kind VARCHAR(50) NOT NULL,
    name VARCHAR(255) NOT NULL,
    code VARCHAR(100),
    country VARCHAR(100),
    currency VARCHAR(3) DEFAULT 'XAF',
    timezone VARCHAR(50) DEFAULT 'Africa/Douala',
    settings JSONB DEFAULT '{}',
    status VARCHAR(30) DEFAULT 'ACTIVE',
    is_active BOOLEAN DEFAULT TRUE,
    created_by UUID REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE UNIQUE INDEX uq_organizations_root_code
    ON organizations(root_id, code)
    WHERE code IS NOT NULL;
CREATE INDEX idx_organizations_parent ON organizations(parent_id);
CREATE INDEX idx_organizations_root ON organizations(root_id);
CREATE INDEX idx_organizations_root_status ON organizations(root_id, status);

CREATE TABLE roles (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID REFERENCES organizations(id) ON DELETE CASCADE,
    name VARCHAR(100) NOT NULL,
    description TEXT,
    rank INTEGER NOT NULL DEFAULT 0,
    is_system BOOLEAN DEFAULT FALSE,
    is_active BOOLEAN DEFAULT TRUE,
    created_by UUID REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(organization_id, name)
);
CREATE INDEX idx_roles_organization ON roles(organization_id);

CREATE TABLE permissions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code VARCHAR(150) UNIQUE NOT NULL,
    resource VARCHAR(100) NOT NULL,
    action VARCHAR(50) NOT NULL,
    platform_only BOOLEAN DEFAULT FALSE,
    is_active BOOLEAN DEFAULT TRUE,
    description TEXT
);
CREATE INDEX idx_permissions_active ON permissions(is_active);

CREATE TABLE role_permissions (
    role_id UUID NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
    permission_id UUID NOT NULL REFERENCES permissions(id) ON DELETE CASCADE,
    PRIMARY KEY (role_id, permission_id)
);

CREATE TABLE memberships (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status VARCHAR(20) NOT NULL DEFAULT 'INVITED',
    invited_at TIMESTAMPTZ DEFAULT NOW(),
    activated_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (organization_id, user_id)
);
CREATE INDEX idx_memberships_organization ON memberships(organization_id);
CREATE INDEX idx_memberships_user ON memberships(user_id);
CREATE INDEX idx_memberships_org_status ON memberships(organization_id, status);

CREATE TABLE role_assignments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    membership_id UUID NOT NULL REFERENCES memberships(id) ON DELETE CASCADE,
    role_id UUID NOT NULL REFERENCES roles(id) ON DELETE RESTRICT,
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE RESTRICT,
    propagate BOOLEAN NOT NULL DEFAULT FALSE,
    created_by UUID REFERENCES users(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    expires_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ
);
CREATE INDEX idx_role_assignments_membership ON role_assignments(membership_id);
CREATE INDEX idx_role_assignments_organization ON role_assignments(organization_id);
CREATE INDEX idx_role_assignments_role ON role_assignments(role_id);
CREATE INDEX idx_role_assignments_active ON role_assignments(membership_id, revoked_at, expires_at);

CREATE TABLE sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    device_id UUID,
    token_hash VARCHAR(255) NOT NULL,
    ip_address INET,
    user_agent TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    last_activity_at TIMESTAMPTZ DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ
);
CREATE INDEX idx_sessions_user ON sessions(user_id);

CREATE TABLE devices (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    device_identifier VARCHAR(255) NOT NULL,
    platform VARCHAR(50),
    last_seen_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    revoked_at TIMESTAMPTZ,
    UNIQUE(user_id, device_identifier)
);
CREATE INDEX idx_devices_user ON devices(user_id);

CREATE TABLE mfa_devices (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    secret_encrypted TEXT NOT NULL,
    is_active BOOLEAN DEFAULT FALSE,
    verified_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    revoked_at TIMESTAMPTZ
);
CREATE INDEX idx_mfa_devices_user ON mfa_devices(user_id);

CREATE TABLE password_reset_tokens (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash VARCHAR(255) NOT NULL UNIQUE,
    expires_at TIMESTAMPTZ NOT NULL,
    used_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_password_reset_tokens_user ON password_reset_tokens(user_id);


-- ============================================================

-- ============================================================================
-- 03. APP DJANGO: SUBSCRIPTIONS
-- ============================================================================

-- 3. APP DJANGO: SUBSCRIPTIONS
-- ============================================================

CREATE TABLE plans (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code VARCHAR(50) UNIQUE NOT NULL,
    name VARCHAR(100) NOT NULL,
    price DECIMAL(15, 2) NOT NULL DEFAULT 0,
    currency_code VARCHAR(3) NOT NULL DEFAULT 'XAF' REFERENCES currencies(code),
    billing_period VARCHAR(20),
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE plan_features (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    plan_id UUID NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    feature_code VARCHAR(100) NOT NULL,
    limit_value INTEGER,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(plan_id, feature_code)
);

CREATE TABLE subscriptions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    plan_id UUID NOT NULL REFERENCES plans(id),
    status VARCHAR(20) NOT NULL DEFAULT 'TRIAL',
    current_period_start TIMESTAMPTZ NOT NULL,
    current_period_end TIMESTAMPTZ NOT NULL,
    cancel_at_period_end BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_subscriptions_organization ON subscriptions(organization_id);

CREATE TABLE usage_metrics (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    metric_code VARCHAR(100) NOT NULL,
    period_start DATE NOT NULL,
    period_end DATE NOT NULL,
    value INTEGER NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(organization_id, metric_code, period_start)
);
CREATE INDEX idx_usage_metrics_organization ON usage_metrics(organization_id);


-- ============================================================

-- ============================================================================
-- 04. APP DJANGO: CATALOG
-- ============================================================================

-- 4. APP DJANGO: CATALOG
-- ============================================================

CREATE TABLE categories (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    parent_id UUID REFERENCES categories(id) ON DELETE CASCADE,
    name VARCHAR(100) NOT NULL,
    description TEXT,
    sort_order INTEGER DEFAULT 0,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_categories_organization_parent ON categories(organization_id, parent_id);

CREATE TABLE units_of_measure (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    code VARCHAR(20) NOT NULL,
    name VARCHAR(100) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT uq_uom_organization_code UNIQUE (organization_id, code)
);

CREATE TABLE taxes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    name VARCHAR(100) NOT NULL,
    code VARCHAR(50),
    type VARCHAR(20) NOT NULL DEFAULT 'VAT',
    rate DECIMAL(7, 4) NOT NULL,
    compoundable BOOLEAN NOT NULL DEFAULT FALSE,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE UNIQUE INDEX uq_taxes_organization_code ON taxes(organization_id, code) WHERE code IS NOT NULL;
CREATE INDEX idx_taxes_organization ON taxes(organization_id);

CREATE TABLE products (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    category_id UUID REFERENCES categories(id),
    unit_of_measure_id UUID REFERENCES units_of_measure(id),
    tax_id UUID REFERENCES taxes(id),
    name VARCHAR(255) NOT NULL,
    sku VARCHAR(100),
    barcode VARCHAR(100),
    description TEXT,
    cost_price DECIMAL(15, 2) NOT NULL DEFAULT 0,
    sale_price DECIMAL(15, 2) NOT NULL DEFAULT 0,
    asset_account_id UUID,
    expense_account_id UUID,
    income_account_id UUID,
    min_stock_alert INTEGER DEFAULT 0,
    is_active BOOLEAN DEFAULT TRUE,
    is_service BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE UNIQUE INDEX uq_products_organization_sku ON products(organization_id, sku) WHERE sku IS NOT NULL;
CREATE UNIQUE INDEX uq_products_organization_barcode ON products(organization_id, barcode) WHERE barcode IS NOT NULL;
CREATE INDEX idx_products_organization ON products(organization_id);
CREATE INDEX idx_products_category ON products(category_id);

CREATE TABLE product_variants (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    product_id UUID NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    attributes JSONB NOT NULL DEFAULT '{}',
    sku VARCHAR(100),
    barcode VARCHAR(100),
    price_override DECIMAL(15, 2),
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE UNIQUE INDEX uq_product_variants_org_sku ON product_variants(organization_id, sku) WHERE sku IS NOT NULL;
CREATE UNIQUE INDEX uq_product_variants_org_barcode ON product_variants(organization_id, barcode) WHERE barcode IS NOT NULL;
CREATE INDEX idx_product_variants_product ON product_variants(product_id);
CREATE INDEX idx_product_variants_organization ON product_variants(organization_id);

CREATE TABLE product_units (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    from_unit_id UUID NOT NULL REFERENCES units_of_measure(id),
    to_unit_id UUID NOT NULL REFERENCES units_of_measure(id),
    conversion_factor DECIMAL(15, 6) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(from_unit_id, to_unit_id)
);


-- ============================================================

-- ============================================================================
-- 05. APP DJANGO: CRM
-- ============================================================================

-- 5. APP DJANGO: CRM
-- ============================================================

CREATE TABLE customers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    first_name VARCHAR(100),
    last_name VARCHAR(100),
    company_name VARCHAR(255),
    email VARCHAR(255),
    phone VARCHAR(50),
    tax_id VARCHAR(100),
    credit_limit DECIMAL(15, 2) DEFAULT 0,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_customers_organization ON customers(organization_id);
CREATE INDEX idx_customers_phone ON customers(phone);

CREATE TABLE customer_contacts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    customer_id UUID NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    name VARCHAR(150) NOT NULL,
    role VARCHAR(100),
    phone VARCHAR(50),
    email VARCHAR(255),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_customer_contacts_customer ON customer_contacts(customer_id);

CREATE TABLE customer_addresses (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    customer_id UUID NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    type VARCHAR(20) NOT NULL,
    address TEXT NOT NULL,
    city VARCHAR(100),
    region VARCHAR(100),
    country VARCHAR(100),
    is_default BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_customer_addresses_customer ON customer_addresses(customer_id);

CREATE TABLE customer_activities (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    customer_id UUID NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    activity_type VARCHAR(50) NOT NULL,
    description TEXT,
    related_entity VARCHAR(50),
    related_entity_id UUID,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_customer_activities_customer ON customer_activities(customer_id, created_at DESC);


-- ============================================================

-- ============================================================================
-- 06. APP DJANGO: INVENTORY
-- ============================================================================

-- 6. APP DJANGO: INVENTORY
-- ============================================================

CREATE TABLE warehouses (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    name VARCHAR(100) NOT NULL,
    code VARCHAR(50),
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_warehouses_organization ON warehouses(organization_id);

CREATE TABLE stock (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    product_id UUID NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    variant_id UUID REFERENCES product_variants(id) ON DELETE CASCADE,
    warehouse_id UUID NOT NULL REFERENCES warehouses(id) ON DELETE CASCADE,
    quantity DECIMAL(15, 3) NOT NULL DEFAULT 0,
    reserved_quantity DECIMAL(15, 3) NOT NULL DEFAULT 0,
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE UNIQUE INDEX uq_stock_no_variant ON stock(organization_id, product_id, warehouse_id) WHERE variant_id IS NULL;
CREATE UNIQUE INDEX uq_stock_with_variant ON stock(organization_id, product_id, variant_id, warehouse_id) WHERE variant_id IS NOT NULL;
CREATE INDEX idx_stock_organization_product ON stock(organization_id, product_id);

CREATE TABLE stock_movements (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    product_id UUID NOT NULL REFERENCES products(id),
    variant_id UUID REFERENCES product_variants(id),
    warehouse_id UUID NOT NULL REFERENCES warehouses(id),
    movement_type VARCHAR(30) NOT NULL,
    quantity_delta DECIMAL(15, 3) NOT NULL,
    quantity_before DECIMAL(15, 3) NOT NULL,
    quantity_after DECIMAL(15, 3) NOT NULL,
    reference_entity VARCHAR(50),
    reference_id UUID,
    reason TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    created_by UUID REFERENCES users(id)
);
CREATE INDEX idx_stock_movements_product ON stock_movements(product_id);
CREATE INDEX idx_stock_movements_reference ON stock_movements(reference_entity, reference_id);
CREATE INDEX idx_stock_movements_created_at ON stock_movements(created_at DESC);

CREATE TABLE stock_reservations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    product_id UUID NOT NULL REFERENCES products(id),
    variant_id UUID REFERENCES product_variants(id),
    warehouse_id UUID NOT NULL REFERENCES warehouses(id),
    quantity DECIMAL(15, 3) NOT NULL,
    reference_entity VARCHAR(50),
    reference_id UUID,
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',
    created_at TIMESTAMPTZ DEFAULT NOW(),
    released_at TIMESTAMPTZ
);
CREATE INDEX idx_stock_reservations_product_warehouse ON stock_reservations(product_id, warehouse_id, status);

CREATE TABLE stock_transfers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    product_id UUID NOT NULL REFERENCES products(id),
    variant_id UUID REFERENCES product_variants(id),
    from_warehouse_id UUID NOT NULL REFERENCES warehouses(id),
    to_warehouse_id UUID NOT NULL REFERENCES warehouses(id),
    quantity DECIMAL(15, 3) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING',
    created_at TIMESTAMPTZ DEFAULT NOW(),
    completed_at TIMESTAMPTZ
);
CREATE INDEX idx_stock_transfers_organization ON stock_transfers(organization_id);

CREATE TABLE inventory_counts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    warehouse_id UUID NOT NULL REFERENCES warehouses(id),
    reference VARCHAR(50) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'PLANNED',
    counted_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT uq_inventory_counts_org_reference UNIQUE (organization_id, reference)
);

CREATE TABLE inventory_count_items (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    inventory_count_id UUID NOT NULL REFERENCES inventory_counts(id) ON DELETE CASCADE,
    product_id UUID NOT NULL REFERENCES products(id),
    variant_id UUID REFERENCES product_variants(id),
    expected_quantity DECIMAL(15, 3) NOT NULL,
    counted_quantity DECIMAL(15, 3) NOT NULL,
    difference DECIMAL(15, 3),
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_inventory_count_items_count ON inventory_count_items(inventory_count_id);


-- ============================================================

-- ============================================================================
-- 07. APP DJANGO: SALES
-- ============================================================================

-- 7. APP DJANGO: SALES
-- ============================================================

CREATE TABLE sales (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    warehouse_id UUID REFERENCES warehouses(id),
    customer_id UUID REFERENCES customers(id),
    user_id UUID REFERENCES users(id),
    reference VARCHAR(50) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'DRAFT',
    payment_status VARCHAR(20) DEFAULT 'PENDING',
    subtotal DECIMAL(15, 2) NOT NULL DEFAULT 0,
    tax_amount DECIMAL(15, 2) DEFAULT 0,
    discount_amount DECIMAL(15, 2) DEFAULT 0,
    total DECIMAL(15, 2) NOT NULL DEFAULT 0,
    paid_amount DECIMAL(15, 2) DEFAULT 0,
    currency_code VARCHAR(3) NOT NULL DEFAULT 'XAF' REFERENCES currencies(code),
    sale_date DATE NOT NULL DEFAULT CURRENT_DATE,
    notes TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    created_by UUID REFERENCES users(id),
    CONSTRAINT uq_sales_organization_reference UNIQUE (organization_id, reference)
);
CREATE INDEX idx_sales_organization ON sales(organization_id);
CREATE INDEX idx_sales_customer ON sales(customer_id);
CREATE INDEX idx_sales_status ON sales(status);

CREATE TABLE sale_lines (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    sale_id UUID NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
    product_id UUID NOT NULL REFERENCES products(id),
    variant_id UUID REFERENCES product_variants(id),
    quantity DECIMAL(15, 3) NOT NULL,
    unit_price DECIMAL(15, 2) NOT NULL,
    discount_amount DECIMAL(15, 2) DEFAULT 0,
    tax_rate DECIMAL(5, 2) DEFAULT 0,
    tax_amount DECIMAL(15, 2) DEFAULT 0,
    total DECIMAL(15, 2) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_sale_lines_sale ON sale_lines(sale_id);

CREATE TABLE sale_discounts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    sale_id UUID NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
    sale_line_id UUID REFERENCES sale_lines(id) ON DELETE CASCADE,
    type VARCHAR(10) NOT NULL,
    value DECIMAL(15, 2) NOT NULL,
    reason TEXT,
    approved_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE sale_returns (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    sale_id UUID NOT NULL REFERENCES sales(id),
    reference VARCHAR(50) NOT NULL,
    reason TEXT,
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING',
    total_refunded DECIMAL(15, 2) DEFAULT 0,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    created_by UUID REFERENCES users(id),
    CONSTRAINT uq_sale_returns_org_reference UNIQUE (organization_id, reference)
);

CREATE TABLE sale_return_lines (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    sale_return_id UUID NOT NULL REFERENCES sale_returns(id) ON DELETE CASCADE,
    sale_line_id UUID NOT NULL REFERENCES sale_lines(id),
    quantity DECIMAL(15, 3) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);


-- ============================================================

-- ============================================================================
-- 08. APP DJANGO: FINANCE
-- ============================================================================

-- 8. APP DJANGO: FINANCE
-- ============================================================

CREATE TABLE payment_providers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    name VARCHAR(100) NOT NULL,
    config JSONB DEFAULT '{}',
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_payment_providers_organization ON payment_providers(organization_id);

CREATE TABLE invoice_sequences (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    fiscal_year_id UUID NOT NULL,
    code VARCHAR(50) NOT NULL,
    prefix VARCHAR(50),
    current_number BIGINT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT uq_invoice_sequences_org_year_code UNIQUE (organization_id, fiscal_year_id, code)
);
CREATE INDEX idx_invoice_sequences_organization ON invoice_sequences(organization_id);

CREATE TABLE invoices (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    customer_id UUID REFERENCES customers(id),
    sale_id UUID REFERENCES sales(id),
    fiscal_year_id UUID,
    invoice_sequence_id UUID,
    reference VARCHAR(50) NOT NULL,
    legal_mentions TEXT,
    status VARCHAR(20) NOT NULL DEFAULT 'DRAFT',
    invoice_date DATE NOT NULL DEFAULT CURRENT_DATE,
    due_date DATE,
    subtotal DECIMAL(15, 2) NOT NULL DEFAULT 0,
    tax_amount DECIMAL(15, 2) DEFAULT 0,
    discount_amount DECIMAL(15, 2) DEFAULT 0,
    total DECIMAL(15, 2) NOT NULL DEFAULT 0,
    paid_amount DECIMAL(15, 2) DEFAULT 0,
    currency_code VARCHAR(3) NOT NULL DEFAULT 'XAF' REFERENCES currencies(code),
    voided_by_invoice_id UUID REFERENCES invoices(id),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT uq_invoices_organization_reference UNIQUE (organization_id, reference)
);
CREATE INDEX idx_invoices_organization ON invoices(organization_id);
CREATE INDEX idx_invoices_customer ON invoices(customer_id);
CREATE INDEX idx_invoices_status ON invoices(status);

CREATE TABLE invoice_lines (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    invoice_id UUID NOT NULL REFERENCES invoices(id) ON DELETE CASCADE,
    product_id UUID REFERENCES products(id),
    description TEXT NOT NULL,
    quantity DECIMAL(10, 2) NOT NULL,
    unit_price DECIMAL(15, 2) NOT NULL,
    tax_rate DECIMAL(5, 2) DEFAULT 0,
    tax_amount DECIMAL(15, 2) DEFAULT 0,
    discount_amount DECIMAL(15, 2) DEFAULT 0,
    total DECIMAL(15, 2) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_invoice_lines_invoice ON invoice_lines(invoice_id);

CREATE TABLE payments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    customer_id UUID REFERENCES customers(id),
    sale_id UUID REFERENCES sales(id),
    invoice_id UUID REFERENCES invoices(id),
    expense_id UUID,
    direction VARCHAR(10) NOT NULL DEFAULT 'IN',
    method VARCHAR(20) NOT NULL,
    amount DECIMAL(15, 2) NOT NULL,
    currency_code VARCHAR(3) NOT NULL DEFAULT 'XAF' REFERENCES currencies(code),
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING',
    idempotency_key VARCHAR(100),
    payment_date DATE NOT NULL DEFAULT CURRENT_DATE,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    created_by UUID REFERENCES users(id),
    CONSTRAINT uq_payments_organization_idempotency UNIQUE (organization_id, idempotency_key)
);
CREATE INDEX idx_payments_organization ON payments(organization_id);
CREATE INDEX idx_payments_sale ON payments(sale_id);

CREATE TABLE payment_transactions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    payment_id UUID NOT NULL REFERENCES payments(id) ON DELETE CASCADE,
    provider_id UUID REFERENCES payment_providers(id),
    external_reference VARCHAR(255),
    status VARCHAR(20) NOT NULL DEFAULT 'INITIATED',
    request_metadata JSONB,
    response_metadata JSONB,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_payment_transactions_payment ON payment_transactions(payment_id);
CREATE INDEX idx_payment_transactions_external ON payment_transactions(external_reference);

CREATE TABLE payment_webhooks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    provider_id UUID NOT NULL REFERENCES payment_providers(id),
    payload_metadata JSONB,
    signature_valid BOOLEAN NOT NULL DEFAULT FALSE,
    processed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_payment_webhooks_provider ON payment_webhooks(provider_id, created_at);

CREATE TABLE refunds (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    payment_id UUID NOT NULL REFERENCES payments(id),
    amount DECIMAL(15, 2) NOT NULL,
    reason TEXT,
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING',
    external_reference VARCHAR(255),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_refunds_payment ON refunds(payment_id);


-- ============================================================

-- ============================================================================
-- 09. APP DJANGO: CASH
-- ============================================================================

-- 9. APP DJANGO: CASH
-- ============================================================

CREATE TABLE cash_registers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    name VARCHAR(100) NOT NULL,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_cash_registers_organization ON cash_registers(organization_id);

CREATE TABLE cash_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    cash_register_id UUID NOT NULL REFERENCES cash_registers(id),
    opened_by UUID REFERENCES users(id),
    opening_balance DECIMAL(15, 2) NOT NULL DEFAULT 0,
    expected_balance DECIMAL(15, 2) DEFAULT 0,
    counted_balance DECIMAL(15, 2),
    status VARCHAR(20) NOT NULL DEFAULT 'OPEN',
    opened_at TIMESTAMPTZ DEFAULT NOW(),
    closed_at TIMESTAMPTZ
);
CREATE INDEX idx_cash_sessions_register ON cash_sessions(cash_register_id, status);

CREATE TABLE cash_movements (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    cash_session_id UUID NOT NULL REFERENCES cash_sessions(id) ON DELETE CASCADE,
    movement_type VARCHAR(20) NOT NULL,
    amount DECIMAL(15, 2) NOT NULL,
    reason VARCHAR(150),
    reference_entity VARCHAR(50),
    reference_id UUID,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    created_by UUID REFERENCES users(id)
);
CREATE INDEX idx_cash_movements_session ON cash_movements(cash_session_id);

CREATE TABLE cash_reconciliations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    cash_session_id UUID NOT NULL REFERENCES cash_sessions(id),
    expected_balance DECIMAL(15, 2) NOT NULL,
    counted_balance DECIMAL(15, 2) NOT NULL,
    difference DECIMAL(15, 2),
    approved_by UUID REFERENCES users(id),
    approved_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW()
);


-- ============================================================

-- ============================================================================
-- 10. APP DJANGO: EXPENSES
-- ============================================================================

-- 10. APP DJANGO: EXPENSES
-- ============================================================

CREATE TABLE expense_categories (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    name VARCHAR(100) NOT NULL,
    account_id UUID,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_expense_categories_organization ON expense_categories(organization_id);

CREATE TABLE expenses (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    category_id UUID REFERENCES expense_categories(id),
    amount DECIMAL(15, 2) NOT NULL,
    currency_code VARCHAR(3) NOT NULL DEFAULT 'XAF' REFERENCES currencies(code),
    expense_date DATE NOT NULL DEFAULT CURRENT_DATE,
    description TEXT,
    beneficiary VARCHAR(255),
    receipt_file_id UUID,
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING',
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    created_by UUID REFERENCES users(id)
);
CREATE INDEX idx_expenses_organization ON expenses(organization_id);
CREATE INDEX idx_expenses_date ON expenses(expense_date);

CREATE TABLE expense_approvals (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    expense_id UUID NOT NULL REFERENCES expenses(id) ON DELETE CASCADE,
    approver_id UUID NOT NULL REFERENCES users(id),
    decision VARCHAR(20) NOT NULL,
    comment TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);


-- ============================================================

-- ============================================================================
-- 11. APP DJANGO: NOTIFICATIONS
-- ============================================================================

-- 11. APP DJANGO: NOTIFICATIONS
-- ============================================================

CREATE TABLE notifications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id UUID REFERENCES users(id) ON DELETE CASCADE,
    type VARCHAR(50),
    title VARCHAR(255) NOT NULL,
    body TEXT,
    channel VARCHAR(20),   -- PUSH, SMS, EMAIL, WHATSAPP, IN_APP
    status VARCHAR(20) DEFAULT 'PENDING',
    external_reference VARCHAR(255),
    sent_at TIMESTAMPTZ,
    read_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_notifications_organization_user ON notifications(organization_id, user_id);

CREATE TABLE notification_deliveries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    notification_id UUID NOT NULL REFERENCES notifications(id) ON DELETE CASCADE,
    channel VARCHAR(20) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING',
    attempts INTEGER DEFAULT 0,
    last_error TEXT,
    delivered_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE notification_preferences (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    channel VARCHAR(20) NOT NULL,
    is_enabled BOOLEAN DEFAULT TRUE,
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(user_id, channel)
);


-- ============================================================

-- ============================================================================
-- 12. APP DJANGO: REPORTING
-- ============================================================================

-- 12. APP DJANGO: REPORTING
-- ============================================================
-- Le reporting lit les tables existantes (agrégats) ; aucune table
-- dédiée n'est nécessaire hors journalisation des exports (UC-122).

CREATE TABLE report_exports (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    report_type VARCHAR(50) NOT NULL,   -- sales, inventory, finance, expenses
    period_start DATE,
    period_end DATE,
    file_id UUID REFERENCES files(id),
    requested_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_report_exports_organization ON report_exports(organization_id);


-- ============================================================

-- ============================================================================
-- 13. APP DJANGO: SYNC
-- ============================================================================

-- 13. APP DJANGO: SYNC
-- ============================================================

CREATE TABLE mobile_operations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    device_id UUID NOT NULL REFERENCES devices(id),
    operation_type VARCHAR(50) NOT NULL,
    entity VARCHAR(50),
    entity_id UUID,
    payload JSONB NOT NULL,
    client_operation_id UUID NOT NULL,
    sync_status VARCHAR(20) NOT NULL DEFAULT 'PENDING',   -- PENDING, SYNCED, CONFLICT, FAILED
    retry_count INTEGER DEFAULT 0,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    synced_at TIMESTAMPTZ,
    CONSTRAINT uq_mobile_operations_org_client_op UNIQUE (organization_id, client_operation_id)
);
CREATE INDEX idx_mobile_operations_organization_status ON mobile_operations(organization_id, sync_status);

CREATE TABLE sync_conflicts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    mobile_operation_id UUID NOT NULL REFERENCES mobile_operations(id) ON DELETE CASCADE,
    conflict_type VARCHAR(50) NOT NULL,
    resolution_status VARCHAR(20) NOT NULL DEFAULT 'OPEN',   -- OPEN, RESOLVED, ESCALATED
    resolved_by UUID REFERENCES users(id),
    resolution_notes TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    resolved_at TIMESTAMPTZ
);


-- ============================================================

-- ============================================================================
-- 14. APP DJANGO: PROCUREMENT
-- ============================================================================

-- 14. APP DJANGO: PROCUREMENT
-- ============================================================

CREATE TABLE suppliers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    company_name VARCHAR(255) NOT NULL,
    contact_name VARCHAR(100),
    email VARCHAR(255),
    phone VARCHAR(50),
    address TEXT,
    payment_terms VARCHAR(50),
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_suppliers_organization ON suppliers(organization_id);

CREATE TABLE purchase_orders (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    supplier_id UUID NOT NULL REFERENCES suppliers(id),
    reference VARCHAR(50) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'DRAFT',   -- DRAFT, SUBMITTED, APPROVED, PARTIALLY_RECEIVED, RECEIVED, CLOSED
    order_date DATE NOT NULL DEFAULT CURRENT_DATE,
    expected_delivery_date DATE,
    subtotal DECIMAL(15, 2) NOT NULL DEFAULT 0,
    tax_amount DECIMAL(15, 2) DEFAULT 0,
    total DECIMAL(15, 2) NOT NULL DEFAULT 0,
    currency_code VARCHAR(3) NOT NULL DEFAULT 'XAF' REFERENCES currencies(code),
    approved_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    created_by UUID REFERENCES users(id),
    CONSTRAINT uq_purchase_orders_org_reference UNIQUE (organization_id, reference)
);
CREATE INDEX idx_purchase_orders_organization ON purchase_orders(organization_id);
CREATE INDEX idx_purchase_orders_supplier ON purchase_orders(supplier_id);

CREATE TABLE purchase_order_lines (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    purchase_order_id UUID NOT NULL REFERENCES purchase_orders(id) ON DELETE CASCADE,
    product_id UUID NOT NULL REFERENCES products(id),
    quantity DECIMAL(15, 3) NOT NULL,
    unit_price DECIMAL(15, 2) NOT NULL,
    tax_rate DECIMAL(5, 2) DEFAULT 0,
    tax_amount DECIMAL(15, 2) DEFAULT 0,
    total DECIMAL(15, 2) NOT NULL,
    received_quantity DECIMAL(15, 3) DEFAULT 0,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_po_lines_order ON purchase_order_lines(purchase_order_id);

CREATE TABLE goods_receipts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    purchase_order_id UUID REFERENCES purchase_orders(id),
    supplier_id UUID NOT NULL REFERENCES suppliers(id),
    reference VARCHAR(50) NOT NULL,
    receipt_date DATE NOT NULL DEFAULT CURRENT_DATE,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    created_by UUID REFERENCES users(id),
    CONSTRAINT uq_goods_receipts_org_reference UNIQUE (organization_id, reference)
);
CREATE INDEX idx_goods_receipts_organization ON goods_receipts(organization_id);

CREATE TABLE goods_receipt_lines (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    goods_receipt_id UUID NOT NULL REFERENCES goods_receipts(id) ON DELETE CASCADE,
    product_id UUID NOT NULL REFERENCES products(id),
    quantity_received DECIMAL(15, 3) NOT NULL,
    quantity_accepted DECIMAL(15, 3),
    unit_price DECIMAL(15, 2) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE supplier_invoices (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    supplier_id UUID NOT NULL REFERENCES suppliers(id),
    purchase_order_id UUID REFERENCES purchase_orders(id),
    reference VARCHAR(50) NOT NULL,
    amount DECIMAL(15, 2) NOT NULL,
    invoice_date DATE NOT NULL DEFAULT CURRENT_DATE,
    due_date DATE,
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING',
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    CONSTRAINT uq_supplier_invoices_org_reference UNIQUE (organization_id, reference)
);
CREATE INDEX idx_supplier_invoices_organization ON supplier_invoices(organization_id);

CREATE TABLE supplier_invoice_lines (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    supplier_invoice_id UUID NOT NULL REFERENCES supplier_invoices(id) ON DELETE CASCADE,
    description TEXT NOT NULL,
    quantity DECIMAL(10, 2) NOT NULL,
    unit_price DECIMAL(15, 2) NOT NULL,
    total DECIMAL(15, 2) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);


-- ============================================================

-- ============================================================================
-- 15. APP DJANGO: ACCOUNTING
-- ============================================================================

-- 15. APP DJANGO: ACCOUNTING
-- ============================================================

CREATE TABLE accounts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    code VARCHAR(20) NOT NULL,
    name VARCHAR(255) NOT NULL,
    type VARCHAR(30),   -- ASSET, LIABILITY, EQUITY, REVENUE, EXPENSE
    parent_id UUID REFERENCES accounts(id),
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(organization_id, code)
);
CREATE INDEX idx_accounts_organization ON accounts(organization_id);

-- Les FK comptables sont ajoutées après la création de `accounts` pour respecter l'ordre des dépendances.
-- Il s'agit de contraintes structurelles uniquement, sans logique métier.
CREATE TABLE journals (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    code VARCHAR(10) NOT NULL,
    name VARCHAR(100) NOT NULL,
    type VARCHAR(30),
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_journals_organization ON journals(organization_id);

CREATE TABLE journal_entries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    journal_id UUID NOT NULL REFERENCES journals(id),
    entry_number VARCHAR(50) NOT NULL,
    entry_date DATE NOT NULL,
    reference VARCHAR(100),
    description TEXT,
    is_reversed BOOLEAN DEFAULT FALSE,
    reversed_entry_id UUID REFERENCES journal_entries(id),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    created_by UUID REFERENCES users(id),
    CONSTRAINT uq_journal_entries_org_number UNIQUE (organization_id, entry_number)
);
CREATE INDEX idx_journal_entries_organization ON journal_entries(organization_id);

CREATE TABLE journal_entry_lines (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    journal_entry_id UUID NOT NULL REFERENCES journal_entries(id) ON DELETE CASCADE,
    account_id UUID NOT NULL REFERENCES accounts(id),
    debit DECIMAL(15, 2) DEFAULT 0,
    credit DECIMAL(15, 2) DEFAULT 0,
    product_id UUID REFERENCES products(id),
    customer_id UUID REFERENCES customers(id),
    supplier_id UUID REFERENCES suppliers(id),
    description TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_journal_entry_lines_entry ON journal_entry_lines(journal_entry_id);
CREATE INDEX idx_journal_entry_lines_account ON journal_entry_lines(account_id);

CREATE TABLE fiscal_years (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    name VARCHAR(100) NOT NULL,
    start_date DATE NOT NULL,
    end_date DATE NOT NULL,
    is_closed BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_fiscal_years_organization ON fiscal_years(organization_id);

-- ============================================================

-- ============================================================================
-- 16. APP DJANGO: INTEGRATIONS
-- ============================================================================

-- 16. APP DJANGO: INTEGRATIONS
-- ============================================================

CREATE TABLE integrations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    provider_code VARCHAR(100) NOT NULL,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(organization_id, provider_code)
);

CREATE TABLE credentials (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    integration_id UUID NOT NULL REFERENCES integrations(id) ON DELETE CASCADE,
    key_name VARCHAR(100) NOT NULL,
    encrypted_value TEXT NOT NULL,   -- jamais en clair, jamais loggé
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE webhook_endpoints (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    integration_id UUID NOT NULL REFERENCES integrations(id),
    target_url VARCHAR(500) NOT NULL,
    secret_encrypted TEXT,
    subscribed_events JSONB DEFAULT '[]',
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
CREATE INDEX idx_webhook_endpoints_organization ON webhook_endpoints(organization_id);

CREATE TABLE webhook_deliveries (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    webhook_endpoint_id UUID NOT NULL REFERENCES webhook_endpoints(id) ON DELETE CASCADE,
    event_type VARCHAR(150) NOT NULL,
    payload JSONB NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'PENDING',   -- PENDING, DELIVERED, FAILED, DEAD
    attempts INTEGER DEFAULT 0,
    response_code INTEGER,
    response_body TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    delivered_at TIMESTAMPTZ
);
CREATE INDEX idx_webhook_deliveries_endpoint ON webhook_deliveries(webhook_endpoint_id);


-- ============================================================

-- ============================================================================
-- 17. APP DJANGO: MESSAGING (V2+)
-- ============================================================================

-- 17. APP DJANGO: MESSAGING (V2+)
-- ============================================================

CREATE TABLE conversations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    type VARCHAR(20) NOT NULL,   -- DIRECT, GROUP, ORGANIZATION, CONTEXTUAL, SYSTEM
    context_type VARCHAR(50),    -- polymorphe, volontairement sans FK (section 18.10 du document conceptuel)
    context_id UUID,
    title VARCHAR(255),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    archived_at TIMESTAMPTZ
);
CREATE INDEX idx_conversations_organization ON conversations(organization_id);
CREATE INDEX idx_conversations_context ON conversations(context_type, context_id);

CREATE TABLE thread_members (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id),
    status VARCHAR(20) NOT NULL DEFAULT 'ACTIVE',   -- INVITED, ACTIVE, REMOVED
    joined_at TIMESTAMPTZ DEFAULT NOW(),
    removed_at TIMESTAMPTZ,
    UNIQUE(conversation_id, user_id)
);

CREATE TABLE messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    author_id UUID NOT NULL REFERENCES users(id),
    type VARCHAR(20) NOT NULL DEFAULT 'TEXT',   -- TEXT, SYSTEM, EVENT, FILE
    content TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    edited_at TIMESTAMPTZ,
    deleted_at TIMESTAMPTZ
);
CREATE INDEX idx_messages_conversation ON messages(conversation_id, created_at);

CREATE TABLE message_attachments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    message_id UUID NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    file_id UUID NOT NULL REFERENCES files(id),
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE message_mentions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    message_id UUID NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    mentioned_user_id UUID NOT NULL REFERENCES users(id),
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE message_reactions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    message_id UUID NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id),
    reaction VARCHAR(20) NOT NULL,   -- liste contrôlée côté application (anti-abus, section 18.7)
    created_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(message_id, user_id, reaction)
);

CREATE TABLE message_read_states (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id),
    last_read_message_id UUID REFERENCES messages(id),
    last_read_at TIMESTAMPTZ,
    UNIQUE(conversation_id, user_id)
);

CREATE TABLE message_edit_history (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    message_id UUID NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    previous_content TEXT NOT NULL,
    edited_at TIMESTAMPTZ DEFAULT NOW(),
    edited_by UUID REFERENCES users(id)
);


-- ============================================================
-- NOTES D'IMPLÉMENTATION DJANGO
-- ============================================================
-- Les payloads de paiement sont volontairement réduits à des métadonnées non sensibles ; Django effectue la sanitization avant persistance.
-- 1. Le SQL ne fait pas respecter la hiérarchie parent_id/root_id : Django le fait.
-- 2. Le SQL ne calcule pas propagate : Django le fait au moment de l'autorisation.
-- 3. Le SQL ne déduit pas le tenant d'un objet : Django le résout via Organization.root_id.
-- 4. Le SQL ne remplit pas automatiquement les organization_id des tables enfants :
--    les services Django doivent fournir explicitement le bon organization_id.
-- 5. Le SQL ne valide pas les statuts, enums, montants, quantités, transitions,
--    règles de délégation ou permissions : ces règles appartiennent au domaine Django.
-- 6. Le SQL ne met pas en œuvre RLS : l'isolation multi-tenant est contrôlée au niveau
--    applicatif par le service IAM et les requêtes Django autorisées.
-- 7. Le SQL ne déclenche pas le dispatch Outbox : Django crée l'Outbox dans la transaction
--    métier puis Huey traite les messages.
-- 8. Les colonnes calculées présentes dans l'ancien schéma sont maintenant des champs
--    persistés dont la valeur est produite et vérifiée par Django.
-- 9. Les migrations Django deviennent la source de vérité opérationnelle de la structure.
-- ============================================================

-- ============================================================================
-- 99. CONTRAINTES FK CROISÉES ENTRE APPS
-- ============================================================================
-- Ces ALTER TABLE sont purement structurels.
-- La logique métier reste entièrement dans Django.


ALTER TABLE files ADD CONSTRAINT fk_files_organization FOREIGN KEY (organization_id) REFERENCES organizations(id) ON DELETE CASCADE;

ALTER TABLE file_attachments ADD CONSTRAINT fk_file_attachments_organization FOREIGN KEY (organization_id) REFERENCES organizations(id) ON DELETE CASCADE;

ALTER TABLE audit_logs ADD CONSTRAINT fk_audit_logs_organization FOREIGN KEY (organization_id) REFERENCES organizations(id) ON DELETE CASCADE;

ALTER TABLE audit_logs ADD CONSTRAINT fk_audit_logs_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL;

ALTER TABLE security_events ADD CONSTRAINT fk_security_events_organization FOREIGN KEY (organization_id) REFERENCES organizations(id) ON DELETE SET NULL;

ALTER TABLE security_events ADD CONSTRAINT fk_security_events_user FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE SET NULL;

ALTER TABLE outbox_messages ADD CONSTRAINT fk_outbox_messages_organization FOREIGN KEY (organization_id) REFERENCES organizations(id) ON DELETE CASCADE;

ALTER TABLE sessions
    ADD CONSTRAINT fk_sessions_device FOREIGN KEY (device_id) REFERENCES devices(id);

ALTER TABLE organizations ADD CONSTRAINT fk_organizations_currency FOREIGN KEY (currency) REFERENCES currencies(code);

ALTER TABLE payments
    ADD CONSTRAINT fk_payments_expense FOREIGN KEY (expense_id) REFERENCES expenses(id);

ALTER TABLE users
ADD CONSTRAINT fk_users_avatar_file FOREIGN KEY (avatar_file_id) REFERENCES files (id) ON DELETE SET NULL;

ALTER TABLE expenses
ADD CONSTRAINT fk_expenses_receipt_file FOREIGN KEY (receipt_file_id) REFERENCES files (id) ON DELETE SET NULL;

ALTER TABLE products
    ADD CONSTRAINT fk_products_asset_account FOREIGN KEY (asset_account_id) REFERENCES accounts(id),
    ADD CONSTRAINT fk_products_expense_account FOREIGN KEY (expense_account_id) REFERENCES accounts(id),
    ADD CONSTRAINT fk_products_income_account FOREIGN KEY (income_account_id) REFERENCES accounts(id);

ALTER TABLE expense_categories
    ADD CONSTRAINT fk_expense_categories_account FOREIGN KEY (account_id) REFERENCES accounts(id);

ALTER TABLE invoice_sequences
    ADD CONSTRAINT fk_invoice_sequences_fiscal_year
    FOREIGN KEY (fiscal_year_id) REFERENCES fiscal_years(id) ON DELETE RESTRICT;

ALTER TABLE invoices
    ADD CONSTRAINT fk_invoices_fiscal_year
    FOREIGN KEY (fiscal_year_id) REFERENCES fiscal_years(id) ON DELETE RESTRICT,
    ADD CONSTRAINT fk_invoices_invoice_sequence
    FOREIGN KEY (invoice_sequence_id) REFERENCES invoice_sequences(id) ON DELETE RESTRICT;


-- ============================================================================
-- 100. MATRICE APP DJANGO → TABLES
-- ============================================================================
-- core          : currencies, files, file_attachments, audit_logs, security_events,
--                 outbox_messages, processed_messages
-- iam           : users, organizations, roles, permissions, role_permissions,
--                 memberships, role_assignments, sessions, devices, mfa_devices,
--                 password_reset_tokens
-- subscriptions : plans, plan_features, subscriptions, usage_metrics
-- catalog       : categories, units_of_measure, taxes, products, product_variants,
--                 product_units
-- crm           : customers, customer_contacts, customer_addresses, customer_activities
-- inventory     : warehouses, stock, stock_movements, stock_reservations,
--                 stock_transfers, inventory_counts, inventory_count_items
-- sales         : sales, sale_lines, sale_discounts, sale_returns, sale_return_lines
-- finance       : payment_providers, invoice_sequences, invoices, invoice_lines,
--                 payments, payment_transactions, payment_webhooks, refunds
-- cash          : cash_registers, cash_sessions, cash_movements, cash_reconciliations
-- expenses      : expense_categories, expenses, expense_approvals
-- notifications: notifications, notification_deliveries, notification_preferences
-- reporting    : report_exports
-- sync         : mobile_operations, sync_conflicts
-- procurement  : suppliers, purchase_orders, purchase_order_lines, goods_receipts,
--                 goods_receipt_lines, supplier_invoices, supplier_invoice_lines
-- accounting   : accounts, journals, journal_entries, journal_entry_lines, fiscal_years
-- integrations : integrations, credentials, webhook_endpoints, webhook_deliveries
-- messaging    : conversations, thread_members, messages, message_attachments,
--                 message_mentions, message_reactions, message_read_states,
--                 message_edit_history
-- ============================================================================

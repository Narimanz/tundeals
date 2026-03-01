-- ============================================================
-- TunisDeals — Schéma PostgreSQL
-- Prix historisés dès le jour 1 (l'avantage concurrentiel)
-- ============================================================

-- Extension pour UUID
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- ─────────────────────────────────────────
-- Sources (marchands scrapés)
-- ─────────────────────────────────────────
CREATE TABLE sources (
    id          SERIAL PRIMARY KEY,
    slug        VARCHAR(50) UNIQUE NOT NULL,   -- 'mytek', 'jumia', 'tunisianet'
    name        VARCHAR(100) NOT NULL,
    base_url    TEXT NOT NULL,
    logo_url    TEXT,
    active      BOOLEAN DEFAULT TRUE,
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

INSERT INTO sources (slug, name, base_url) VALUES
    ('mytek',       'Mytek',        'https://www.mytek.tn'),
    ('jumia',       'Jumia',        'https://www.jumia.com.tn'),
    ('tunisianet',  'Tunisianet',   'https://www.tunisianet.com.tn'),
    ('cifranet',    'Cifranet',     'https://www.cifranet.tn');

-- ─────────────────────────────────────────
-- Catégories
-- ─────────────────────────────────────────
CREATE TABLE categories (
    id          SERIAL PRIMARY KEY,
    slug        VARCHAR(100) UNIQUE NOT NULL,
    name        VARCHAR(100) NOT NULL,
    parent_id   INTEGER REFERENCES categories(id),
    icon        VARCHAR(10)   -- emoji ou nom d'icône
);

INSERT INTO categories (slug, name, icon) VALUES
    ('informatique',    'Informatique',         '💻'),
    ('smartphones',     'Smartphones',          '📱'),
    ('tv-hifi',         'TV & Hi-Fi',           '📺'),
    ('electromenager',  'Électroménager',       '🏠'),
    ('gaming',          'Gaming',               '🎮'),
    ('photo-video',     'Photo & Vidéo',        '📷'),
    ('accessoires',     'Accessoires',          '🔌');

-- ─────────────────────────────────────────
-- Produits (dédupliqués cross-sources)
-- ─────────────────────────────────────────
CREATE TABLE products (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name            TEXT NOT NULL,
    slug            VARCHAR(255) UNIQUE,
    brand           VARCHAR(100),
    model           VARCHAR(100),
    category_id     INTEGER REFERENCES categories(id),
    description     TEXT,
    image_url       TEXT,
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

-- ─────────────────────────────────────────
-- Listings (un produit sur une source)
-- ─────────────────────────────────────────
CREATE TABLE listings (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    product_id      UUID REFERENCES products(id),
    source_id       INTEGER REFERENCES sources(id),
    external_id     VARCHAR(255),          -- ID interne du marchand
    url             TEXT NOT NULL,
    title           TEXT NOT NULL,         -- titre exact tel que sur le site
    in_stock        BOOLEAN DEFAULT TRUE,
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    updated_at      TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(source_id, external_id)
);

-- ─────────────────────────────────────────
-- Historique de prix  ← LA VRAIE VALEUR
-- Chaque scrape insère une ligne ici
-- ─────────────────────────────────────────
CREATE TABLE price_history (
    id              BIGSERIAL PRIMARY KEY,
    listing_id      UUID REFERENCES listings(id) ON DELETE CASCADE,
    price           NUMERIC(10, 3) NOT NULL,    -- en TND, 3 décimales
    original_price  NUMERIC(10, 3),             -- prix barré affiché
    discount_pct    NUMERIC(5, 2),              -- % affiché par le marchand
    in_stock        BOOLEAN DEFAULT TRUE,
    scraped_at      TIMESTAMPTZ DEFAULT NOW()
);

-- Index temporel pour les requêtes d'historique
CREATE INDEX idx_price_history_listing_time
    ON price_history(listing_id, scraped_at DESC);

-- ─────────────────────────────────────────
-- Deals (vue calculée des meilleures affaires)
-- Mis à jour après chaque scrape
-- ─────────────────────────────────────────
CREATE TABLE deals (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    listing_id      UUID REFERENCES listings(id),
    current_price   NUMERIC(10, 3) NOT NULL,
    min_price_30d   NUMERIC(10, 3),    -- prix le plus bas sur 30j
    max_price_30d   NUMERIC(10, 3),    -- prix le plus haut sur 30j
    avg_price_30d   NUMERIC(10, 3),    -- prix moyen sur 30j
    real_discount   NUMERIC(5, 2),     -- vraie réduction vs moyenne 30j
    deal_score      NUMERIC(5, 2),     -- notre score 0-100
    is_featured     BOOLEAN DEFAULT FALSE,
    detected_at     TIMESTAMPTZ DEFAULT NOW(),
    expires_at      TIMESTAMPTZ,
    active          BOOLEAN DEFAULT TRUE,
    updated_at      TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX idx_deals_score ON deals(deal_score DESC) WHERE active = TRUE;

-- ─────────────────────────────────────────
-- Utilisateurs
-- ─────────────────────────────────────────
CREATE TABLE users (
    id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    email       VARCHAR(255) UNIQUE NOT NULL,
    username    VARCHAR(50) UNIQUE,
    password_hash TEXT,
    is_active   BOOLEAN DEFAULT TRUE,
    is_admin    BOOLEAN DEFAULT FALSE,
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

-- ─────────────────────────────────────────
-- Alertes prix (notifications utilisateurs)
-- ─────────────────────────────────────────
CREATE TABLE price_alerts (
    id              UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id         UUID REFERENCES users(id),
    product_id      UUID REFERENCES products(id),
    category_id     INTEGER REFERENCES categories(id),
    keyword         VARCHAR(255),          -- recherche libre
    target_price    NUMERIC(10, 3),        -- notifier si prix < X TND
    channel         VARCHAR(20) DEFAULT 'email',  -- 'email' | 'whatsapp'
    active          BOOLEAN DEFAULT TRUE,
    created_at      TIMESTAMPTZ DEFAULT NOW(),
    last_notified   TIMESTAMPTZ
);

-- ─────────────────────────────────────────
-- Deals soumis par la communauté
-- ─────────────────────────────────────────
CREATE TABLE community_deals (
    id          UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    user_id     UUID REFERENCES users(id),
    title       TEXT NOT NULL,
    description TEXT,
    url         TEXT NOT NULL,
    source_name VARCHAR(100),
    price       NUMERIC(10, 3),
    image_url   TEXT,
    category_id INTEGER REFERENCES categories(id),
    votes_up    INTEGER DEFAULT 0,
    votes_down  INTEGER DEFAULT 0,
    status      VARCHAR(20) DEFAULT 'pending',  -- pending | approved | rejected
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

-- ─────────────────────────────────────────
-- Fonction utilitaire : calcul du deal score
-- Appelée après chaque mise à jour de prix
-- ─────────────────────────────────────────
CREATE OR REPLACE FUNCTION calculate_deal_score(
    p_current_price     NUMERIC,
    p_avg_price_30d     NUMERIC,
    p_min_price_30d     NUMERIC,
    p_in_stock          BOOLEAN
) RETURNS NUMERIC AS $$
DECLARE
    v_score         NUMERIC := 0;
    v_real_discount NUMERIC;
BEGIN
    -- Pas de score si rupture de stock
    IF NOT p_in_stock THEN RETURN 0; END IF;
    -- Pas assez de données historiques
    IF p_avg_price_30d IS NULL OR p_avg_price_30d = 0 THEN RETURN 50; END IF;

    -- Vraie réduction vs moyenne 30j (0-60 points)
    v_real_discount := (p_avg_price_30d - p_current_price) / p_avg_price_30d * 100;
    v_score := GREATEST(0, LEAST(60, v_real_discount * 2));

    -- Bonus si proche du plus bas historique (0-40 points)
    IF p_min_price_30d IS NOT NULL AND p_min_price_30d > 0 THEN
        IF p_current_price <= p_min_price_30d * 1.02 THEN
            v_score := v_score + 40;  -- dans les 2% du plus bas → max bonus
        ELSIF p_current_price <= p_min_price_30d * 1.10 THEN
            v_score := v_score + 20;
        END IF;
    END IF;

    RETURN LEAST(100, ROUND(v_score, 2));
END;
$$ LANGUAGE plpgsql;

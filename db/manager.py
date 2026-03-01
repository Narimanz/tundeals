"""
TunisDeals — Gestionnaire de base de données
Sauvegarde les produits scrapés et met à jour l'historique des prix
"""

import logging
import os
from contextlib import asynccontextmanager
from typing import Optional
from uuid import UUID

import asyncpg

from scraper.base import ScrapedProduct

logger = logging.getLogger(__name__)

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql://tunisdeals:tunisdeals@localhost:5432/tunisdeals"
)


class DatabaseManager:
    def __init__(self, dsn: str = DATABASE_URL):
        self.dsn = dsn
        self.pool: Optional[asyncpg.Pool] = None

    async def connect(self):
        self.pool = await asyncpg.create_pool(self.dsn, min_size=2, max_size=10)
        logger.info("✅ Pool de connexions PostgreSQL créé")

    async def disconnect(self):
        if self.pool:
            await self.pool.close()

    @asynccontextmanager
    async def transaction(self):
        async with self.pool.acquire() as conn:
            async with conn.transaction():
                yield conn

    async def get_source_id(self, slug: str) -> Optional[int]:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow("SELECT id FROM sources WHERE slug = $1", slug)
            return row["id"] if row else None

    async def upsert_listing(
        self,
        conn,
        source_id: int,
        product: ScrapedProduct
    ) -> UUID:
        """
        Crée ou met à jour un listing (produit sur un site marchand).
        Retourne l'UUID du listing.
        """
        row = await conn.fetchrow("""
            INSERT INTO listings (source_id, external_id, url, title, in_stock)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT (source_id, external_id) DO UPDATE SET
                url       = EXCLUDED.url,
                title     = EXCLUDED.title,
                in_stock  = EXCLUDED.in_stock,
                updated_at = NOW()
            RETURNING id
        """, source_id, product.external_id, product.url, product.title, product.in_stock)
        return row["id"]

    async def insert_price(
        self,
        conn,
        listing_id: UUID,
        product: ScrapedProduct
    ):
        """Insère une entrée dans l'historique des prix."""
        await conn.execute("""
            INSERT INTO price_history
                (listing_id, price, original_price, discount_pct, in_stock)
            VALUES ($1, $2, $3, $4, $5)
        """,
            listing_id,
            product.price,
            product.original_price,
            product.discount_pct,
            product.in_stock
        )

    async def update_deal(self, conn, listing_id: UUID, current_price: float):
        """
        Recalcule les stats 30j et le deal score pour un listing.
        Appelé après chaque insertion de prix.
        """
        stats = await conn.fetchrow("""
            SELECT
                MIN(price)  AS min_price_30d,
                MAX(price)  AS max_price_30d,
                AVG(price)  AS avg_price_30d,
                COUNT(*)    AS data_points
            FROM price_history
            WHERE listing_id = $1
              AND scraped_at > NOW() - INTERVAL '30 days'
        """, listing_id)

        if not stats or stats["data_points"] < 2:
            return  # Pas assez de données pour calculer un score

        deal_score = await conn.fetchval("""
            SELECT calculate_deal_score($1, $2, $3, TRUE)
        """, current_price, stats["avg_price_30d"], stats["min_price_30d"])

        real_discount = None
        if stats["avg_price_30d"] and stats["avg_price_30d"] > 0:
            real_discount = round(
                (float(stats["avg_price_30d"]) - current_price) / float(stats["avg_price_30d"]) * 100,
                2
            )

        await conn.execute("""
            INSERT INTO deals
                (listing_id, current_price, min_price_30d, max_price_30d,
                 avg_price_30d, real_discount, deal_score, active)
            VALUES ($1, $2, $3, $4, $5, $6, $7, TRUE)
            ON CONFLICT (listing_id) DO UPDATE SET
                current_price = EXCLUDED.current_price,
                min_price_30d = EXCLUDED.min_price_30d,
                max_price_30d = EXCLUDED.max_price_30d,
                avg_price_30d = EXCLUDED.avg_price_30d,
                real_discount = EXCLUDED.real_discount,
                deal_score    = EXCLUDED.deal_score,
                updated_at    = NOW()
        """,
            listing_id,
            current_price,
            stats["min_price_30d"],
            stats["max_price_30d"],
            stats["avg_price_30d"],
            real_discount,
            deal_score
        )

    async def save_products(
        self,
        source_slug: str,
        products: list[ScrapedProduct]
    ) -> dict:
        """
        Sauvegarde une liste de produits scrapés.
        Retourne des stats (nouveaux, mis à jour, erreurs).
        """
        source_id = await self.get_source_id(source_slug)
        if not source_id:
            raise ValueError(f"Source inconnue: {source_slug}")

        stats = {"saved": 0, "errors": 0, "deals_updated": 0}

        for product in products:
            try:
                async with self.transaction() as conn:
                    listing_id = await self.upsert_listing(conn, source_id, product)
                    await self.insert_price(conn, listing_id, product)
                    await self.update_deal(conn, listing_id, product.price)
                    stats["saved"] += 1
                    stats["deals_updated"] += 1
            except Exception as e:
                logger.error(f"Erreur sauvegarde {product.external_id}: {e}")
                stats["errors"] += 1

        logger.info(
            f"[{source_slug}] Sauvegardé: {stats['saved']} | "
            f"Erreurs: {stats['errors']} | "
            f"Deals calculés: {stats['deals_updated']}"
        )
        return stats

    async def get_top_deals(self, limit: int = 20, min_score: float = 60):
        """Récupère les meilleurs deals du moment."""
        async with self.pool.acquire() as conn:
            return await conn.fetch("""
                SELECT
                    d.deal_score,
                    d.current_price,
                    d.avg_price_30d,
                    d.real_discount,
                    l.title,
                    l.url,
                    s.name AS source_name,
                    c.name AS category_name
                FROM deals d
                JOIN listings l  ON l.id = d.listing_id
                JOIN sources s   ON s.id = l.source_id
                LEFT JOIN products p  ON p.id = l.product_id
                LEFT JOIN categories c ON c.id = p.category_id
                WHERE d.active = TRUE
                  AND d.deal_score >= $2
                ORDER BY d.deal_score DESC
                LIMIT $1
            """, limit, min_score)

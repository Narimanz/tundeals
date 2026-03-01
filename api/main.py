"""
TunisDeals — API FastAPI
Endpoints pour le frontend et les alertes
"""

from contextlib import asynccontextmanager
from typing import Optional
import os

from fastapi import FastAPI, Query, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from db.manager import DatabaseManager

db = DatabaseManager()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.connect()
    yield
    await db.disconnect()


app = FastAPI(
    title="TunisDeals API",
    description="API du dénicheur de deals tunisien",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", os.getenv("FRONTEND_URL", "*")],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ─────────────────────────────────────────
# Schémas de réponse
# ─────────────────────────────────────────

class DealResponse(BaseModel):
    deal_score: float
    current_price: float
    avg_price_30d: Optional[float]
    real_discount: Optional[float]
    title: str
    url: str
    source_name: str
    category_name: Optional[str]


class PriceHistoryPoint(BaseModel):
    price: float
    scraped_at: str


# ─────────────────────────────────────────
# Endpoints
# ─────────────────────────────────────────

@app.get("/health")
async def health():
    return {"status": "ok", "service": "TunisDeals API"}


@app.get("/deals", response_model=list[DealResponse])
async def get_deals(
    limit: int = Query(20, ge=1, le=100),
    min_score: float = Query(60, ge=0, le=100),
    category: Optional[str] = None,
    source: Optional[str] = None,
    max_price: Optional[float] = None,
):
    """
    Liste les meilleurs deals du moment, triés par score.
    """
    async with db.pool.acquire() as conn:
        query = """
            SELECT
                d.deal_score,
                d.current_price,
                d.avg_price_30d,
                d.real_discount,
                l.title,
                l.url,
                s.name    AS source_name,
                s.slug    AS source_slug,
                c.name    AS category_name,
                c.slug    AS category_slug
            FROM deals d
            JOIN listings l  ON l.id = d.listing_id
            JOIN sources s   ON s.id = l.source_id
            LEFT JOIN products p   ON p.id = l.product_id
            LEFT JOIN categories c ON c.id = p.category_id
            WHERE d.active = TRUE
              AND d.deal_score >= $1
        """
        params = [min_score]
        idx = 2

        if category:
            query += f" AND c.slug = ${idx}"
            params.append(category)
            idx += 1

        if source:
            query += f" AND s.slug = ${idx}"
            params.append(source)
            idx += 1

        if max_price:
            query += f" AND d.current_price <= ${idx}"
            params.append(max_price)
            idx += 1

        query += f" ORDER BY d.deal_score DESC LIMIT ${idx}"
        params.append(limit)

        rows = await conn.fetch(query, *params)
        return [DealResponse(**dict(r)) for r in rows]


@app.get("/deals/{listing_id}/history", response_model=list[PriceHistoryPoint])
async def get_price_history(
    listing_id: str,
    days: int = Query(30, ge=1, le=365),
):
    """
    Historique des prix d'un listing sur N jours.
    C'est ce qui permet d'afficher le graphique de prix.
    """
    async with db.pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT price, scraped_at::text
            FROM price_history
            WHERE listing_id = $1
              AND scraped_at > NOW() - ($2 || ' days')::INTERVAL
            ORDER BY scraped_at ASC
        """, listing_id, str(days))

        if not rows:
            raise HTTPException(404, "Listing non trouvé ou pas d'historique")

        return [PriceHistoryPoint(price=r["price"], scraped_at=r["scraped_at"]) for r in rows]


@app.get("/categories")
async def get_categories():
    async with db.pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT id, slug, name, icon FROM categories ORDER BY name"
        )
        return [dict(r) for r in rows]


@app.get("/sources")
async def get_sources():
    async with db.pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT id, slug, name, base_url, logo_url FROM sources WHERE active = TRUE"
        )
        return [dict(r) for r in rows]


@app.get("/stats")
async def get_stats():
    """Stats globales pour la page d'accueil."""
    async with db.pool.acquire() as conn:
        stats = await conn.fetchrow("""
            SELECT
                (SELECT COUNT(*) FROM listings)                          AS total_listings,
                (SELECT COUNT(*) FROM deals WHERE active = TRUE)         AS active_deals,
                (SELECT COUNT(*) FROM deals WHERE deal_score >= 70
                   AND active = TRUE)                                    AS hot_deals,
                (SELECT COUNT(*) FROM price_history
                   WHERE scraped_at > NOW() - INTERVAL '24 hours')       AS prices_last_24h
        """)
        return dict(stats)

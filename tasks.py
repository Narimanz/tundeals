"""
TunisDeals — Tâches Celery
Scraping planifié toutes les heures par source
"""

import asyncio
import logging
import os

from celery import Celery
from celery.schedules import crontab

from scraper.mytek import MytekScraper
from db.manager import DatabaseManager

logger = logging.getLogger(__name__)

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")

app = Celery("tunisdeals", broker=REDIS_URL, backend=REDIS_URL)

app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="Africa/Tunis",
    enable_utc=True,
    # Planification automatique
    beat_schedule={
        # Mytek toutes les heures
        "scrape-mytek-hourly": {
            "task": "tasks.scrape_mytek",
            "schedule": crontab(minute=0),   # chaque heure pile
        },
        # Autres sources (à activer quand les scrapers sont prêts)
        # "scrape-jumia-hourly": {
        #     "task": "tasks.scrape_jumia",
        #     "schedule": crontab(minute=15),
        # },
    },
    task_routes={
        "tasks.scrape_*": {"queue": "scraping"},
    },
)


def run_async(coro):
    """Helper pour exécuter du code async dans Celery (sync)."""
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


@app.task(
    name="tasks.scrape_mytek",
    bind=True,
    max_retries=2,
    default_retry_delay=300,  # 5 min avant retry
)
def scrape_mytek(self, categories: list[str] = None, max_pages: int = 10):
    """
    Scrape Mytek et sauvegarde les produits en base.
    categories : liste de slugs à scraper (None = toutes)
    """
    logger.info("🚀 Démarrage scraping Mytek")

    async def _run():
        # Sélectionner les catégories
        cats = MytekScraper.CATEGORIES
        if categories:
            cats = {k: v for k, v in cats.items() if k in categories}

        scraper = MytekScraper(headless=True)
        products = await scraper.scrape_all(cats, max_pages=max_pages)

        db = DatabaseManager()
        await db.connect()
        try:
            stats = await db.save_products("mytek", products)
            return stats
        finally:
            await db.disconnect()

    try:
        stats = run_async(_run())
        logger.info(f"✅ Mytek terminé: {stats}")
        return stats
    except Exception as exc:
        logger.error(f"❌ Erreur scraping Mytek: {exc}")
        raise self.retry(exc=exc)


@app.task(name="tasks.get_top_deals")
def get_top_deals(limit: int = 20):
    """Récupère les meilleurs deals (pour debug/monitoring)."""
    async def _run():
        db = DatabaseManager()
        await db.connect()
        try:
            deals = await db.get_top_deals(limit=limit)
            return [dict(d) for d in deals]
        finally:
            await db.disconnect()

    return run_async(_run())

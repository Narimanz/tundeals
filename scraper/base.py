"""
TunisDeals — Scraper de base
Classe abstraite dont héritent tous les scrapers de marchands
"""

import asyncio
import logging
import random
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from playwright.async_api import async_playwright, Browser, Page

logger = logging.getLogger(__name__)


@dataclass
class ScrapedProduct:
    """Produit tel que récupéré sur le site marchand."""
    external_id: str          # ID unique sur ce site
    url: str
    title: str
    price: float              # prix actuel en TND
    original_price: Optional[float] = None   # prix barré
    discount_pct: Optional[float] = None     # % affiché
    brand: Optional[str] = None
    category_slug: Optional[str] = None
    image_url: Optional[str] = None
    in_stock: bool = True
    scraped_at: datetime = field(default_factory=datetime.utcnow)

    @property
    def real_discount_pct(self) -> Optional[float]:
        """Calcule le vrai pourcentage de réduction (pas celui affiché)."""
        if self.original_price and self.original_price > 0 and self.price:
            return round((self.original_price - self.price) / self.original_price * 100, 1)
        return None


class BaseScraper(ABC):
    """
    Classe de base pour tous les scrapers TunisDeals.
    Gère le navigateur, les délais aléatoires, les retries.
    """

    SOURCE_SLUG: str = ""     # À définir dans chaque sous-classe
    BASE_URL: str = ""

    # Délais aléatoires pour paraître humain (en secondes)
    MIN_DELAY: float = 1.5
    MAX_DELAY: float = 4.0

    # User agents pour rotation
    USER_AGENTS = [
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    ]

    def __init__(self, headless: bool = True, max_retries: int = 3):
        self.headless = headless
        self.max_retries = max_retries
        self.browser: Optional[Browser] = None
        self._products: list[ScrapedProduct] = []

    async def __aenter__(self):
        playwright = await async_playwright().start()
        self.browser = await playwright.chromium.launch(
            headless=self.headless,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
            ]
        )
        return self

    async def __aexit__(self, *args):
        if self.browser:
            await self.browser.close()

    async def new_page(self) -> Page:
        """Crée une nouvelle page avec un user-agent aléatoire."""
        context = await self.browser.new_context(
            user_agent=random.choice(self.USER_AGENTS),
            viewport={"width": 1366, "height": 768},
            locale="fr-TN",
        )
        page = await context.new_page()

        # Masquer les traces d'automatisation
        await page.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
            Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3] });
        """)
        return page

    async def random_delay(self, extra: float = 0):
        """Délai aléatoire humain entre les requêtes."""
        delay = random.uniform(self.MIN_DELAY, self.MAX_DELAY) + extra
        await asyncio.sleep(delay)

    async def fetch_with_retry(self, page: Page, url: str) -> bool:
        """Charge une URL avec gestion des retries."""
        for attempt in range(self.max_retries):
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=30000)
                await self.random_delay()
                return True
            except Exception as e:
                logger.warning(f"Tentative {attempt + 1}/{self.max_retries} échouée pour {url}: {e}")
                if attempt < self.max_retries - 1:
                    await asyncio.sleep(5 * (attempt + 1))
        return False

    @abstractmethod
    async def scrape_category(self, category_url: str, max_pages: int = 5) -> list[ScrapedProduct]:
        """Scrape une catégorie entière (pagination incluse)."""
        ...

    @abstractmethod
    async def scrape_product(self, url: str) -> Optional[ScrapedProduct]:
        """Scrape un produit spécifique."""
        ...

    async def scrape_all(self, categories: dict[str, str], max_pages: int = 5) -> list[ScrapedProduct]:
        """
        Lance le scraping de toutes les catégories.
        categories : {slug_catégorie: url}
        """
        all_products = []
        async with self:
            for cat_slug, cat_url in categories.items():
                logger.info(f"[{self.SOURCE_SLUG}] Scraping catégorie : {cat_slug}")
                try:
                    products = await self.scrape_category(cat_url, max_pages)
                    for p in products:
                        p.category_slug = cat_slug
                    all_products.extend(products)
                    logger.info(f"[{self.SOURCE_SLUG}] {len(products)} produits trouvés dans {cat_slug}")
                except Exception as e:
                    logger.error(f"[{self.SOURCE_SLUG}] Erreur catégorie {cat_slug}: {e}")
                await self.random_delay(extra=2)

        logger.info(f"[{self.SOURCE_SLUG}] Total : {len(all_products)} produits scrapés")
        return all_products

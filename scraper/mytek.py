"""
TunisDeals — Scraper Mytek
mytek.tn est le site le plus structuré du marché tunisien,
idéal pour commencer.
"""

import asyncio
import logging
import re
from typing import Optional

from playwright.async_api import Page

from .base import BaseScraper, ScrapedProduct

logger = logging.getLogger(__name__)


class MytekScraper(BaseScraper):
    SOURCE_SLUG = "mytek"
    BASE_URL = "https://www.mytek.tn"

    # Catégories à scraper avec leurs URLs (vérifiées depuis la navigation Mytek)
    CATEGORIES = {
        "ordinateurs":       "https://www.mytek.tn/informatique/ordinateurs-portables.html",
        "pc-portable":       "https://www.mytek.tn/informatique/ordinateurs-portables/pc-portable.html",
        "pc-gamer":          "https://www.mytek.tn/informatique/ordinateurs-portables/pc-gamer.html",
        "smartphones":       "https://www.mytek.tn/telephonie-tunisie/smartphone-mobile-tunisie.html",
        "iphone":            "https://www.mytek.tn/telephonie-tunisie/smartphone-mobile-tunisie/iphone.html",
        "tablettes":         "https://www.mytek.tn/informatique/tablettes-tactiles/tablettes-android.html",
        "ipad":              "https://www.mytek.tn/informatique/tablettes-tactiles/ipad.html",
        "tv":                "https://www.mytek.tn/image-son/televiseurs.html",
        "tv-led":            "https://www.mytek.tn/image-son/televiseurs/tv-led.html",
        "console-jeux":      "https://www.mytek.tn/gaming/console-de-jeux.html",
        "ps5":               "https://www.mytek.tn/gaming/console-de-jeux/playstation/ps5.html",
        "gaming-pc":         "https://www.mytek.tn/gaming/gaming-pc.html",
        "ecran":             "https://www.mytek.tn/informatique/ordinateur-de-bureau/ecran.html",
        "imprimantes":       "https://www.mytek.tn/impression/imprimantes.html",
        "disque-dur":        "https://www.mytek.tn/informatique/stockage/disque-dur.html",
        "disque-ssd":        "https://www.mytek.tn/informatique/stockage/disque-dur-ssd.html",
        "cle-usb":           "https://www.mytek.tn/informatique/stockage/cle-usb.html",
        "carte-memoire":     "https://www.mytek.tn/informatique/stockage/carte-memoire.html",
        "composants":        "https://www.mytek.tn/informatique/composants-informatique.html",
        "carte-graphique":   "https://www.mytek.tn/informatique/composants-informatique/carte-graphique.html",
        "processeur":        "https://www.mytek.tn/informatique/composants-informatique/processeur.html",
        "clavier-souris":    "https://www.mytek.tn/informatique/peripheriques-accessoires/clavier-souris.html",
        "webcam":            "https://www.mytek.tn/informatique/peripheriques-accessoires/webcam.html",
        "casque":            "https://www.mytek.tn/image-son/son-numerique/casque-kit.html",
        "ecouteurs":         "https://www.mytek.tn/image-son/son-numerique/ecouteurs.html",
        "haut-parleur":      "https://www.mytek.tn/image-son/son-numerique/haut-parleur.html",
        "montre-connectee":  "https://www.mytek.tn/telephonie-tunisie/smartwatch/montre-connectee.html",
        "bracelet-connecte": "https://www.mytek.tn/telephonie-tunisie/smartwatch/bracelet-connectee.html",
        "appareil-photo":    "https://www.mytek.tn/image-son/photos-camescopes/appareil-photo.html",
        "onduleurs":         "https://www.mytek.tn/reseaux-securite/onduleurs.html",
        "routeur":           "https://www.mytek.tn/reseaux-securite/reseaux/routeur.html",
    }

    def _parse_price(self, price_str: str) -> Optional[float]:
        """Convertit '1 299,000 TND' → 1299.0"""
        if not price_str:
            return None
        # Supprime tout sauf chiffres, virgule, point
        cleaned = re.sub(r"[^\d,.]", "", price_str.strip())
        # Mytek utilise la virgule comme séparateur décimal
        cleaned = cleaned.replace(",", ".")
        # Si plusieurs points, garder seulement le dernier
        parts = cleaned.split(".")
        if len(parts) > 2:
            cleaned = "".join(parts[:-1]) + "." + parts[-1]
        try:
            return float(cleaned)
        except ValueError:
            logger.warning(f"Impossible de parser le prix: '{price_str}'")
            return None

    def _extract_external_id(self, url: str) -> str:
        """Extrait l'ID produit depuis l'URL Mytek."""
        # ex: /samsung-galaxy-a54-8-256-go-1234.html → 1234
        match = re.search(r"-(\d+)\.html$", url)
        return match.group(1) if match else url.split("/")[-1]

    async def scrape_product_card(self, card) -> Optional[ScrapedProduct]:
        """Parse une carte produit dans la liste."""
        try:
            # ID produit depuis data-product-id
            external_id = await card.get_attribute("data-product-id")
            if not external_id:
                return None

            # URL et titre via .product-item-link
            link_el = await card.query_selector("a.product-item-link")
            if not link_el:
                return None
            url = await link_el.get_attribute("href")
            title = (await link_el.inner_text()).strip()
            if not url or not title:
                return None

            # Prix actuel via .final-price
            price_el = await card.query_selector(".final-price")
            if not price_el:
                return None
            price = self._parse_price(await price_el.inner_text())
            if not price:
                return None

            # Prix barré (ancien prix)
            original_price = None
            old_price_el = await card.query_selector(".old-price, .regular-price, del")
            if old_price_el:
                original_price = self._parse_price(await old_price_el.inner_text())

            # Pourcentage de réduction affiché
            discount_pct = None
            discount_el = await card.query_selector(".percent-tag, .discount-percent, .badge-danger")
            if discount_el:
                discount_text = await discount_el.inner_text()
                match = re.search(r"(\d+)", discount_text)
                if match:
                    discount_pct = float(match.group(1))

            # Image
            img_el = await card.query_selector("img")
            image_url = None
            if img_el:
                image_url = await img_el.get_attribute("src") or await img_el.get_attribute("data-src")

            # Stock
            in_stock = True
            stock_el = await card.query_selector(".out-of-stock, .unavailable, .rupture")
            if stock_el:
                in_stock = False

            brand = title.split()[0] if title else None

            return ScrapedProduct(
                external_id=external_id,
                url=url,
                title=title,
                price=price,
                original_price=original_price,
                discount_pct=discount_pct,
                brand=brand,
                image_url=image_url,
                in_stock=in_stock,
            )

        except Exception as e:
            logger.debug(f"Erreur parsing carte produit: {e}")
            return None

    async def scrape_category(self, category_url: str, max_pages: int = 5) -> list[ScrapedProduct]:
        """Scrape une catégorie Mytek avec pagination."""
        products = []
        page = await self.new_page()

        try:
            for page_num in range(1, max_pages + 1):
                # Construire l'URL paginée
                url = category_url if page_num == 1 else f"{category_url}?p={page_num}"
                logger.info(f"[Mytek] Page {page_num}: {url}")

                success = await self.fetch_with_retry(page, url)
                if not success:
                    logger.error(f"[Mytek] Impossible de charger: {url}")
                    break

                # Attendre le chargement JS complet
                await page.wait_for_load_state("networkidle")
                await asyncio.sleep(2)

                # Attendre que les produits chargent
                try:
                    await page.wait_for_selector(".product-container", timeout=15000)
                except Exception:
                    logger.warning(f"[Mytek] Aucun produit trouvé page {page_num}")
                    break

                # Scroll pour charger les images lazy
                await page.evaluate("window.scrollTo(0, document.body.scrollHeight / 2)")
                await self.random_delay()

                # Parser toutes les cartes produit
                cards = await page.query_selector_all(".product-container")
                logger.info(f"[Mytek] {len(cards)} cartes trouvées page {page_num}")

                page_products = []
                for card in cards:
                    product = await self.scrape_product_card(card)
                    if product:
                        page_products.append(product)

                products.extend(page_products)
                logger.info(f"[Mytek] {len(page_products)} produits parsés page {page_num}")

                # Vérifier s'il y a une page suivante
                next_btn = await page.query_selector(
                    "a.page-link[aria-label='Next'], li.page-item:last-child a, .pagination .next"
                )
                if not next_btn:
                    logger.info(f"[Mytek] Dernière page atteinte ({page_num})")
                    break

                await self.random_delay()

        finally:
            await page.close()

        return products

    async def scrape_product(self, url: str) -> Optional[ScrapedProduct]:
        """Scrape la page détail d'un produit Mytek."""
        page = await self.new_page()
        try:
            success = await self.fetch_with_retry(page, url)
            if not success:
                return None

            await page.wait_for_selector(".product-info-main", timeout=10000)

            # Titre
            title_el = await page.query_selector("h1.page-title span")
            title = (await title_el.inner_text()).strip() if title_el else ""

            # Prix
            price_el = await page.query_selector(".product-info-price .price")
            if not price_el:
                return None
            price = self._parse_price(await price_el.inner_text())
            if not price:
                return None

            # Prix original
            old_price_el = await page.query_selector(".old-price .price")
            original_price = None
            if old_price_el:
                original_price = self._parse_price(await old_price_el.inner_text())

            # Image principale
            img_el = await page.query_selector(".gallery-placeholder img.gallery-placeholder__image")
            image_url = None
            if img_el:
                image_url = await img_el.get_attribute("src")

            # Stock
            in_stock = True
            out_el = await page.query_selector(".stock.unavailable, .out-of-stock")
            if out_el:
                in_stock = False

            return ScrapedProduct(
                external_id=self._extract_external_id(url),
                url=url,
                title=title,
                price=price,
                original_price=original_price,
                brand=title.split()[0] if title else None,
                image_url=image_url,
                in_stock=in_stock,
            )
        finally:
            await page.close()


# ─────────────────────────────────────────
# Test rapide en standalone
# ─────────────────────────────────────────
if __name__ == "__main__":
    import asyncio

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )

    async def test():
        scraper = MytekScraper(headless=True)
        # Test sur une seule catégorie, 2 pages max
        products = await scraper.scrape_all(
            {"smartphones": MytekScraper.CATEGORIES["smartphones"]},
            max_pages=2
        )
        print(f"\n✅ {len(products)} produits scrapés\n")
        for p in products[:5]:
            discount = f"-{p.real_discount_pct}%" if p.real_discount_pct else ""
            stock = "✓" if p.in_stock else "✗"
            print(f"  [{stock}] {p.title[:60]:<60} {p.price:>10.3f} TND {discount}")

    asyncio.run(test())

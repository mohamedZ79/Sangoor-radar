#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
 scraper.py — Scraper des promotions Sangour.tn
================================================================================
Parcourt TOUTES les catégories WooCommerce du site https://sangour.tn,
gère la pagination de chaque catégorie, et n'extrait QUE les produits en
promotion (balises <del> ancien prix + <ins> prix remisé).

Pour chaque produit :
    Remise (%) = (Ancien Prix - Nouveau Prix) / Ancien Prix * 100

Résultat : data/products.json  (cache local lu par le tableau de bord web)

--------------------------------------------------------------------------------
 POURQUOI PLAYWRIGHT ?
--------------------------------------------------------------------------------
sangour.tn est protégé par Cloudflare (challenge JavaScript). Les requêtes
HTTP simples (requests/httpx/aiohttp) reçoivent un HTTP 403. Le scraper
utilise donc Playwright (vrai navigateur Chromium) :

  * --fast  : plusieurs pages de navigateur en parallèle (concurrence
              asynchrone) — rapide, mais plus de risque de déclencher
              le challenge Cloudflare.
  * défaut  : une seule page, délais aléatoires entre requêtes, reprise
              automatique après un challenge — lent mais furtif.

Le script est INCRÉMENTAL : les catégories déjà scrapées sont mémorisées
dans data/state.json ; en cas d'interruption (blocage Cloudflare, coupure),
il suffit de relancer le script pour reprendre là où il s'était arrêté.

--------------------------------------------------------------------------------
 USAGE
--------------------------------------------------------------------------------
    pip install playwright beautifulsoup4
    python -m playwright install chromium

    python scraper.py              # scan complet (mode furtif, 1 page)
    python scraper.py --fast       # scan rapide (4 pages en parallèle)
    python scraper.py --workers 6  # concurrence personnalisée
    python scraper.py --resume     # reprendre un scan interrompu
    python scraper.py --headed     # navigateur visible (debug / challenge manuel)
    python scraper.py --delay 3 6  # délai min/max (s) entre requêtes

--------------------------------------------------------------------------------
 AUTOMATISATION (Cron) — exemple : scan quotidien à 6h00
--------------------------------------------------------------------------------
    0 6 * * *  cd /chemin/vers/sangour-promos && /usr/bin/python3 scraper.py --resume >> data/scraper.log 2>&1
================================================================================
"""

import argparse
import asyncio
import json
import random
import re
import sys
import unicodedata
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup
from playwright.async_api import async_playwright

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
BASE_URL = "https://sangour.tn"
DATA_DIR = Path(__file__).parent / "data"
PRODUCTS_FILE = DATA_DIR / "products.json"   # cache lu par le tableau de bord
STATE_FILE = DATA_DIR / "state.json"         # reprise incrémentale
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
TZ_TUNIS = timezone(timedelta(hours=1))  # Africa/Tunis (pas de DST)

# ---------------------------------------------------------------------------
# Utilitaires
# ---------------------------------------------------------------------------

def parse_price(text: str):
    """Convertit '485.000 TND' / '1 234,500 DT' en float (dinars tunisiens).

    Format Sangour : le point est le séparateur décimal (ex: 19.280 = 19,280 DT).
    """
    if not text:
        return None
    t = re.sub(r"(?i)tnd|dt|د\.ت", "", text)          # retire la devise
    t = t.replace("\xa0", "").replace(" ", "")         # espaces insécables
    t = t.replace(",", ".")                            # virgule -> point
    m = re.search(r"\d+(?:\.\d+)?", t)
    return float(m.group()) if m else None


def slug_to_name(slug: str) -> str:
    """'brosse-a-dent-electrique' -> 'Brosse A Dent Electrique'."""
    name = slug.replace("-", " ").strip().title()
    return unicodedata.normalize("NFC", name)


def now_str() -> str:
    return datetime.now(TZ_TUNIS).strftime("%d/%m/%Y %H:%M:%S")


def log(msg: str):
    print(f"[{datetime.now(TZ_TUNIS).strftime('%H:%M:%S')}] {msg}", flush=True)

# ---------------------------------------------------------------------------
# Extraction HTML -> produits en promotion
# ---------------------------------------------------------------------------

def extract_products(html: str, category: str) -> list[dict]:
    """Extrait les produits EN PROMOTION d'une page de catégorie WooCommerce.

    Un produit est retenu uniquement s'il possède un <del> (ancien prix)
    ET un <ins> (prix remisé) dans son bloc .price.
    """
    soup = BeautifulSoup(html, "html.parser")
    products = []
    for card in soup.select(".product-grid-item, li.product, .product"):
        price_el = card.select_one(".price")
        if not price_el:
            continue
        del_el = price_el.select_one("del .woocommerce-Price-amount, del bdi, del")
        ins_el = price_el.select_one("ins .woocommerce-Price-amount, ins bdi, ins")
        if not del_el or not ins_el:
            continue  # pas de promotion -> ignoré

        old_price = parse_price(del_el.get_text(" ", strip=True))
        new_price = parse_price(ins_el.get_text(" ", strip=True))
        if not old_price or not new_price or old_price <= 0 or new_price >= old_price:
            continue

        title_el = card.select_one(".wd-entities-title a, h3 a, .woocommerce-loop-product__title")
        link_el = card.select_one("a[href*='/product/']")
        img_el = card.select_one("img")

        # Image réelle : le thème Woodmart lazy-loade via data-wood-src
        image = ""
        if img_el:
            image = (
                img_el.get("data-wood-src")
                or img_el.get("data-src")
                or img_el.get("src")
                or ""
            )
            if "lazy" in image and img_el.get("data-srcset"):
                image = img_el["data-srcset"].split(",")[0].split(" ")[0]

        discount = round((old_price - new_price) / old_price * 100, 1)
        products.append({
            "title": title_el.get_text(strip=True) if title_el else "Produit sans titre",
            "category": category,
            "old_price": round(old_price, 3),
            "new_price": round(new_price, 3),
            "discount_pct": discount,
            "savings": round(old_price - new_price, 3),
            "image": image,
            "url": link_el["href"] if link_el else "",
        })
    return products


def find_category_links(html: str) -> list[str]:
    """Trouve toutes les URLs de catégories (/product-category/...) d'une page."""
    soup = BeautifulSoup(html, "html.parser")
    links = set()
    for a in soup.select("a[href*='/product-category/']"):
        href = a["href"].split("?")[0].split("#")[0]
        if not href.endswith("/"):
            href += "/"
        links.add(href)
    return sorted(links)


def is_challenge(html: str, title: str) -> bool:
    """Détecte la page de challenge Cloudflare."""
    t = title.lower()
    return "just a moment" in t or "un instant" in t or "challenge-platform" in html

# ---------------------------------------------------------------------------
# Scraper Playwright
# ---------------------------------------------------------------------------

class SangourScraper:
    def __init__(self, workers: int, delay: tuple[float, float], headed: bool):
        self.workers = workers
        self.delay = delay
        self.headed = headed
        self.products: dict[str, dict] = {}   # url -> produit (dédoublonné)
        self.done_categories: set[str] = set()
        self.lock = asyncio.Lock()
        self.challenge_count = 0

    # -- état incrémental ----------------------------------------------------
    def load_state(self):
        if STATE_FILE.exists():
            try:
                state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
                self.done_categories = set(state.get("done_categories", []))
                for p in state.get("products", []):
                    self.products[p["url"]] = p
                log(f"Reprise : {len(self.done_categories)} catégories déjà traitées, "
                    f"{len(self.products)} promos en mémoire.")
            except Exception as e:
                log(f"État illisible ({e}), scan complet.")

    def save_state(self):
        DATA_DIR.mkdir(exist_ok=True)
        STATE_FILE.write_text(json.dumps({
            "done_categories": sorted(self.done_categories),
            "products": list(self.products.values()),
        }, ensure_ascii=False), encoding="utf-8")

    # -- navigation ----------------------------------------------------------
    async def polite_delay(self):
        await asyncio.sleep(random.uniform(*self.delay))

    async def fetch(self, page, url: str, retries: int = 3) -> str | None:
        """Charge une URL et retourne son HTML. Gère le challenge Cloudflare
        avec attente + rechargement (backoff exponentiel)."""
        for attempt in range(retries):
            try:
                await self.polite_delay()
                resp = await page.goto(url, wait_until="domcontentloaded", timeout=60000)
                if resp and resp.status == 403:
                    raise RuntimeError("HTTP 403")
                # Laisse le challenge JS éventuel se résoudre
                for _ in range(6):
                    html = await page.content()
                    title = await page.title()
                    if not is_challenge(html, title):
                        return html
                    await page.wait_for_timeout(5000)
                raise RuntimeError("Challenge Cloudflare persistant")
            except Exception as e:
                wait = (attempt + 1) * 20 + random.uniform(0, 10)
                log(f"  ⚠ {url} : {e} — nouvelle tentative dans {wait:.0f}s "
                    f"({attempt + 1}/{retries})")
                await page.wait_for_timeout(wait * 1000)
        async with self.lock:
            self.challenge_count += 1
        return None

    # -- découverte des catégories -------------------------------------------
    async def discover_categories(self, page) -> list[str]:
        """Récupère la liste des catégories depuis la page d'accueil et la boutique."""
        log("Découverte des catégories…")
        seeds = [f"{BASE_URL}/", f"{BASE_URL}/shop/", f"{BASE_URL}/boutique/"]
        cats: set[str] = set()
        for url in seeds:
            html = await self.fetch(page, url)
            if html:
                cats.update(find_category_links(html))
        # Ne garder que les catégories racines + sous-catégories (toutes)
        cats = {c for c in cats if c.startswith(f"{BASE_URL}/product-category/")}
        log(f"{len(cats)} catégories découvertes.")
        return sorted(cats)

    # -- scraping d'une catégorie ---------------------------------------------
    async def scrape_category(self, page, cat_url: str):
        cat_slug = urlparse(cat_url).path.rstrip("/").split("/")[-1]
        category = slug_to_name(cat_slug)
        page_num = 1
        while True:
            url = cat_url if page_num == 1 else f"{cat_url}page/{page_num}/"
            html = await self.fetch(page, url)
            if html is None:
                log(f"  ✗ {category} p.{page_num} : abandonné (blocage).")
                return False
            soup = BeautifulSoup(html, "html.parser")
            if page_num > 1 and not soup.select(".product-grid-item, li.product, .product"):
                break  # page vide -> fin de la pagination
            found = extract_products(html, category)
            async with self.lock:
                for p in found:
                    self.products[p["url"]] = p
            log(f"  {category} p.{page_num} : {len(found)} promos "
                f"(total {len(self.products)})")
            # WooCommerce renvoie la 1re page quand on dépasse la dernière :
            # on s'arrête si la page ne contient aucun produit du tout.
            if not soup.select(".product-grid-item, li.product, .product"):
                break
            page_num += 1
            if page_num > 60:  # garde-fou
                break
        async with self.lock:
            self.done_categories.add(cat_url)
            self.save_state()
        return True

    async def worker(self, context, queue: asyncio.Queue, wid: int):
        page = await context.new_page()
        try:
            while True:
                cat_url = await queue.get()
                if cat_url is None:
                    queue.task_done()
                    break
                if cat_url in self.done_categories:
                    queue.task_done()
                    continue
                log(f"[W{wid}] Catégorie : {cat_url}")
                await self.scrape_category(page, cat_url)
                queue.task_done()
        finally:
            await page.close()

    # -- point d'entrée --------------------------------------------------------
    async def run(self, resume: bool):
        DATA_DIR.mkdir(exist_ok=True)
        if resume:
            self.load_state()

        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=not self.headed,
                args=["--disable-blink-features=AutomationControlled", "--no-sandbox"],
            )
            context = await browser.new_context(
                user_agent=USER_AGENT, locale="fr-FR",
                viewport={"width": 1366, "height": 900},
            )
            await context.add_init_script(
                "Object.defineProperty(navigator,'webdriver',{get:()=>undefined})"
            )
            # Bloque les ressources lourdes pour accélérer (images, fonts, médias)
            await context.route(
                re.compile(r"\.(png|jpe?g|gif|webp|svg|woff2?|mp4|css)(\?|$)"),
                lambda route: route.abort(),
            )

            page = await context.new_page()
            categories = await self.discover_categories(page)
            await page.close()
            if not categories:
                log("ERREUR : aucune catégorie découverte (Cloudflare ?). "
                    "Réessayez plus tard ou avec --headed.")
                await browser.close()
                return False

            todo = [c for c in categories if c not in self.done_categories]
            log(f"{len(todo)} catégories à scraper "
                f"({len(self.done_categories)} déjà faites).")

            queue: asyncio.Queue = asyncio.Queue()
            for c in todo:
                queue.put_nowait(c)
            for _ in range(self.workers):
                queue.put_nowait(None)

            workers = [
                asyncio.create_task(self.worker(context, queue, i + 1))
                for i in range(self.workers)
            ]
            await asyncio.gather(*workers)
            await browser.close()

        self.write_output()
        return True

    # -- écriture du cache JSON -------------------------------------------------
    def write_output(self):
        products = sorted(self.products.values(),
                          key=lambda p: p["discount_pct"], reverse=True)
        payload = {
            "last_scan": now_str(),
            "last_scan_iso": datetime.now(TZ_TUNIS).isoformat(),
            "total_products": len(products),
            "categories": sorted({p["category"] for p in products}),
            "products": products,
        }
        PRODUCTS_FILE.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        log(f"✔ {len(products)} promotions enregistrées dans {PRODUCTS_FILE}")
        # Scan terminé -> on réinitialise l'état pour le prochain scan complet
        if STATE_FILE.exists():
            STATE_FILE.unlink()

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description="Scraper des promotions Sangour.tn")
    ap.add_argument("--fast", action="store_true",
                    help="Mode rapide : 4 pages en parallèle, délais courts")
    ap.add_argument("--workers", type=int, default=None,
                    help="Nombre de pages navigateur en parallèle (défaut: 1, ou 4 avec --fast)")
    ap.add_argument("--delay", type=float, nargs=2, metavar=("MIN", "MAX"),
                    default=None, help="Délai min/max en secondes entre requêtes")
    ap.add_argument("--resume", action="store_true",
                    help="Reprendre un scan interrompu (état dans data/state.json)")
    ap.add_argument("--headed", action="store_true",
                    help="Afficher le navigateur (utile pour déboguer Cloudflare)")
    args = ap.parse_args()

    workers = args.workers or (4 if args.fast else 1)
    delay = tuple(args.delay) if args.delay else ((1.0, 2.5) if args.fast else (2.5, 5.0))

    log(f"Démarrage — workers={workers}, délai={delay[0]}-{delay[1]}s, "
        f"reprise={'oui' if args.resume else 'non'}")
    scraper = SangourScraper(workers=workers, delay=delay, headed=args.headed)
    try:
        ok = asyncio.run(scraper.run(resume=args.resume))
    except KeyboardInterrupt:
        log("Interruption utilisateur — état sauvegardé, relancez avec --resume.")
        scraper.save_state()
        sys.exit(130)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

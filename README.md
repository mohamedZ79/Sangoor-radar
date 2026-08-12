# 🛒 Sangour Promos — Tableau de bord des promotions Sangour.tn

Application complète qui **extrait toutes les promotions de [sangour.tn](https://sangour.tn)**,
calcule le **taux de remise** de chaque produit, les **classe par remise décroissante**
et les affiche sur un **tableau de bord web moderne** (HTML/CSS/JS).

```
Remise (%) = (Ancien Prix − Nouveau Prix) / Ancien Prix × 100
```

---

## 📁 Contenu du projet

| Fichier | Rôle |
|---|---|
| `scraper.py` | Scraper asynchrone (Playwright + BeautifulSoup) — parcourt toutes les catégories, gère la pagination, n'extrait que les produits avec ancien prix + prix remisé |
| `index.html` | Tableau de bord web |
| `style.css` | Styles du tableau de bord |
| `app.js` | Logique front-end : chargement du cache JSON, tri, filtres dynamiques |
| `data/products.json` | **Cache local** des promotions (généré par le scraper) |
| `data/state.json` | État de reprise incrémentale (généré pendant un scan, supprimé à la fin) |

---

## 🚀 Installation

```bash
pip install playwright beautifulsoup4
python -m playwright install chromium
```

> **Pourquoi Playwright ?** sangour.tn est protégé par **Cloudflare** (challenge
> JavaScript) : les requêtes HTTP classiques (`requests`, `httpx`…) reçoivent un
> HTTP 403. Le scraper pilote donc un vrai navigateur Chromium.

---

## 🕷️ Lancer le scraping

```bash
# Scan complet (mode furtif : 1 page, délais aléatoires 2,5–5 s)
python scraper.py

# Scan rapide (4 pages en parallèle, délais courts)
python scraper.py --fast

# Reprendre un scan interrompu (blocage Cloudflare, coupure…)
python scraper.py --resume

# Navigateur visible (pour déboguer ou résoudre un challenge manuellement)
python scraper.py --headed

# Options combinables
python scraper.py --workers 6 --delay 3 6 --resume
```

Le scraper :
1. découvre toutes les catégories `/product-category/…` du site ;
2. parcourt chaque catégorie page par page (`/page/2/`, `/page/3/`…) ;
3. ne retient que les produits avec `<del>` (ancien prix) **et** `<ins>` (prix remisé) ;
4. calcule le % de remise et le montant économisé ;
5. écrit le tout, **trié par remise décroissante**, dans `data/products.json`.

> 💡 **Anti-blocage** : le mode par défaut utilise des délais aléatoires et une
> seule page de navigateur. Si Cloudflare bloque quand même, l'état est
> sauvegardé dans `data/state.json` — relancez simplement avec `--resume`.

### ⏰ Actualisation automatique (Cron)

```cron
# Scan quotidien à 6h00
0 6 * * *  cd /chemin/vers/sangour-promos && /usr/bin/python3 scraper.py --resume >> data/scraper.log 2>&1
```

---

## 🌐 Afficher le tableau de bord

Le navigateur ne peut pas lire `data/products.json` via `file://` — servez le dossier :

```bash
cd sangour-promos
python -m http.server 8000
```

Puis ouvrez **http://localhost:8000**

La page charge le cache JSON local : **affichage en moins d'une seconde**, sans
rescraper le site. Le bouton **⟳ Actualiser** recharge simplement le fichier JSON
(relancez le scraper séparément pour des données fraîches).

### Fonctionnalités du tableau de bord

- 🏷️ **Tri par défaut : remise décroissante** (du % le plus élevé au plus bas)
- 🔍 Recherche textuelle instantanée
- 📂 Filtre par catégorie
- 💰 Filtre par plage de prix (min/max en DT)
- ↕️ Tris alternatifs : économies, prix, nom…
- 🕐 Date et heure du dernier scan
- 📊 Statistiques : nombre de promos, meilleure remise, remise moyenne, économies cumulées
- Chaque carte : image, titre, catégorie, ancien prix barré, nouveau prix,
  **badge de remise**, montant économisé, lien direct vers la fiche Sangour

---

## 📄 Format du cache (`data/products.json`)

```json
{
  "last_scan": "11/08/2026 06:00:12",
  "last_scan_iso": "2026-08-11T06:00:12+01:00",
  "total_products": 199,
  "categories": ["Beaute", "Cuisine", "..."],
  "products": [
    {
      "title": "SOFTY ESSUIE TOUT 1 ROULEAU JUMBO …",
      "category": "Essuie Tout",
      "old_price": 6.86,
      "new_price": 3.38,
      "discount_pct": 50.7,
      "savings": 3.48,
      "image": "https://sangour.tn/wp-content/uploads/…",
      "url": "https://sangour.tn/product/…"
    }
  ]
}
```

---

## ⚠️ Notes

- Les prix sont en **dinars tunisiens (TND)**.
- Le scraping dépend de la structure HTML actuelle du site (WooCommerce + thème
  Woodmart) ; si Sangour change de thème, adaptez les sélecteurs CSS dans
  `extract_products()`.
- Respectez le site : n'abusez pas du mode `--fast` avec beaucoup de workers.

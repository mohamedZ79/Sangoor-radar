/* ==========================================================================
   Sangour Promos — app.js
   Charge data/products.json (cache local du scraper) et affiche le tableau
   de bord : tri par remise décroissante, filtres dynamiques, statistiques.
   ========================================================================== */
'use strict';

// ---------------------------------------------------------------------------
// État global
// ---------------------------------------------------------------------------
const state = {
  products: [],      // tous les produits du cache
  filtered: [],      // produits après filtres
  search: '',
  category: '',
  priceMin: null,
  priceMax: null,
  sort: 'discount-desc',
};

// Placeholder SVG affiché si l'image du produit est indisponible
const PLACEHOLDER_IMG =
  'data:image/svg+xml;utf8,' + encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="300" height="300">
       <rect width="300" height="300" fill="#f1f5f9"/>
       <text x="150" y="145" font-size="52" text-anchor="middle">🛍️</text>
       <text x="150" y="185" font-size="14" text-anchor="middle"
             fill="#94a3b8" font-family="sans-serif">Image indisponible</text>
     </svg>`);

// ---------------------------------------------------------------------------
// Références DOM
// ---------------------------------------------------------------------------
const $ = (id) => document.getElementById(id);
const els = {
  grid: $('productGrid'),
  template: $('cardTemplate'),
  empty: $('emptyState'),
  resultCount: $('resultCount'),
  lastScan: $('lastScan'),
  search: $('searchInput'),
  category: $('categorySelect'),
  priceMin: $('priceMin'),
  priceMax: $('priceMax'),
  sort: $('sortSelect'),
  reset: $('resetBtn'),
  refresh: $('refreshBtn'),
  statTotal: $('statTotal'),
  statMax: $('statMax'),
  statAvg: $('statAvg'),
  statSavings: $('statSavings'),
  statCats: $('statCats'),
};

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------
const fmtPrice = (n) =>
  n.toLocaleString('fr-TN', { minimumFractionDigits: 3, maximumFractionDigits: 3 }) + ' DT';

const debounce = (fn, ms = 200) => {
  let t;
  return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
};

// ---------------------------------------------------------------------------
// Chargement des données (cache JSON local -> affichage < 1 s)
// ---------------------------------------------------------------------------
async function loadData() {
  els.refresh.classList.add('spinning');
  try {
    // cache-busting pour toujours lire la dernière version du fichier
    const res = await fetch(`data/products.json?t=${Date.now()}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();

    state.products = data.products || [];
    els.lastScan.textContent = data.last_scan || 'inconnu';

    // Remplit le sélecteur de catégories
    const cats = data.categories || [...new Set(state.products.map(p => p.category))].sort();
    els.category.innerHTML = '<option value="">Toutes</option>' +
      cats.map(c => `<option value="${escapeHtml(c)}">${escapeHtml(c)}</option>`).join('');

    renderStats();
    applyFilters();
  } catch (err) {
    els.grid.innerHTML = '';
    els.empty.hidden = false;
    els.empty.querySelector('p').innerHTML =
      `Impossible de charger <code>data/products.json</code> (${err.message}).<br>
       Lancez d'abord le scraper : <code>python scraper.py</code><br>
       puis servez le dossier : <code>python -m http.server 8000</code>`;
    els.resultCount.textContent = 'Erreur de chargement';
  } finally {
    els.refresh.classList.remove('spinning');
  }
}

// ---------------------------------------------------------------------------
// Statistiques globales
// ---------------------------------------------------------------------------
function renderStats() {
  const ps = state.products;
  els.statTotal.textContent = ps.length;
  if (!ps.length) return;
  const max = Math.max(...ps.map(p => p.discount_pct));
  const avg = ps.reduce((s, p) => s + p.discount_pct, 0) / ps.length;
  const sav = ps.reduce((s, p) => s + p.savings, 0);
  els.statMax.textContent = `-${max.toFixed(0)}%`;
  els.statAvg.textContent = `-${avg.toFixed(1)}%`;
  els.statSavings.textContent = fmtPrice(sav);
  els.statCats.textContent = new Set(ps.map(p => p.category)).size;
}

// ---------------------------------------------------------------------------
// Filtrage + tri
// ---------------------------------------------------------------------------
const SORTERS = {
  'discount-desc': (a, b) => b.discount_pct - a.discount_pct,
  'discount-asc':  (a, b) => a.discount_pct - b.discount_pct,
  'savings-desc':  (a, b) => b.savings - a.savings,
  'price-asc':     (a, b) => a.new_price - b.new_price,
  'price-desc':    (a, b) => b.new_price - a.new_price,
  'title-asc':     (a, b) => a.title.localeCompare(b.title, 'fr'),
};

function applyFilters() {
  const q = state.search.trim().toLowerCase();
  state.filtered = state.products.filter(p => {
    if (q && !p.title.toLowerCase().includes(q)) return false;
    if (state.category && p.category !== state.category) return false;
    if (state.priceMin !== null && p.new_price < state.priceMin) return false;
    if (state.priceMax !== null && p.new_price > state.priceMax) return false;
    return true;
  });
  state.filtered.sort(SORTERS[state.sort] || SORTERS['discount-desc']);
  render();
}

// ---------------------------------------------------------------------------
// Rendu
// ---------------------------------------------------------------------------
function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, c =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function render() {
  const frag = document.createDocumentFragment();
  for (const p of state.filtered) {
    const node = els.template.content.cloneNode(true);
    const card = node.querySelector('.card');

    const img = node.querySelector('.card-img');
    img.src = p.image || PLACEHOLDER_IMG;
    img.alt = p.title;
    img.onerror = () => { img.onerror = null; img.src = PLACEHOLDER_IMG; };

    const badge = node.querySelector('.badge-discount');
    badge.textContent = `-${p.discount_pct.toFixed(0)}%`;
    if (p.discount_pct >= 40) badge.classList.add('hot');   // remise exceptionnelle

    node.querySelector('.card-category').textContent = p.category;

    const titleLink = node.querySelector('.card-title-link');
    titleLink.textContent = p.title;
    titleLink.href = p.url;

    node.querySelector('.price-new').textContent = fmtPrice(p.new_price);
    node.querySelector('.price-old').textContent = fmtPrice(p.old_price);
    node.querySelector('.card-savings').textContent = `💰 Économie : ${fmtPrice(p.savings)}`;

    const cta = node.querySelector('.card-cta');
    cta.href = p.url;
    node.querySelector('.card-img-link').href = p.url;

    frag.appendChild(card);
  }
  els.grid.replaceChildren(frag);

  const n = state.filtered.length;
  els.resultCount.textContent = `${n} produit${n > 1 ? 's' : ''} en promotion` +
    (n !== state.products.length ? ` (sur ${state.products.length})` : '');
  els.empty.hidden = n > 0;
}

// ---------------------------------------------------------------------------
// Événements
// ---------------------------------------------------------------------------
els.search.addEventListener('input', debounce(e => {
  state.search = e.target.value;
  applyFilters();
}));
els.category.addEventListener('change', e => {
  state.category = e.target.value;
  applyFilters();
});
els.priceMin.addEventListener('input', debounce(e => {
  state.priceMin = e.target.value === '' ? null : parseFloat(e.target.value);
  applyFilters();
}));
els.priceMax.addEventListener('input', debounce(e => {
  state.priceMax = e.target.value === '' ? null : parseFloat(e.target.value);
  applyFilters();
}));
els.sort.addEventListener('change', e => {
  state.sort = e.target.value;
  applyFilters();
});
els.reset.addEventListener('click', () => {
  state.search = ''; state.category = '';
  state.priceMin = null; state.priceMax = null;
  state.sort = 'discount-desc';
  els.search.value = ''; els.category.value = '';
  els.priceMin.value = ''; els.priceMax.value = '';
  els.sort.value = 'discount-desc';
  applyFilters();
});
els.refresh.addEventListener('click', loadData);

// ---------------------------------------------------------------------------
// Démarrage
// ---------------------------------------------------------------------------
loadData();

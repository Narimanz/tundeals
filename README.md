# TunisDeals 🇹🇳

> Dénicheur de deals pour le marché tunisien — Détecte les vraies promotions en temps réel.

## Architecture

```
tunisdeals/
├── scraper/
│   ├── base.py          # Classe abstraite (gestion navigateur, retries, délais)
│   └── mytek.py         # Scraper Mytek (premier site cible)
├── db/
│   ├── schema.sql        # Schéma PostgreSQL complet avec historique de prix
│   └── manager.py        # Couche d'accès BDD (save, query, deal score)
├── api/
│   └── main.py           # API FastAPI (deals, historique, catégories)
├── tasks.py              # Tâches Celery planifiées
├── docker-compose.yml    # Stack complète en un seul fichier
└── requirements.txt
```

## Démarrage rapide

### Prérequis
- Docker + Docker Compose
- Python 3.11+

### Lancer la stack complète

```bash
# Cloner et aller dans le dossier
cd tunisdeals

# Démarrer tout (DB, Redis, API, Worker, Beat)
docker-compose up -d

# Vérifier que tout tourne
docker-compose ps
```

L'API est accessible sur `http://localhost:8000`
La doc Swagger sur `http://localhost:8000/docs`
Flower (monitoring Celery) sur `http://localhost:5555`

### Lancer un scraping manuellement

```bash
# Depuis le container worker
docker-compose exec worker celery -A tasks call tasks.scrape_mytek

# Ou en local (avec Python installé)
pip install -r requirements.txt
playwright install chromium
python -m scraper.mytek   # test standalone
```

### Développement local (sans Docker)

```bash
# 1. PostgreSQL + Redis via Docker seulement
docker-compose up -d postgres redis

# 2. Installer les dépendances Python
pip install -r requirements.txt
playwright install chromium

# 3. Variables d'environnement
export DATABASE_URL=postgresql://tunisdeals:tunisdeals@localhost:5432/tunisdeals
export REDIS_URL=redis://localhost:6379/0

# 4. Démarrer l'API
uvicorn api.main:app --reload

# 5. Démarrer le worker Celery (autre terminal)
celery -A tasks worker --loglevel=info

# 6. Démarrer le planificateur (autre terminal)
celery -A tasks beat --loglevel=info
```

## Endpoints API

| Méthode | Route | Description |
|---------|-------|-------------|
| GET | `/deals` | Liste les meilleurs deals (filtrable) |
| GET | `/deals/{id}/history` | Historique de prix (graphique) |
| GET | `/categories` | Liste des catégories |
| GET | `/sources` | Sources actives |
| GET | `/stats` | Stats globales |

### Exemples

```bash
# Top 10 deals avec score > 70
curl "http://localhost:8000/deals?min_score=70&limit=10"

# Deals smartphones moins de 1000 TND
curl "http://localhost:8000/deals?category=smartphones&max_price=1000"

# Historique de prix sur 30 jours
curl "http://localhost:8000/deals/{listing_id}/history?days=30"
```

## Ajouter un nouveau scraper

1. Créer `scraper/nouveau_site.py`
2. Hériter de `BaseScraper`
3. Implémenter `scrape_category()` et `scrape_product()`
4. Ajouter une tâche Celery dans `tasks.py`
5. Ajouter la source dans `db/schema.sql`

## Logique du Deal Score (0-100)

Le score est calculé en PostgreSQL (fonction `calculate_deal_score`) :

- **0-60 pts** : vraie réduction vs prix moyen 30j (pas le prix barré affiché)
- **+40 pts** : bonus si proche du prix le plus bas historique
- **0** : rupture de stock

> Score ≥ 70 = deal chaud 🔥
> Score ≥ 85 = deal exceptionnel 💥

## Roadmap

- [x] Scraper Mytek
- [x] Historique de prix PostgreSQL
- [x] Deal Score automatique
- [x] API FastAPI
- [x] Scraping planifié Celery
- [ ] Scraper Jumia
- [ ] Scraper Tunisianet
- [ ] Frontend Next.js
- [ ] Alertes email/WhatsApp
- [ ] Deals communauté (soumission utilisateurs)
- [ ] Détection anti-scraping renforcée

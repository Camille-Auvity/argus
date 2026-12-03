# CLAUDE.md — Argus (`qplat`)

Argus est une plateforme quant de pricing, de risque et de recherche : moteur Python (`qplat/`), API FastAPI (`api/`) et interface React + TypeScript (`web/`). Elle tourne en local et sur GitHub Pages, où tout le moteur s'exécute dans le navigateur via Pyodide. C'est le projet phare du CV de Camille (quant / structuring). Il sert à la fois de vitrine pour des recruteurs et des jurys, et d'outil de travail au quotidien (voir `PRODUCT.md`).

## Commandes

```bash
pip install -r requirements.txt
python -m pytest                      # toute la suite (tests/), à lancer avant chaque commit
python -m pytest tests/test_swaption.py -q   # un module
python run.py --dev                   # API :8000 avec rechargement + Vite :5173
python run.py                         # build du front si besoin, tout sur :8000
python scripts/refresh.py --force     # rafraîchit marchés, taux, news, sentiment
cd web && npm run typecheck           # vérification TypeScript
python scripts/export_static.py && (cd web && npm run build:static)   # build GitHub Pages en local
```

`.env` (copie de `.env.example`, ignoré par git) porte `ANTHROPIC_API_KEY` (sentiment) et `ALPHAVANTAGE_API_KEY` (optionnel). Ne jamais écrire une clé en clair dans le code, un test, un commit ou un message.

## Architecture (4 couches découplées)

- **Moteur** — `qplat/instruments` (conteneurs de données purs, ne se pricent pas), `qplat/pricers` (méthodes), `qplat/curves`, `qplat/models` (Heston, SVI, Dupire), `qplat/fx`, `qplat/credit`, `qplat/risk`, `qplat/allocation`, `qplat/theory`, `qplat/research`, `qplat/analytics`, `qplat/core` (conventions, calendriers). numpy/scipy uniquement : aucune dépendance à l'affichage ni au stockage.
- **Données** — `qplat/data` : fetchers → SQLite. L'API lit seulement (sauf les boutons « Actualiser » et « Scorer »).
- **API** — `api/routers/*.py` (un routeur par domaine, enregistré dans `api/main.py`), schémas pydantic dans `api/schemas.py`, caches dans `api/services.py`.
- **Front** — `web/src/pages/*.tsx` (une page par domaine), TanStack Query, ECharts (enregistrement modulaire dans `web/src/components/EChart.tsx`), KaTeX.

## Conventions fixées une fois pour toutes

- **Temps** : fractions d'année ACT/365F depuis la date de valorisation, partout dans le moteur.
- **Taux internes** : composition continue. Les conventions de marché (ACT/360, semestriel, 30/360…) sont converties à la frontière, à la construction des quotes ou des instruments, jamais dans un pricer (`qplat/core/conventions.py`).
- **Grecques** : dérivées brutes (vega et rho pour 1.00, theta par an). `Greeks.scaled()` donne les unités desk.
- **Pricers** : interface commune `price` + 5 grecques (`qplat/pricers/base.py`). Un pricer numérique hérite de `FiniteDifferencePricer` et n'implémente que `price`. En Monte Carlo, toujours les mêmes nombres aléatoires d'un bump à l'autre (common random numbers).
- **Instrument ≠ pricer** : ne jamais mettre de logique de pricing dans `qplat/instruments`.
- `rate` accepte un float ou une `RateCurve` : un nouveau pricer doit gérer les deux.

## Ajouter une fonctionnalité (définition de « fini »)

Chaque bloc livré suit le même schéma ; les commits récents en sont l'exemple :

1. **Moteur** dans le bon sous-package de `qplat/`, sans toucher aux couches voisines.
2. **Tests** dans `tests/test_<domaine>.py`, contre une référence publiée (Hull, Haug, Kemna-Vorst, valeurs du cours, papier) : prix de référence, parité, convergence, limites, signes des grecques. Tout le moteur est testé ; aucune fonctionnalité sans test.
3. **API** : endpoint dans le routeur du domaine, entrées validées par pydantic.
4. **Interface** : onglet ou page dans `web/src/pages/`. Textes en paires `tr("français", "English")` (`web/src/lib/i18n.tsx`).
5. **Anglais côté API** : les routeurs écrivent en français ; ajouter la traduction de chaque nouvelle chaîne dans `api/i18n.py` (`EXACT` ou `TEMPLATES`).
6. **Documentation** : nouvelle section numérotée dans `docs/METHODOLOGIE.md` **et** sa traduction dans `docs/METHODOLOGY.md`, avec les formules et la référence (cours ou papier).
7. **README** et page de présentation (`web/src/pages/About.tsx`) à jour, nombre de tests compris (le front le lit dans `TEST_COUNT`, `web/src/lib/tour.ts`).

## Contraintes à ne pas casser

- **Build statique (Pyodide)** : `qplat/` et `api/` sont zippés et exécutés dans le navigateur. Seuls numpy, scipy, pandas, pydantic et sqlite3 sont disponibles : pas de nouvelle dépendance Python sans vérifier qu'elle existe dans Pyodide, pas de threads, pas de réseau dans les chemins appelés par l'interface. Le moteur doit rester compatible numpy 1.
- **Données réelles** : ne jamais simuler ce que le moteur peut calculer en direct (`PRODUCT.md`, principe 2). Ne jamais inventer de chiffres, de résultats reproduits ou de références.
- **Design** : lire `DESIGN.md` avant de toucher au style. Ne pas modifier `tokens.css` ni `app.css` pour un thème : passer par `:root[data-design="…"]`.
- **Workflow de publication** (`.github/workflows/pages.yml`) : un push sur `main` redéploie le site ; une source de données qui échoue ne doit jamais bloquer la publication.

## Façon de travailler

- Lire le code du domaine concerné avant d'écrire, et suivre ses conventions.
- Modifications ciblées plutôt que réécritures ; pas de refactoring non demandé.
- Citer en docstring la référence (cours EDHEC, papier, livre) d'où vient chaque modèle.
- Lancer `python -m pytest` (et `npm run typecheck` si le front change) avant de dire qu'une tâche est finie.
- **Commits** : titre en français, court, du type « Domaine : ce qui a été ajouté », puis une liste à puces (moteur, endpoints, page, méthodologie FR et EN avec son numéro de section, nombre de tests). Les noms de fichiers et de classes doivent rester explicites (`DigitalOption`, `swaption.py`…), car la roadmap tenue dans Jarvis est mise à jour automatiquement à partir des commits sur `main`.
- Répondre en français ; garder les termes techniques en anglais.

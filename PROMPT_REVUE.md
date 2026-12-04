Tu fais une revue critique complète d'Argus, un projet personnel destiné à des recruteurs quant et à un usage quotidien. Je veux un regard extérieur exigeant, pas des compliments. Lis d'abord `CLAUDE.md`, `PRODUCT.md`, `DESIGN.md`, `README.md`, puis le code. Réponds en français, termes techniques en anglais.

Contexte :
Argus est une plateforme quant de pricing, de risque et de recherche : moteur Python (`qplat/`, numpy/scipy), API FastAPI (`api/`) et interface React + TypeScript (`web/`), sur données de marché réelles (Yahoo Finance, Trésor américain, BCE, Fed de New York, Fama-French, Shiller) rafraîchies toutes les heures en semaine.
Elle tourne en local (`python run.py`) et en ligne sur GitHub Pages (https://camille-auvity.github.io/argus/), où tout le moteur et l'API s'exécutent dans le navigateur via Pyodide, sans serveur.
Chaque modèle est testé contre une référence publiée (Hull, Haug, Kemna-Vorst, Derman-Kamal, Moreira-Muir, CBOE VIX…) et documenté dans `docs/METHODOLOGIE.md` (traduit dans `docs/METHODOLOGY.md`) ; l'interface existe en français et en anglais, avec cinq univers graphiques commutables.

Critères d'acceptation :
A. Exactitude financière
  1. Chaque pricer reproduit sa référence publiée (prix, parité, convergence, limites, signes des grecques) ; aucun chiffre affiché n'est inventé ou simulé alors que le moteur peut le calculer (PRODUCT.md, principe 2).
  2. Conventions tenues partout : temps en ACT/365F depuis la date de valorisation ; taux internes en composition continue, conventions de marché converties à la frontière (`qplat/core/conventions.py`), jamais dans un pricer ; grecques brutes (vega et rho pour 1.00, theta par an), `Greeks.scaled()` pour les unités desk ; Monte Carlo en common random numbers d'un bump à l'autre ; `rate` accepte un float ou une `RateCurve` ; aucune logique de pricing dans `qplat/instruments`.
  3. Les résultats « reproduits » (Moreira-Muir Tableau I, 1/N de DeMiguel, écart au VIX officiel, etc.) sont bien recalculés et cohérents avec ce qu'affichent le site, le README et la méthodologie.
B. Données
  4. Une source qui échoue ne bloque jamais la publication (`.github/workflows/pages.yml`) et ne fait jamais afficher de données fausses ou périmées sans le dire (marché fermé, week-end, jour férié, source en retard, ticker européen sans options, courbe manquante).
  5. Les choix de « dernier relevé » (options, courbes, spots) sont robustes : un relevé incomplet ne doit pas remplacer un relevé utilisable (règle MIN_TWO_SIDED dans `qplat/data/db.py`, export `scripts/export_static.py`).
C. Build statique (Pyodide)
  6. Seuls numpy, scipy, pandas, pydantic, sqlite3 dans les chemins appelés par l'interface ; pas de threads, pas de réseau ; moteur compatible numpy 1.
  7. Liens directs (deep links), rechargement d'une page profonde, retour arrière, première visite (~25 Mo) et visites suivantes (cache) fonctionnent.
D. Interface et contenu
  8. Chaque texte est une paire `tr("français", "English")` ; chaque chaîne française renvoyée par l'API a sa traduction dans `api/i18n.py` ; aucune chaîne non traduite ou mal traduite visible en anglais.
  9. `docs/METHODOLOGIE.md` et `docs/METHODOLOGY.md` sont synchronisés (mêmes sections, mêmes formules, mêmes chiffres).
  10. Le nombre de tests est le même partout (README ×2, `web/src/lib/tour.ts` TEST_COUNT, méthodologie FR/EN) et égal au résultat de `python -m pytest`. Les autres chiffres de présentation (PRODUCT.md, About, écran de chargement, bandeau d'accueil) sont exacts et à jour.
  11. Design : règles de `DESIGN.md` respectées ; `tokens.css` et `app.css` non modifiés pour un thème (thèmes via `:root[data-design="…"]`) ; les cinq univers (Classique, Les cent yeux, Plan de métro, Série de billets, Working paper) et les modes clair/sombre restent lisibles sur toutes les pages, graphiques compris.
  12. Utilisable sur mobile (375 px) sans débordement horizontal, et au clavier.
E. Ingénierie
  13. Tout le moteur est testé ; `python -m pytest` et `cd web && npm run typecheck` passent ; la CI (`.github/workflows/tests.yml`) passe sur un clone propre sans base ni clés.
  14. Aucune clé ni secret dans le code, les tests, l'historique git, le bundle statique ou la base publiée (`web/public/engine/qplat.db`, table `refresh_log` comprise).

Périmètre :
Tout le dépôt sur `main` (HEAD), et le site en ligne.
- Moteur : `qplat/` (instruments, pricers, curves, models, fx, credit, risk, allocation, theory, research, analytics, core, data).
- API : `api/main.py`, `api/routers/*.py`, `api/schemas.py`, `api/services.py`, `api/i18n.py`.
- Front : `web/src/pages/*.tsx` (27 pages, dont le Cours `Learn.tsx` en 6 leçons), `web/src/components/`, `web/src/lib/`, `web/src/styles/`, `web/index.html`, le worker Pyodide et l'écran de chargement (`EngineGate.tsx`).
- Données et publication : `scripts/refresh.py`, `scripts/export_static.py`, `.github/workflows/`.
- Documentation : `README.md`, `docs/METHODOLOGIE.md`, `docs/METHODOLOGY.md`, `PRODUCT.md`, `DESIGN.md`.
- Tests : `tests/`.

Comment travailler :
- Lance `pip install -r requirements.txt`, `python -m pytest`, `cd web && npm ci && npm run typecheck`, puis `python run.py --dev` pour la version locale, et `python scripts/export_static.py && (cd web && npm run build:static)` pour le build statique. Ouvre aussi le site en ligne.
- Ne lance PAS `python scripts/refresh.py` : il appelle l'API Anthropic (scoring du sentiment, payant) et des sources externes. Travaille sur la base existante (`data/qplat.db`) ou sur celle du site (`https://camille-auvity.github.io/argus/engine/qplat.db`).
- N'écris aucun correctif. Tu peux ajouter des tests de reproduction dans un dossier séparé (`tests/review/` pour Python, un fichier à part pour le front), sans modifier le reste du code.
- N'affiche jamais le contenu de `.env` ni une clé, même partielle.

Parcours visiteurs à rejouer réellement (desktop 1280 px et mobile 375 px, FR et EN, site en ligne et build local) :
- **Recruteur pressé (60 secondes)** : écran de chargement Pyodide → vue d'ensemble → bandeau d'accueil → parcours guidé `?tour` (4 étapes) → À propos. Comprend-il en une minute ce que l'auteur sait faire, et chaque preuve affichée est-elle vraie et vérifiable ?
- **Jury EDHEC ou quant senior** : méthodologie, résultats reproduits, une page de pricing au choix (Options, Volatilité, Heston, Exotiques, Taux, Crédit) : formules, transparence des calculs, cohérence entre page, API et document.
- **Débutant** : le Cours `/learn` du début à la fin (6 leçons, quiz, progression) : la pédagogie tient-elle, chaque chiffre est-il juste, le vocabulaire est-il expliqué avant d'être utilisé ?
- **Praticien (l'auteur au quotidien)** : portefeuille et risques (book de démonstration, VaR, ES, stress, P&L explain), pricer vanille, changement de ticker (US et européen), changement d'univers graphique et de thème.
- **Cas limites de navigation** : lien direct vers une page profonde, rechargement, retour arrière, onglet laissé ouvert pendant un rafraîchissement des données, premier chargement lent ou qui échoue, navigateur sans `localStorage`, marché fermé, week-end.

Regards à couvrir, chacun explicitement :
- Exactitude numérique et cas limites des modèles (T → 0, vol → 0 ou très grande, strikes extrêmes, taux négatifs, deep ITM/OTM, calibration qui ne converge pas, courbe avec un pilier manquant).
- Données : fraîcheur, horaires et fuseaux (UTC / New York / Paris, changement d'heure), relevés vides ou partiels, sources en panne, cohérence entre pages qui lisent la même donnée.
- API : validation pydantic, codes d'erreur, messages traduits, caches (`lru_cache` et leurs clés), effets de bord.
- Front : états de chargement, d'erreur et vides ; cohérence des unités et des formats (%, pb, $, virgule décimale) ; graphiques (légendes, axes, chevauchements, lisibilité dans chaque univers) ; accessibilité (contraste, focus, clavier, libellés des graphiques, `prefers-reduced-motion`).
- Design et hiérarchie visuelle : première impression, densité, cohérence entre les 27 pages, respect de `DESIGN.md`, qualité perçue face à ce qu'un recruteur quant a l'habitude de voir.
- Contenu et copywriting : qualité du français et de l'anglais, ton, promesses non tenues, chiffres de présentation périmés, jargon non expliqué.
- Performance : temps de premier chargement, taille des bundles et du zip moteur, calculs lents dans le worker, mémoire, requêtes inutiles.
- Sécurité et publication : secrets, permissions du workflow, contenu de la base publiée, dépendances.
- Tests : trous de couverture réels (code sans test, test qui ne vérifie pas ce que son nom promet, référence citée mais pas vérifiée).

Rends ton rapport dans cet ordre :

1. Bugs : pour chacun → fichier:ligne, scénario d'échec concret (entrées, état, ce qui s'affiche ou se calcule, ce qui était attendu), sévérité.
   Reproduis-les avec un test quand c'est possible (donne le chemin du test et sa sortie).
   Sévérité : **critique** (chiffre faux affiché, page cassée, secret exposé, publication bloquée) ; **majeure** (comportement faux dans un cas réaliste, parcours visiteur cassé) ; **mineure** (cas rare, défaut visible mais sans conséquence sur les chiffres).
2. Écarts par rapport aux critères : pour chaque critère A1 à E14 non tenu, le numéro du critère, la preuve (fichier:ligne, capture décrite, commande et sortie) et l'écart précis.
3. Risques non couverts (edge cases, données manquantes, perf) : ce qui n'est pas encore cassé mais le sera dans un scénario plausible ; décris le scénario et ce qui se passerait.
4. Avis critique et améliorations, séparés de ce qui précède : ce que tu penses du projet vu par un recruteur quant, un jury et un utilisateur ; les 10 améliorations qui rapporteraient le plus, classées par impact / effort, chacune avec la page ou le fichier concerné ; ce que tu retirerais.

Ne signale rien que tu ne peux pas justifier par un scénario concret. Ne recopie aucun chiffre sans l'avoir recalculé ou lu dans le code ou sur le site. Si tu n'as pas pu vérifier un point (parcours non joué, commande non lancée), dis-le explicitement plutôt que de supposer.

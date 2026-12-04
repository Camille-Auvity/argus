Tu reprends la revue critique d'Argus commencée le 4 décembre 2026. Le cahier des charges est dans `PROMPT_REVUE.md`, ce qui est déjà fait dans `REVUE_2026-12-04.md` (moteur, portefeuille et risque, secrets et publication) et dans `tests/review/` (94 tests `xfail` strict). Les neuf lots ci-dessous sont faits. Ce qui reste est listé dans « Non examinés » du rapport : C6 et C7 (premier chargement à froid, cache), D11 (design, univers, thèmes), théorie, cliquets, et les parcours jury, praticien et cas limites de navigation. Réponds en français, termes techniques en anglais.

## Contrainte de budget (à respecter avant tout)

La première tentative a été coupée deux fois par la limite d'usage de 5 heures : six sous-agents Fable d'une vingtaine d'appels d'outils consomment environ 80 % d'une fenêtre.

0. Avant tout : vérifie qu'aucun ancien workflow ne tourne (aucun transcript récent dans le dossier `subagents/workflows/` de la session, sinon `TaskStop`). Le 4 décembre, un workflow coupé par la limite a repris tout seul trois fois.
1. Commence par lire le quota (outil `get_usage`). Annonce-le.
2. Lance d'abord **un seul lot**, rien d'autre en parallèle, relis le quota, et dis-moi ce qu'il coûte en % de fenêtre avant de lancer le reste. Repères mesurés le 4 décembre : lot mécanique sur Sonnet ≈ 87 000 à 140 000 tokens (environ 1,20 $ en crédits, appels de la session principale compris), lot avec jugement sur Fable ≈ 182 000 tokens.
3. Arrête-toi à 70 % de la fenêtre, même s'il reste des lots, et dis lesquels.
4. Chaque sous-agent : 25 appels d'outils au plus, commandes regroupées, sorties tronquées, et son rapport écrit sur disque (dans le dossier de travail de la session) **avant** de rendre. Trois sous-agents à la fois au plus.
5. Lots mécaniques sur un modèle moins coûteux (Sonnet) ; lots avec jugement sur le modèle de la session.
6. Pas de contradicteur séparé : tu vérifies toi-même les constats critiques et majeurs en relançant la commande ou le test.

## Garde-fous

- Aucun correctif. Écritures permises : `tests/review/test_review_<lot>.py` (tests `xfail(strict=True)` qui affirment le comportement attendu) et `REVUE_2026-12-04.md`.
- Ne lance jamais `scripts/refresh.py` ni l'API Anthropic. N'affiche jamais `.env` ni une clé.
- `data/qplat.db` en lecture seule. Tout appel d'API (TestClient) sur une copie de `web/public/engine/qplat.db`, avec `QPLAT_DB=<copie> QPLAT_STATIC=1 ANTHROPIC_API_KEY= ALPHAVANTAGE_API_KEY=`.
- Sur la version locale (`preview_start` nommé `platform`, port 8000) : aucun clic sur Actualiser, Scorer, ni sur les positions ou le book de démonstration. Ces manipulations se font sur le site en ligne.
- Suite officielle : `python -m pytest --ignore=tests/review -p no:cacheprovider` doit rester à 400 passed.

## Les 9 lots, dans cet ordre

Mécaniques (modèle moins coûteux) :

1. **FAIT** — Secrets et publication (E14, B4) : secrets dans le code, l'historique git, `web/public/engine/argus.zip`, la base publiée (table `refresh_log` comprise) ; ce qui se passe dans `.github/workflows/pages.yml` si une source ou une étape échoue ; CI sur un clone local propre, sans base ni clés.
2. **FAIT** — Documentation et chiffres (D9, D10) : script qui aligne `docs/METHODOLOGIE.md` et `docs/METHODOLOGY.md` (sections, formules, nombres) ; nombre de tests et autres chiffres de présentation partout (README, `PRODUCT.md`, `About.tsx`, `tour.ts`, écran de chargement).
3. **FAIT** — Traductions (D8) : chaînes françaises de l'API sans entrée dans `api/i18n.py` (appeler tous les endpoints en anglais et chercher les restes de français) ; chaînes du front hors paire `tr(...)`.
4. **FAIT** — Mobile 375 px (D12) : sur la version locale, mesurer le débordement horizontal de chaque route de `web/src/main.tsx` (`scrollWidth` contre `innerWidth`), en français, puis dix pages en anglais.
5. **FAIT** — Données et fraîcheur (B4, B5) : règle `MIN_TWO_SIDED` et choix du dernier relevé rejoués sur la base ; ce qu'affichent les pages pour un ticker européen sans options, un week-end, une base vieille de cinq jours ; clés des caches `lru_cache`.

Avec jugement (modèle de la session) :

6. **FAIT** — Portefeuille et risque : book de démonstration, VaR et ES, mélange EUR/USD, stress, identité du P&L explain.
7. **FAIT** — Résultats reproduits (A3) : chaque ligne du tableau du README et de `ReplicatedResults.tsx` relancée et comparée à ce qui est affiché (Moreira-Muir, DeMiguel, Derman-Kamal, €STR et SOFR).
8. **FAIT** — Le Cours : chaque chiffre des six leçons recalculé depuis `api/routers/learn.py`, quiz, vocabulaire expliqué avant d'être utilisé.
9. **FAIT** — Recruteur pressé : sur le site en ligne, desktop 1280 en français puis mobile 375 en anglais : écran de chargement, vue d'ensemble, parcours `?tour`, À propos ; chaque preuve affichée est-elle vraie ?

S'il reste du budget : contre-vérifier les trois derniers tests de `test_review_vanilla.py` (ajoutés par un workflow arrêté en route) et recalculer les montants du lot portefeuille.

## Rendu

Complète `REVUE_2026-12-04.md` dans ses quatre parties existantes (bugs, écarts A1 à E14, risques, avis), en gardant la distinction entre ce qui est contre-vérifié et ce qui ne l'est pas, et en mettant à jour la liste « Non examinés ». Ne signale rien sans scénario concret ; ne recopie aucun chiffre sans l'avoir relancé ; dis ce que tu n'as pas pu vérifier. Termine par le message de commit.

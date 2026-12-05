# Argus — pricing, risque et recherche quantitative

[![Tests](https://github.com/Camille-Auvity/argus/actions/workflows/tests.yml/badge.svg)](https://github.com/Camille-Auvity/argus/actions/workflows/tests.yml)

**[Ouvrir la version en ligne](https://camille-auvity.github.io/argus/)** · **[Parcours guidé en quatre pages](https://camille-auvity.github.io/argus/?tour)** · [Cours pour débutants](https://camille-auvity.github.io/argus/learn) · [Méthodologie](docs/METHODOLOGIE.md) · [Methodology (English)](docs/METHODOLOGY.md)

Conçu et développé par **Camille Auvity**, étudiant à l'EDHEC Business School ([GitHub](https://github.com/Camille-Auvity) · [LinkedIn](https://www.linkedin.com/in/camille-auvity/)).

Argus price des dérivés actions, de taux, de change et de crédit, mesure le risque d'un portefeuille et reproduit des résultats de recherche publiés, sur des données de marché réelles (US et Europe) rafraîchies toutes les heures en semaine. Le moteur est en Python (numpy, scipy) ; la version en ligne n'a pas de serveur : tout le moteur tourne dans le navigateur grâce à Pyodide. Chaque modèle est documenté avec ses formules et testé contre une référence publiée : **516 tests**.

## Résultats publiés reproduits

| Résultat | Référence | Valeur obtenue | Méthodologie |
|---|---|---|---|
| Portefeuille à volatilité pilotée, facteur marché 1926-2015 | Moreira et Muir (2017), Tableau I | α = 4,9 % par an · β = 0,60 · appraisal ratio 0,33 | §18.3 |
| VIX recalculé depuis la chaîne d'options SPY | CBOE, livre blanc du VIX | écart médian 0,48 point avec ^VIX (35 jours, 12/10 → 04/12/2026) | §12.3 |
| Strike de variance par réplication du smile Heston | Heston (1993) ; Carr et Madan (1998) | égal à la variance espérée Heston à 10⁻⁴ près | §12.2 |
| Erreur de couverture delta discrète | Derman et Kamal (1999) | écart-type ≈ √(π/4) · vega · σ / √N, en 1/√N | §19.2 |
| Moyennes composées €STR et SOFR recalculées depuis les fixings | BCE et Fed de New York, valeurs publiées | écart ≤ 5·10⁻⁸ (arrondi de publication) | §21.10 |

Et parmi les valeurs de référence vérifiées par les tests : l'exemple de Hull pour Black-Scholes (4,76 / 0,81), les 24 barrières de la table de Haug à 10⁻⁴, le put américain de Longstaff et Schwartz (2001) à 4,49 par l'arbre (4,478 dans l'article, à 50 dates d'exercice par an), les cinq FRA de la table 22.1 de Henrard date par date. La liste complète est dans la section [Validation](#validation-tests) et au §24 de la méthodologie.

## Ce que couvre la plateforme

- **Pricing** : options vanille et américaines (Black-Scholes, arbre binomial, Monte Carlo, Longstaff-Schwartz), barrières, digitales, asiatiques, cliquets, autocalls Phoenix, avec les grecques partout.
- **Volatilité** : smile implicite sur les chaînes d'options, surfaces SVI à arbitrage pénalisé (papillon, calendrier, borne de Lee dans les ailes ; violations restantes affichées), volatilité locale de Dupire, Heston calibré, swaps de variance et VIX recalculé.
- **Taux et change** : courbes zéro-coupon USD et EUR, conventions de marché, FRA, caps, floors et swaptions (Black, Bachelier, SABR, ZABR), CMS, Hull-White (swaptions bermudéennes, obligations callables, OAS), €STR et SOFR, options de change Vanna-Volga.
- **Crédit** : CDS (pricing, unwind, base avec les obligations) et modèle de Merton.
- **Portefeuille** : un livre de tous ces produits, VaR et expected shortfall, stress tests en revalorisation complète, P&L explain ; allocation moyenne-variance avec estimateurs robustes.
- **Recherche et théorie** : portefeuilles volatility-managed sur les facteurs Fama-French depuis 1926, laboratoires de réplication, couverture, calcul stochastique, Girsanov, P et Q.
- **Cours** : les options pas à pas pour qui part de zéro, en cinq leçons (payoff et prime, prix sans arbitrage dans l'arbre, Black-Scholes décomposé, volatilité implicite par dichotomie, grecques et couverture en delta), toutes calculées sur un vrai call SPY coté le jour même, puis une sixième sur les taux (actualisation, bootstrap de la courbe du Trésor, duration et convexité d'une obligation au pair).

## Démarrage

Prérequis : Python 3.11+ et Node.js (`brew install node`).

```bash
pip install -r requirements.txt
```

```bash
cp .env.example .env
```

Renseigner `ANTHROPIC_API_KEY` dans `.env` (nécessaire uniquement pour le scoring de sentiment).

```bash
python scripts/refresh.py --force
```

```bash
python run.py
```

`run.py` installe et construit l'interface web si besoin, puis sert toute la plateforme sur http://localhost:8000. La documentation interactive de l'API est sur http://localhost:8000/docs. Pour développer avec rechargement à chaud (API sur :8000, interface sur :5173) :

```bash
python run.py --dev
```

```bash
python -m pytest
```

## Version en ligne (GitHub Pages)

Le site public fonctionne **sans serveur** : l'application FastAPI et tout le moteur Python tournent dans le navigateur du visiteur grâce à [Pyodide](https://pyodide.org), c'est-à-dire Python compilé en WebAssembly.

| Élément | Rôle |
|---|---|
| `.github/workflows/pages.yml` | Chaque heure en semaine : récupère la base déjà publiée, rafraîchit marchés, taux et news, score le sentiment avec Claude (clé dans le secret `ANTHROPIC_API_KEY`), exporte, construit et déploie le site. |
| `scripts/seed_history.py` | `export` écrit dans `seed/` l'historique construit en local : news notées (par exemple après un rattrapage) et surfaces de volatilité quotidiennes ; `import`, lancé par le workflow, les ajoute à la base publiée sans rien remplacer. |
| `scripts/export_static.py` | Copie allégée de la base (dernier snapshot d'options utilisable et complet, 90 jours de news, aucune position personnelle) archive du code Python (octet pour octet identique tant que le code ne change pas) et roues FastAPI/Starlette copiées depuis PyPI au moment du build, dans `web/public/engine/` ; signale un site sans options ou un snapshot incomplet (`warnings` du manifeste). |
| `scripts/check_database.py` | Contrôle la base publiée que le workflow télécharge (SQLite intact, historique de prix) : sinon la publication s'arrête et le site en ligne reste tel quel. |
| `web/src/engine/` | Web worker qui charge Pyodide, numpy, scipy, pandas et FastAPI (roues servies par le site, PyPI en secours ; liste épinglée dans `pypi-packages.json`), puis sert les appels de l'interface. Un fichier qui répond en erreur ou ne répond pas affiche un message et un bouton « Réessayer ». |
| `api/browser.py` | Passe chaque requête à l'application FastAPI sans réseau ni threads. |

**Différences avec la version locale** :
- les données sont mises à jour par le workflow, et non à la demande ;
- le scoring du sentiment se fait dans le workflow ;
- le portefeuille de chaque visiteur est enregistré dans son propre navigateur.

Le premier chargement transfère environ 35 Mo (mesuré le 5 décembre 2026, compression comprise), dont 28 Mo pour Python, numpy, scipy et pandas servis par le CDN de Pyodide et 4 Mo pour la base de données ; le tout est mis en cache ensuite. La base et le code sont versionnés par leur hash : après une publication horaire, seul ce qui a changé est retéléchargé (la base, 4 Mo ; le code seulement s'il a changé).

La CI lance la suite deux fois : avec les dernières versions des bibliothèques, et avec celles que le site exécute dans le navigateur (`constraints-pyodide.txt` : numpy 1.26, scipy 1.12, pandas 2.2).

Pour tester la version statique en local :

```bash
python scripts/export_static.py
```

```bash
cd web && npm run build:static
```

Le site est alors généré dans `web/dist/`, prévu pour être servi sous `/argus/`.

## Documentation

La documentation technique complète, avec toutes les formules, est dans [docs/METHODOLOGIE.md](docs/METHODOLOGIE.md). Elle couvre les conventions, les courbes et le bootstrap, les obligations et futures, Black-Scholes et ses grecques, l'arbre CRR, Monte Carlo et Longstaff-Schwartz, les barrières (Reiner-Rubinstein, BGK), les autocalls, les digitales, asiatiques et cliquets, le smile, les données et le sentiment. Le même fichier s'affiche dans la plateforme (menu « Documentation »), avec les formules mises en forme. Sa traduction anglaise, [docs/METHODOLOGY.md](docs/METHODOLOGY.md), s'affiche quand le site est en anglais.

**Langues.** Le site est en anglais par défaut ; le français se choisit dans le menu secret (trois clics sur le logo ou taper « argus ») ou avec `?lang=fr`. Les textes de l'interface sont écrits en paires inline `tr("français", "English")` (`web/src/lib/i18n.tsx`) ; les textes renvoyés par l'API restent en français dans le code et sont traduits à la sortie par un middleware (`api/i18n.py`), selon l'en-tête `X-Lang` ou le paramètre `_lang=en` de la version statique.

## Architecture : 4 couches découplées

```
qplat/
├── core/conventions.py   conventions de calendrier / day count / conversions de taux
├── curves/               RateCurve (Flat, Interpolated, Shifted) + bootstrap
├── instruments/          conteneurs de données purs (ne se pricent pas)
├── pricers/              méthodes de pricing, interface commune price + 5 grecques
├── models/               Heston (Lewis, calibration, MC), surface SVI à arbitrage pénalisé, volatilité locale de Dupire
├── risk/                 portefeuille : valorisation, grecques agrégées, stress tests, VaR, explication du P&L
├── analytics/            smile de volatilité implicite + explain.py (étapes intermédiaires de chaque méthode)
└── data/                 SQLite, fetchers marché/taux/news, sentiment Claude, jobs de refresh
api/                      backend FastAPI : routes REST /api/*, schémas pydantic, caches
web/                      frontend React + TypeScript (Vite, ECharts, TanStack Query, KaTeX)
docs/                     documentation technique (formules) ; DONNEES_BLOOMBERG.md : données à récupérer sur un terminal
run.py                    lanceur (build du frontend + serveur)
scripts/refresh.py        point d'entrée du scheduler (cron)
tests/                    516 tests (moteur, modèles, risques, données, API)
```

1. **Moteur** (`instruments`, `pricers`, `curves`) : numpy/scipy uniquement. Aucune dépendance à l'affichage ni au stockage.
2. **Données** (`qplat/data`) : les fetchers écrivent dans SQLite ; l'API ne fait que lire (sauf les boutons « Actualiser » et « Scorer »).
3. **Interface** : une API FastAPI expose le moteur et la base ; un frontend React l'appelle.
   - **API** (`api/`) : chaque route valide ses entrées avec pydantic. Les résultats de pricing sont mis en cache sur le couple (requête, version de la courbe), et les courbes sur leurs quotes.
   - **Frontend** (`web/`) : TanStack Query met en cache les réponses et les formulaires recalculent automatiquement avec un délai (debounce). Les graphiques ECharts suivent le thème clair ou sombre, avec une palette validée pour le daltonisme.
4. **Orchestration** : `scripts/refresh.py` est lancé par cron. À chaque passage, il ne rafraîchit que les sous-jacents dont le marché est ouvert (US : 9h30-16h New York ; EU : 9h-17h30 Paris). `--force` lève ce filtre.

## Moteur de pricing

**Séparation instrument / pricer.** Un `EuropeanOption` porte le contrat et les paramètres de marché (spot, vol, taux, dividende). Les pricers (`BlackScholesPricer`, `BinomialTreePricer`, `MonteCarloPricer`…) le reçoivent et exposent tous `price`, `delta`, `gamma`, `vega`, `theta`, `rho`, `greeks()`. Le même objet se price donc par trois méthodes sans aucune duplication.

```python
from qplat.instruments import EuropeanOption, AmericanOption
from qplat.pricers import BlackScholesPricer, BinomialTreePricer, MonteCarloPricer

opt = EuropeanOption(spot=42, strike=40, expiry=0.5, rate=0.10, vol=0.20)
for pricer in (BlackScholesPricer(), BinomialTreePricer(), MonteCarloPricer()):
    print(pricer.name, pricer.greeks(opt).scaled())
```

**Grecques.** `BlackScholesPricer` utilise les formules fermées. Tous les pricers numériques héritent de `FiniteDifferencePricer`, qui implémente une seule fois les grecques par bump-and-reprice (différences centrées). Les pricers Monte Carlo réutilisent la même graine à chaque bump (common random numbers), sans quoi les grecques seraient inexploitables.

| Produit | Méthodes |
|---|---|
| Vanille européenne | Black-Scholes-Merton fermé, arbre CRR, Monte Carlo (antithétique) |
| Vanille américaine | arbre CRR avec exercice anticipé, Longstaff-Schwartz (régression polynomiale) |
| Courbe de taux | bootstrap dépôts + par swaps/par bonds, interpolation linéaire sur zéro ou log-linéaire sur DF |
| Obligations | prix plein/pied de coupon, couru, YTM, durations, convexité, DV01 |
| Futures | future action (cost of carry), future obligataire mono-livrable avec facteur de conversion |
| Barrière | Reiner-Rubinstein fermé (+ correction Broadie-Glasserman-Kou en observation discrète), Monte Carlo (pont brownien en continu) |
| Digitale | cash- et asset-or-nothing fermés, Monte Carlo, réplication par call spread, correction de smile |
| Asiatique | géométrique fermée exacte, approximation de Lévy (arithmétique), Monte Carlo avec la géométrique en variable de contrôle |
| Cliquet | floor/cap locaux et globaux : somme de call spreads forward en formule fermée, Monte Carlo avec floor global |
| Autocall Phoenix/Athena | Monte Carlo : coupon mémoire, probas de rappel, proba de perte, durée de vie espérée, coupon au pair |

Chaque page de pricing porte un encart « D'où viennent ces chiffres ? » : origine de chaque paramètre (marché avec sa date, estimé, saisi, contrat, modèle, hypothèse), calcul refait avec les nombres du moment, réglages et limites de chaque méthode, contrôles croisés (parités, bornes, accord entre méthodes).

**Courbe de taux.** Les instruments acceptent `rate=0.04` ou `rate=<RateCurve>`. Black-Scholes utilise le taux zéro à l'échéance. L'arbre et les Monte Carlo utilisent les forwards de la courbe pas à pas. Rho correspond à un shift parallèle de la courbe.

## Modèles de volatilité et gestion des risques

- **Heston** : pricer semi-analytique (formule de Lewis), calibré en environ 0,3 s sur la partie liquide du smile (erreur moyenne de l'ordre d'un point de vol sur SPY), et simulation pour les exotiques.
- **Surface SVI et Dupire** : une tranche SVI par échéance, avec des pénalités de non-arbitrage (papillon et calendrier), une surface implicite interpolée en variance totale, puis la volatilité locale de Gatheral-Dupire et sa simulation. La surface s'affiche en carte ou en 3D, et son historique quotidien (vol ATM à maturité constante, skew, pente, surface à une date passée et sa variation) se construit à chaque rafraîchissement des options.
- **Exotiques comparés** : la même barrière, le même autocall, la même digitale, asiatique et cliquet pricés sous Black-Scholes, Heston et volatilité locale, pour mesurer le risque de modèle.
- **Swaps de variance et de volatilité** : strike juste par réplication statique sur la surface SVI (contribution de chaque strike), formule du VIX sur les strikes cotés et VIX recalculé contre le VIX officiel, comparaison Black-Scholes / Heston / volatilité locale, convexité du swap de vol, valeur et vega d'un swap en cours de vie, prime de risque de variance sur 2 ans.
- **Options de taux et de change** : caps et floors (Black-76 ou Bachelier) sur les courbes USD et EUR, avec parité, strike ATM, vol plate implicite, DV01, vega et détail des caplets ; options EUR/USD en Garman-Kohlhagen (deux rhos, deltas spot / forward / ajusté de la prime), smile construit sur ATM, risk reversal et butterfly 25Δ (butterfly de smile à la Clark, interpolation Vanna-Volga, densité risque-neutre).
- **SABR** : formule de Hagan, α déduit de la vol ATM, effet des paramètres et backbone, densité, Monte Carlo de contrôle ; calibration sur le smile réel des options actions ; swaptions valorisées sur le smile SABR ; ZABR (vol de vol en z^γ) résolu par caractéristiques pour tout γ, et smile sans arbitrage par EDP sur la vol locale effective, comparé à la densité négative de Hagan.
- **Hull-White** : modèle à un facteur calé exactement sur la courbe (G1++), swaptions européennes en formule fermée (Jamshidian), swaptions bermudéennes par arbre trinomial avec frontière d'exercice, calibration sur la rangée co-terminale et effet du retour à la moyenne.
- **Obligations callables et puttables** : arbre de Hull-White calé sur la courbe et sur les swaptions co-terminales des dates d'exercice, valeur de l'option, OAS à partir d'un prix de marché, duration et convexité effectives (convexité négative de la callable), frontière d'exercice, rendements à chaque date et rendement au pire.
- **Swaptions** : Black-76 et Bachelier, règlement en swap ou en cash, vols implicites, et caps contre swaptions dans un modèle de marché Libor.
- **CMS et convexité** : coupon CMS ajusté par réplication sur le smile des swaptions (normal, Black ou SABR, modèle linéaire du taux swap terminal), caplets et floorlets CMS, Libor in arrears (réplication contre formule de Black), spread options CMS en Bachelier avec profil de corrélation et Monte Carlo de contrôle.
- **FRA et calendriers** : dates de marché (spot, fixing, *modified following*, fin du dépôt de l'index), forward, règlement et réplication ; jours fériés par devise et par bourse, échéanciers avec périodes irrégulières (stubs), et les treize bases de calcul du guide de conventions de Henrard (30E/360 ISDA, ACT/365L, ACT/ACT ICMA, BUS/252…).
- **€STR, SOFR et OIS** : fixings quotidiens de la BCE et de la Fed de New York, moyennes composées et index officiels recalculés à partir des fixings (écart à l'arrondi de publication près), OIS au pair ou déjà en vie (fixings passés, pont jusqu'à aujourd'hui, puis courbe), futures 1M et 3M avec ajustement de convexité de Hull-White, conventions OIS et spreads de fallback ISDA du LIBOR.
- **Crédit** : bootstrap d'une courbe d'intensité de défaut à partir de spreads CDS (jambes façon ISDA), spread au pair, upfront, CS01, IR01, sensibilité au recouvrement, jump-to-default ; unwind d'une position (RPV01, décomposition du P&L) ; base CDS-obligation (z-spread, asset swap, PECS, montage) ; modèle de Merton calibré sur la capitalisation, la vol action et le bilan (distance au défaut, probabilité de défaut, spread, courbe CDS implicite, vol implicite d'un CDS de marché).
- **Cours : les options pas à pas** (page `/learn`) : cinq leçons qui suivent un call SPY à la monnaie à environ 3 mois, choisi dans la dernière chaîne d'options. Payoff et prime au prix coté ; réplication dans l'arbre à une période et espérance « naïve » sous une probabilité réelle, égale au prix seulement en p = π ; convergence de l'arbre CRR vers Black-Scholes, puis la formule décomposée (d₁, d₂, N(d₁), N(d₂), jambes action et cash) ; volatilité implicite par dichotomie, étape par étape, comparée à la volatilité réalisée, et smile de l'échéance ; grecques vérifiées par réévaluation complète et journée du vendeur couvert en delta (gamma contre theta, point mort σ√dt). Une sixième leçon passe aux taux : les deux premiers barreaux du bootstrap de la courbe du Trésor refaits à la main, une obligation au pair actualisée flux par flux, son prix face à un choc de rendement comparé à la duration et à la convexité. Chaque leçon s'ouvre sur sa question et ses objectifs et se termine par un « À retenir » et une question pour se tester.
- **Théorie appliquée** (cours de finance en temps continu) : réplication sur l'arbre binomial (Δ, B et π à chaque nœud, autofinancement, scénario du market maker, exemple exact du cours) ; couverture dynamique en delta (erreur en 1/√N, indépendance du drift, gamma contre theta, vol réalisée vs implicite) et backtest d'un call SPY vendu au VIX couvert chaque jour ; calcul stochastique vérifié numériquement (variations totale et quadratique, sommes d'Itô, martingales) ; Girsanov et échantillonnage préférentiel, disponible comme option des pricers Monte Carlo ; loi de S_T sous la probabilité réelle P et sous la probabilité risque-neutre Q sur un vrai titre (μ par CAPM ou historique, densité risque-neutre du smile par Breeden-Litzenberger, mode, médiane, moyenne, éventail de quantiles, noyau de prix) ; taux court d'Ornstein-Uhlenbeck estimé par régression AR(1) sur les taux 3 mois depuis 1990 (USD) et 2004 (EUR), biais de petit échantillon de Kendall montré par Monte Carlo, courbe de Vasicek sous P et sous Q comparée à la courbe du marché (prime de terme) ; régression prédictive et biais de Stambaugh (simulateur du biais et de la taille du test, correction d'Amihud-Hurvich, bootstrap), appliquée au rendement du dividende du S&P depuis 1871 (données de Shiller) et au score de sentiment des news.
- **Recherche — portefeuilles volatility-managed** : réplication de Moreira et Muir (2017) sur les facteurs Fama-French quotidiens depuis 1926 (alpha, appraisal ratio, Newey-West, quintiles de volatilité, décennies, crises), versions temps réel, levier plafonné et coûts.
- **Allocation** : moyenne-variance sous contraintes sur l'univers de la plateforme (rendements en euros), shrinkage Ledoit-Wolf et James-Stein, vente à découvert bornée, LASSO / elastic-net, coûts de transaction, frontières efficientes, contributions au risque, chemin de régularisation, backtest walk-forward contre 1/N.
- **Portefeuille** : book multi-actifs en euros (actions, options, barrières, digitales, asiatiques, cliquets, autocalls, obligations, futures, CDS, caps et floors, options EUR/USD, swaps de variance ; fixings passés lus dans l'historique) avec :
  - grecques agrégées ;
  - stress tests actions × vol, taux et spreads de crédit, en revalorisation complète ;
  - CS01 et jump-to-default des CDS ;
  - VaR et ES historiques (delta-gamma) et VaR paramétrique ;
  - explication du P&L du jour.

  Un book de démonstration se charge en un clic.

## Page « Méthodes de pricing »

Elle ouvre la boîte noire de chaque méthode. Les chiffres viennent des mêmes pricers que les prix affichés partout ailleurs : `BinomialTreePricer.lattice()`, `MonteCarloPricer.lsm_diagnostics()` et `FiniteDifferencePricer.greek_breakdown()` exposent leurs étapes intermédiaires au lieu de les recoder à côté.

| Onglet | Ce qui est montré |
|---|---|
| Black-Scholes | calcul de d₁, d₂, N(d₁), N(d₂) et des deux termes de la formule ; densité risque-neutre de S_T avec la zone dans la monnaie |
| Arbre binomial | arbre complet nœud par nœud (spot, valeur, nœuds d'exercice), u/d/p, convergence avec N, frontière d'exercice |
| Monte Carlo | trajectoires, distribution de S_T, convergence avec intervalle de confiance à 95 %, gain des variables antithétiques |
| Longstaff-Schwartz | régression à une date choisie (nuage de points, continuation estimée, valeur d'exercice), frontière LSM comparée à celle de l'arbre |
| Grecques | repricings bumpés derrière chaque différence finie, comparés à la formule fermée |

## Conventions (fixées une fois pour toutes)

- **Temps** : fractions d'année ACT/365F depuis la date de valorisation, partout dans le moteur.
- **Taux internes** : composition continue sur cet axe. Les conventions de marché (ACT/360, semestriel, 30/360) sont converties à la frontière, à la construction des quotes ou des instruments, jamais dans un pricer (`qplat/core/conventions.py`).
- **Unités des grecques** : dérivées brutes (vega et rho pour 1.00, theta par an). `Greeks.scaled()` donne les unités desk : vega/rho pour 1 %, theta par jour.

## Validation (tests)

- Black-Scholes : exemple de Hull (4,76 / 0,81), parité call-put, grecques fermées comparées aux différences finies.
- Convergence de l'arbre et du Monte Carlo vers Black-Scholes, y compris avec une courbe non plate.
- Put américain Longstaff-Schwartz (2001) : S=36, K=40 → 4,49 par l'arbre (exercice à tout instant, 2 000 pas) et 4,48 par LSM (50 dates d'exercice par an, comme le 4,478 du tableau 1 de l'article).
- Barrières : les 24 valeurs de la table de Haug retrouvées à 1e-4, parité in/out, MC contre formule fermée.
- Digitales, asiatiques, cliquets : valeurs de Haug, parités, limite de Kemna-Vorst, variable de contrôle, formule fermée du cliquet contre Monte Carlo, delta nul du cliquet.
- Bootstrap : chaque quote est repricée à 1e-10, une obligation au pair price à 100.
- Autocall : cas dégénérés (zéro-coupon, forward prépayé, rappel certain), signes des grecques.
- ZABR : formule fermée SABR retrouvée pour γ = 1, EDP à densité positive, masse et moyenne conservées.
- Hull-White : courbe du jour reprise par la formule fermée et par l'arbre, Jamshidian et options sur zéro-coupon contre Monte Carlo du taux court, limite de Ho-Lee, bermudéenne ≥ européennes, calibration aller-retour.
- €STR et SOFR : moyennes composées 1M et 3M de la BCE et 30 et 90 jours de la Fed de New York retrouvées à partir des fixings réels, index sur un an, OIS de valeur nulle au pair, convexité des futures de Hull-White contre Monte Carlo.
- Obligations callables : une seule date de call = obligation moins le call de Jamshidian, limite sans volatilité = rachat optimal déterministe, OAS = z-spread sans option, duration effective = duration de la courbe.
- Conventions de marché : exemples du guide de Henrard (ACT/ACT ISDA, reports, fin de mois) et les cinq FRA de sa table 22.1, date par date.
- CMS : réplication contre formules fermées (Bachelier, Black, Libor in arrears), parité caplet − floorlet sur trois smiles, spread option contre Monte Carlo.
- Données : aller-retour SQLite, idempotence des news, pipeline de sentiment avec un client Claude simulé.

## Données

| Donnée | Source | Table |
|---|---|---|
| Spot (2 ans de clôtures + dernier cours), secteur, dividend yield | yfinance | `spot_prices`, `tickers` |
| Chaînes d'options (9 échéances visées, de 7 jours à 18 mois ; 8 ou 9 par relevé) | yfinance | `option_quotes` |
| Par yields Treasury 1M → 30Y (USD) | CSV quotidien du Trésor américain, repli FRED puis yfinance | `rate_quotes` (`quote_type=par`, bootstrappés) |
| Taux 3 mois depuis 1990 (USD) et 2004 (EUR) | Trésor américain, BCE (une fois par semaine) | `short_rates` |
| Indice S&P mensuel depuis 1871 : prix, dividendes, bénéfices | Robert Shiller, shillerdata.com (une fois par semaine) | `shiller_monthly` |
| Courbe zéro souverains AAA zone euro 3M → 30Y (EUR) | API de données BCE (sans clé) | `rate_quotes` (`quote_type=zero`, utilisés directement) |
| News | Yahoo Finance RSS, édition FR pour les titres européens (+ Alpha Vantage si clé) | `news` |
| Sentiment | Claude (`claude-opus-5-5`, effort `low`, sortie JSON contrainte) | `sentiment` |

Sous-jacents par défaut : SPY, QQQ, AAPL, MSFT, NVDA (US) et Euro Stoxx 50, CAC 40, LVMH, TotalEnergies, Airbus, Sanofi, ASML, SAP (EU). La liste se modifie via `QPLAT_TICKERS` ; le marché est déduit du suffixe Yahoo (`.PA`, `.DE`, `.AS`…). Chaque sous-jacent est pricé par défaut avec la courbe de sa devise.

Le smile n'utilise pas l'IV du fournisseur. Il est recalculé par le solveur interne (Brent) à partir des mids bid/ask OTM, avec le taux zéro de la courbe bootstrappée.

## Rafraîchissement automatique (cron)

Entrée installée dans la crontab (heure de Paris, toutes les 15 min en semaine de 8h à 22h45) :

```
*/15 8-22 * * 1-5 "/Users/camilleauvity/Desktop/Projet Quant/scripts/cron_refresh.sh"
```

`scripts/cron_refresh.sh` appelle `scripts/refresh.py` et écrit dans `logs/refresh.log`. Chaque job est aussi journalisé dans la table `refresh_log`, dont la date du dernier passage s'affiche dans la barre latérale de la plateforme. Le scoring de sentiment traite au plus 100 news par passage.

**Rétention des données** (appliquée automatiquement après chaque rafraîchissement des options) :
- chaînes d'options : tous les snapshots des 7 derniers jours, puis le dernier snapshot de chaque jour par sous-jacent ;
- journal des tâches : 90 jours.

Pour l'appliquer à la main et récupérer l'espace disque :

```bash
python scripts/maintenance.py --vacuum
```

## Simplifications assumées (pistes d'évolution)

- Volatilité plate par pricer : pas encore de surface de vol locale/stochastique calibrée sur le smile.
- Yahoo ne diffuse pas d'options européennes : le smile n'est disponible que pour les sous-jacents US.
- Calendriers de jours fériés calculés par règle (TARGET, Fed, NYSE, Euronext), sans demi-séances ; échéanciers datés pour les FRA, les caps et les obligations du portefeuille.
- Future obligataire sans option de livraison (CTD) ni ajustement de convexité futures/forwards.
- Pas d'hébergement en ligne : la plateforme est conçue pour tourner en local.

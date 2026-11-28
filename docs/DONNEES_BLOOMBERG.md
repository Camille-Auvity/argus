# Données à récupérer sur un terminal Bloomberg

Liste de travail pour une séance en salle Bloomberg. Chaque bloc comble un trou de la plateforme : aujourd'hui, ces données ne sont pas diffusées gratuitement et sont soit absentes, soit saisies à la main.

> **Licence.** Les données d'un terminal sont réservées à l'usage de l'utilisateur. Leur rediffusion est en général interdite. Elles restent donc **dans la base locale** (`data/`, jamais publiée), et non dans le dépôt GitHub ni sur le site en ligne. Vérifier les conditions de l'école avant de publier quoi que ce soit, même un résultat dérivé.

**Méthode** : Excel avec le module Bloomberg (`BDH` pour un historique, `BDP` pour une valeur, `BDS` pour un tableau), puis export en CSV (une ligne par date, une colonne par champ). Les noms de champs ci-dessous sont les plus courants. À vérifier sur le terminal avec `FLDS` (recherche de champ) avant de lancer un gros export.

**Univers** : SPY US Equity, QQQ US Equity, AAPL US Equity, MSFT US Equity, NVDA US Equity, SX5E Index, CAC Index, MC FP Equity, TTE FP Equity, AIR FP Equity, SAN FP Equity, ASML NA Equity, SAP GY Equity.

---

## 1. Vol implicite historique (priorité haute)

**Ce que ça débloque** : l'historique de la surface sur 10 ans ou plus (aujourd'hui, quelques semaines seulement), la prime de variance et la dynamique du skew sur des crises (2008, 2020, 2022), et les mêmes graphiques pour les sous-jacents européens.

- `BDH(ticker, champs, "2010-01-01", "", "Per=D")` sur tout l'univers.
- Champs : vol à moneyness fixe, pour 1 mois, 3 mois, 6 mois et 12 mois :
  - `30DAY_IMPVOL_100.0%MNY_DF`, `3MTH_IMPVOL_100.0%MNY_DF`, `6MTH_IMPVOL_100.0%MNY_DF`, `12MTH_IMPVOL_100.0%MNY_DF` (ATM) ;
  - mêmes maturités à 80 %, 90 %, 95 %, 105 %, 110 % et 120 % : `3MTH_IMPVOL_90.0%MNY_DF`, etc. ;
  - `PX_LAST` pour le spot du jour.
- Aussi : `VIX Index` et `V2X Index` (VSTOXX), `PX_LAST` depuis 2000.

Format attendu : `date, ticker, maturite, moneyness, vol`.

## 2. Surfaces et chaînes d'options européennes (priorité haute)

**Ce que ça débloque** : surface SVI, vol locale, Heston et pricing des exotiques sur la moitié européenne de l'univers. Yahoo ne fournit aucune option européenne.

- Écran `OMON` (chaîne d'options) : exporter, pour chaque sous-jacent européen, strike, échéance, type (call/put), bid, ask, dernier prix et volume. Garder les échéances jusqu'à 2 ans et les strikes de 70 % à 130 % du spot.
- Écran `OVDV` (surface de vol) : export de la grille moneyness × maturité, pour comparer avec notre SVI.
- Une photo suffit pour commencer. Plusieurs dates (une par semaine, par exemple) donnent un historique.

Format attendu : celui de la table `option_quotes` : `asof, ticker, expiry, strike, option_type, bid, ask, last, volume, open_interest, spot`.

## 3. Volatilité EUR/USD (priorité moyenne)

**Ce que ça débloque** : le vrai smile de change pour Vanna-Volga, au lieu du risk reversal et du butterfly saisis à la main.

- Tickers par maturité (1W, 1M, 2M, 3M, 6M, 1Y, 2Y) :
  - ATM : `EURUSDV1M Curncy`, `EURUSDV3M Curncy`, … ;
  - risk reversal 25Δ : `EURUSD25R1M Curncy`, … ;
  - butterfly 25Δ : `EURUSD25B1M Curncy`, … ;
  - éventuellement 10Δ : `EURUSD10R1M Curncy`, `EURUSD10B1M Curncy`.
- `BDH` en `PX_LAST` depuis 2010.

## 4. Spreads de CDS (priorité moyenne)

**Ce que ça débloque** : de vraies courbes de crédit au lieu des courbes types, et la comparaison avec le spread implicite du modèle de Merton sur les mêmes émetteurs.

- Émetteurs : Apple, Microsoft, Nvidia, LVMH, TotalEnergies, Airbus, Sanofi, SAP, ASML, plus les indices iTraxx Europe Main et CDX IG.
- Maturités 1, 2, 3, 5, 7 et 10 ans, senior, en `PX_LAST` (spread en points de base).
- Trouver les tickers avec l'écran `CDSD` ou la recherche de l'émetteur (de la forme `<émetteur> CDS USD SR 5Y D14 Corp`).
- Historique quotidien depuis 2015 si possible ; sinon une photo de la courbe.

## 5. Vols de caps, floors et swaptions (priorité moyenne)

**Ce que ça débloque** : la page Caps sans saisie manuelle, et une calibration de modèle de taux (Hull-White) sur des prix de marché.

- Écran `VCUB` : export des vols de caps (ATM, par maturité 1 à 10 ans) et du cube de swaptions (expiry × ténor), en USD (SOFR) et en EUR (€STR / Euribor).
- Noter la convention de vol : normale (Bachelier, en pb) ou lognormale (Black).

## 6. Dividendes (priorité basse)

**Ce que ça débloque** : des dividendes discrets dans les pricers (aujourd'hui, un rendement continu sur 12 mois glissants).

- Écran `DVD` : historique et dividendes annoncés pour les actions de l'univers.
- Écran `BDVD` : dividendes implicites (marché) par année pour SX5E et les grandes actions européennes.

---

Quand les CSV sont prêts, les déposer dans un dossier local hors du dépôt (par exemple `~/Bloomberg/`). Les importeurs les liront dans la base locale, sans jamais les publier.

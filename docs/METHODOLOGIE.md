# Documentation technique de QPLAT

Ce document décrit comment chaque nombre affiché par la plateforme est calculé : conventions, modèles, algorithmes, paramètres numériques et sources de données. Chaque section renvoie au fichier du code qui l'implémente.

---

## 1. Architecture

La plateforme est organisée en quatre couches, chacune ignorant le fonctionnement des autres :

| Couche | Dossier | Rôle |
|---|---|---|
| Moteur de calcul | `qplat/core`, `qplat/curves`, `qplat/instruments`, `qplat/pricers`, `qplat/models`, `qplat/credit`, `qplat/fx`, `qplat/allocation`, `qplat/research`, `qplat/theory`, `qplat/risk`, `qplat/analytics` | Conventions, courbes de taux, instruments, méthodes de pricing. Python pur (numpy, scipy). |
| Données | `qplat/data` | Téléchargement des marchés, bilans, taux et news ; stockage SQLite ; scoring du sentiment par Claude. |
| Interface | `api/` (FastAPI), `web/` (React) | L'API expose le moteur et la base ; l'interface web l'appelle. |
| Orchestration | `scripts/refresh.py`, crontab | Rafraîchissement automatique pendant les heures de marché. |

**Version en ligne.** Sur GitHub Pages, la même application FastAPI s'exécute dans le navigateur du visiteur grâce à Pyodide (Python compilé en WebAssembly), sur une copie allégée de la base republiée chaque heure par GitHub Actions. Tous les calculs décrits dans ce document sont donc faits sur la machine du visiteur, avec le même code.

**Séparation instrument / pricer.** Un instrument (`EuropeanOption`, `BarrierOption`, `Autocallable`, `FixedRateBond`…) est un conteneur de données immuable : il ne sait pas se pricer. Un pricer reçoit l'instrument et expose la même interface : `price`, `delta`, `gamma`, `vega`, `theta`, `rho`, `greeks()`. Le même objet peut ainsi être pricé par plusieurs méthodes sans duplication.

**Traçabilité des résultats.** Chaque page de pricing (options vanille, exotiques, structurés, volatilité implicite, Heston, SVI, swaps de variance, obligations, futures, FRA, caps, swaptions, change, CDS, unwind, base, Merton, portefeuille et risques) porte un encart « D'où viennent ces chiffres ? ». Pour la saisie en cours, il donne :
- l'origine de chaque paramètre : marché (avec la date de la donnée), estimé, saisi, contrat, modèle ou hypothèse ;
- le calcul refait avec ces nombres ;
- la méthode, ses réglages réels, la façon d'obtenir les grecques, et ses limites ;
- des contrôles qui ne dépendent d'aucun modèle (parités, bornes, accord entre méthodes).

L'encart est construit par l'API à partir des mêmes objets que les prix affichés (champ `provenance` des réponses, `api/provenance*.py`), pas par un texte écrit à part. Une valeur est dite « marché » ou « estimée » quand elle est égale à celle stockée pour le sous-jacent choisi ; sinon, elle est « saisie ».

---

## 2. Conventions

*Fichier : `qplat/core/conventions.py`*

### 2.1 Temps

Toutes les durées manipulées par le moteur sont des **fractions d'année ACT/365 Fixed** mesurées depuis la date de valorisation :

$$
\tau(d_1, d_2) = \frac{d_2 - d_1}{365} \quad \text{(en jours calendaires)}
$$

Les autres conventions ne servent qu'à convertir les données de marché à l'entrée :

| Convention | Fraction d'année |
|---|---|
| ACT/365F | $\dfrac{\text{jours}}{365}$ |
| ACT/360 | $\dfrac{\text{jours}}{360}$ |
| 30/360 (US) | $\dfrac{360(Y_2-Y_1) + 30(M_2-M_1) + (D_2-D_1)}{360}$, avec $D_1 \leftarrow \min(D_1,30)$ et $D_2 \leftarrow 30$ si $D_1 = 30$ et $D_2 = 31$ |
| ACT/ACT ISDA | somme, année par année, de $\dfrac{\text{jours dans l'année}}{365 \text{ ou } 366}$ |

### 2.2 Taux

Tous les taux internes sont **composés en continu** sur l'axe ACT/365F. Les conversions utilisées :

$$
r_c = \frac{\ln(1 + R\,\tau)}{\tau} \quad \text{(taux simple } R \text{ sur une période } \tau)
$$

$$
r_c = m \ln\!\left(1 + \frac{R_m}{m}\right) \quad \text{(taux composé } m \text{ fois par an)}
$$

### 2.3 Unités des grecques

Le moteur calcule des dérivées brutes :

| Grecque | Définition | Unité moteur | Unité affichée |
|---|---|---|---|
| Delta $\Delta$ | $\partial V / \partial S$ | — | — |
| Gamma $\Gamma$ | $\partial^2 V / \partial S^2$ | — | — |
| Vega $\nu$ | $\partial V / \partial \sigma$ | pour 1,00 de vol | pour 1 % ($\nu/100$) |
| Theta $\Theta$ | $\partial V / \partial t$ (le temps passe) | par an | par jour ($\Theta/365$) |
| Rho $\rho$ | $\partial V / \partial r$ (shift parallèle de la courbe) | pour 1,00 de taux | pour 1 % ($\rho/100$) |

### 2.4 Calendriers et échéanciers

*Fichier : `qplat/core/calendars.py`*

Les jours fériés sont calculés par règle (algorithme de Pâques, « 3e lundi »…), sans source externe :

| Calendrier | Usage | Particularités |
|---|---|---|
| TARGET | paiements en EUR | 1er janvier, Vendredi saint, lundi de Pâques, 1er mai, 25 et 26 décembre |
| FED | paiements en USD | un férié du dimanche passe au lundi, celui du samedi n'est pas déplacé ; le Vendredi saint est ouvré |
| NYSE | séances US | un férié du samedi ferme le vendredi (sauf le 1er janvier) ; Vendredi saint fermé ; Columbus Day et Veterans Day ouverts |
| EURONEXT | séances Paris | mêmes fériés que TARGET |

**Report** d'une date non ouvrée :
- *following* : jour ouvré suivant ;
- *modified following* : idem, sauf si l'on change de mois, auquel cas on recule ;
- *preceding* : jour ouvré précédent.

**Spot** : 2 jours ouvrés après la négociation. **Fin de mois** : un tenor compté depuis le dernier jour ouvré d'un mois tombe sur le dernier jour ouvré du mois d'arrivée.

**Où c'est utilisé** : FRA, caps et floors du portefeuille (échéancier à rebours, *modified following*), obligations du portefeuille (paiement *following*, coupon plein), heures d'ouverture des marchés. Les pricers par maturité en années, les CDS et le bootstrap gardent un échéancier régulier. Pas de demi-séances ; toutes les bourses européennes suivent le calendrier de Paris.

**Cas limites.** Une jambe d'une seule période garde le côté de stub demandé (« longue à la fin » reste `long_end`, et ACT/ACT ICMA prend la formule du stub de fin). TARGET était fermé le 31 décembre 2001, jour de fermeture exceptionnel de la bascule vers l'euro.

### 2.5 Conventions de marché complètes

*Fichiers : `qplat/core/conventions.py`, `qplat/core/calendars.py` ; référence : Henrard, *Interest Rate Instruments and Market Conventions Guide*, édition post-Libor, chapitres 4, 5, 20 et 22*

**Bases de calcul.** Les treize bases du guide (définitions ISDA 2006, 4.16, et règle ICMA 251). Les méthodes 30/360 calculent toutes

$$
\frac{360(Y_2-Y_1) + 30(M_2-M_1) + (D_2-D_1)}{360}
$$

et ne diffèrent que par l'ajustement des jours :

| Base | Ajustement ou formule |
|---|---|
| 1/1 | toujours 1 |
| 30/360 (US, *bond basis*) | $D_1 = 31 \to 30$ ; $D_2 = 31 \to 30$ si $D_1 \in \{30, 31\}$ ; option fin de mois : fin février à fin février compte 30 à 30 |
| 30E/360 (*Eurobond basis*) | tout 31 devient 30 |
| 30E/360 ISDA | dernier jour du mois en $D_1 \to 30$ ; $D_2 = 31$, ou fin février hors échéance, $\to 30$ |
| 30E+/360 | $D_1 = 31 \to 30$ ; $D_2 = 31 \to$ le 1er du mois suivant |
| ACT/360, ACT/365F | jours réels sur 360 ou 365 |
| ACT/365A | jours sur 366 si un 29 février tombe dans $(d_1, d_2]$, sinon 365 |
| NL/365 | jours moins les 29 février de $(d_1, d_2]$, sur 365 |
| ACT/365L | coupon : jours sur 366 si l'année de fin du coupon $d_3$ est bissextile ; coupon annuel : si un 29 février tombe dans $(d_1, d_3]$ |
| ACT/ACT ISDA | chaque jour compte $1/365$ ou $1/366$ selon son année |
| ACT/ACT ICMA | $\text{Adjustment}/\text{Freq}$, voir ci-dessous |
| BUS/252 | jours ouvrés de $[d_1, d_2)$ dans un calendrier, sur 252 |

Pour ACT/ACT ICMA, un coupon régulier vaut $1/\text{Freq}$ quelle que soit sa longueur en jours. Une période irrégulière est mesurée contre les périodes standard, avec $m = 12/\text{Freq}$ mois :

- courte au début : jours de la période / jours de $[d_2 - m, d_2]$ ;
- longue au début : avec $s_1 = d_2 - m$ et $s_2 = d_2 - 2m$, on ajoute 1 à jours$(d_1, s_1)$ / jours$(s_2, s_1)$ ;
- courte et longue à la fin : symétriques, à partir de $d_1 + m$ et $d_1 + 2m$.

**Report des dates.** On reprend *following*, *preceding* et *modified following* (section 2.4), et on ajoute *modified following bimensuel* : on recule aussi quand le jour ouvré suivant franchit le 15 du mois. La règle de fin de mois est celle de la section 2.4, avec la fin de mois prise au sens des jours ouvrés : en 2012, année bissextile, le 28 février n'est pas une fin de mois.

**Jambes et périodes irrégulières.** L'échéance est la date de départ plus la durée. Les autres dates sont espacées de la période, comptées à rebours depuis l'échéance quand le stub est au début, et vers l'avant depuis le départ quand il est à la fin. Un stub court dure moins d'une période ; un stub long fusionne avec la période voisine. Toutes les dates sont d'abord calculées sans report, puis reportées : un swap qui commence le 5 paie le 5 des mois intermédiaires, même si son échéance est reportée au 7.

**Dates IMM.** Ce sont les troisièmes mercredis de mars, juin, septembre et décembre. Elles bornent les périodes des futures 3 mois sur taux court.

**FRA et dépôt de l'index.** La période d'un FRA $a \times b$ va de spot $+\,a$ mois à spot $+\,b$ mois. Le dépôt sous-jacent au fixing, lui, court du début de la période au début $+\,(b-a)$ mois, reporté pour son propre compte. Les deux fins peuvent différer de plusieurs jours : la table 22.1 du guide en donne cinq cas en EUR, jusqu'à cinq jours d'écart.

**Ce que montre la page** (Courbes et obligations, onglet Calendriers et échéanciers) :
- l'échéancier, avec une durée en années et en mois, le choix du stub et huit bases, dont ACT/ACT ICMA et BUS/252 ;
- une période calculée sous les treize bases, avec la règle de chacune ;
- les exemples du guide recalculés par le moteur ;
- les marchés qui utilisent chaque base, d'après les tables 6.1, 21.1 et 23.1 du guide.

**Limites.**
- Le moteur ne valorise toujours qu'en ACT/365F (section 2.1) ; ces bases servent aux montants de coupons et aux échéanciers.
- Les écarts de composition d'un spread (*compounding*, *flat compounding*) ne sont pas traités.
- Deux coquilles du guide ne sont pas reprises : l'exemple ACT/ACT du 30/12/2011 au 02/01/2012 vaut $2/365 + 1/366 \approx 0{,}00821$ (le guide imprime « 0.8211… ») ; l'exemple de fin de mois partant du 29 avril 2011 arrive au 31 mai 2011 (le guide imprime 2012).

**30/360 US et date de négociation d'un FRA.** 30/360 US suit les règles SIA de fin février : avec la règle de fin de mois, $D_1 = 30$ si la date de départ est le dernier jour de février, et $D_2 = 30$ si les deux dates le sont ; puis $D_2 = 31 \to 30$ si $D_1 \geq 30$, et $D_1 = 31 \to 30$. La date de négociation d'un FRA tombée un jour non ouvré est reportée en *following* : un samedi 30 janvier se traite le lundi 1er février, jamais le vendredi précédent, déjà passé (comme `OIS.spot_starting` et l'échéancier).

---

## 3. Courbes de taux

*Fichiers : `qplat/curves/rate_curve.py`, `qplat/curves/bootstrap.py`, `qplat/data/market.py`*

### 3.1 Grandeurs

Une courbe est définie par ses facteurs d'actualisation $P(0,t)$. On en déduit :

$$
z(t) = -\frac{\ln P(0,t)}{t} \qquad \text{(taux zéro-coupon continu)}
$$

$$
f(t_1, t_2) = \frac{1}{t_2 - t_1} \ln\frac{P(0,t_1)}{P(0,t_2)} \qquad \text{(taux forward continu)}
$$

Le **shift parallèle** de $h$ (utilisé pour le rho et la DV01) multiplie chaque facteur d'actualisation :

$$
P^{(h)}(0,t) = P(0,t)\, e^{-h t} \quad \Longleftrightarrow \quad z^{(h)}(t) = z(t) + h
$$

Un taux constant $r$ est traité comme une courbe plate : $P(0,t) = e^{-rt}$.

### 3.2 Interpolation entre les piliers

Les piliers sont des couples $(t_k, P_k)$. Deux méthodes sont disponibles :

- **Linéaire sur les taux zéro** : $z(t)$ est interpolé linéairement entre les piliers, et extrapolé à plat au-delà. Simple, mais les forwards qui en résultent sont en dents de scie (visible sur la page « Courbes »).
- **Log-linéaire sur les facteurs d'actualisation** (méthode par défaut) : $\ln P$ est interpolé linéairement, avec le point d'ancrage $(0, 0)$. Les forwards sont alors **constants par morceaux** :

$$
f(t) = \frac{\ln P_{k} - \ln P_{k+1}}{t_{k+1} - t_k} \quad \text{pour } t \in [t_k, t_{k+1}]
$$

Au-delà du dernier pilier, le dernier forward est prolongé.

### 3.3 Bootstrap

Les quotes sont triées par maturité et résolues une par une : pour chaque quote, on cherche le facteur $P(T_k)$ qui la fait repricer exactement, compte tenu des piliers déjà fixés et de l'interpolation choisie pour les dates intermédiaires. La résolution utilise la méthode de Brent sur $P(T_k) \in [10^{-6}, 2]$ avec une tolérance de $10^{-14}$.

**Dépôt** (taux simple $R$, maturité $T$) :

$$
P(T) = \frac{1}{1 + R \cdot \tau_{acc}}, \qquad \tau_{acc} = T \times \text{base}
$$

avec base $= 365/360$ pour un dépôt monétaire ACT/360.

**Taux de swap ou rendement d'une obligation au pair** (coupon $c$, fréquence $m$, dates $t_1 < \dots < t_n = T$ construites à rebours depuis $T$, $\tau_i = t_i - t_{i-1}$) :

$$
c \sum_{i=1}^{n} \tau_i\, P(t_i) + P(t_n) = 1
$$

C'est la condition pour qu'une obligation de coupon $c$ vaille exactement 100 %.

**Nombre de périodes d'une quote de taux pair.** Le nombre de coupons est le plafond de $T \cdot f$ : les périodes sont comptées à rebours depuis la maturité et la première peut être courte. Une maturité qui n'est pas un multiple de la période n'est plus arrondie à un nombre de coupons qui en oublie un.

### 3.4 Courbe USD (Treasury)

Les données sont les *par yields* « constant maturity » publiés chaque jour par le Trésor américain (fichier CSV de l'année en cours, les mêmes séries que FRED) : 1M, 3M, 6M, 1Y, 2Y, 3Y, 5Y, 7Y, 10Y, 20Y, 30Y. Si le Trésor est indisponible, la plateforme essaie FRED, puis yfinance (^IRX, ^FVX, ^TNX, ^TYX). Une source qui a plus de 5 jours de retard sur une autre est ignorée, pour ne jamais rester bloqué sur une courbe figée.

- Maturités ≤ 6 mois (bills) : traitées comme des dépôts à taux simple sur ACT/365F (base = 1).
- Maturités ≥ 1 an : obligations au pair à coupon semestriel ($m = 2$).

### 3.5 Courbe EUR (BCE)

La BCE publie la courbe des emprunts d'État notés AAA de la zone euro, ajustée par le modèle de Svensson :

$$
z(t) = \beta_0 + \beta_1 \frac{1 - e^{-t/\tau_1}}{t/\tau_1} + \beta_2 \left(\frac{1 - e^{-t/\tau_1}}{t/\tau_1} - e^{-t/\tau_1}\right) + \beta_3 \left(\frac{1 - e^{-t/\tau_2}}{t/\tau_2} - e^{-t/\tau_2}\right)
$$

La plateforme télécharge directement les taux zéro continus (3M à 30Y) et les utilise comme piliers sans bootstrap : $P(0,t_k) = e^{-z_k t_k}$.

---

## 4. Obligations et futures

*Fichiers : `qplat/instruments/fixed_income.py`, `qplat/pricers/rates.py`*

### 4.1 Obligation à taux fixe

Nominal $N$, coupon annuel $c$, fréquence $m$, maturité $T$. Les dates de coupon sont construites à rebours depuis la maturité, avec un pas de $1/m$ :

$$
CF_i = \frac{N c}{m} \quad (i < n), \qquad CF_n = \frac{N c}{m} + N
$$

**Prix plein (dirty)** actualisé sur la courbe :

$$
P_{dirty} = \sum_{i} CF_i \, P(0, t_i)
$$

**Coupon couru**, avec $t_{next}$ la date du prochain coupon :

$$
AI = N c \left(\frac{1}{m} - t_{next}\right)
$$

**Prix pied de coupon (clean)** : $P_{clean} = P_{dirty} - AI$.

**Rendement actuariel** $y$, composé $m$ fois par an, solution par Brent sur $[-0{,}5\,;\,2]$ de :

$$
\sum_i CF_i \left(1 + \frac{y}{m}\right)^{-m t_i} = P_{dirty}
$$

**Durations et convexité** (avec $PV_i = CF_i (1 + y/m)^{-m t_i}$) :

$$
D_{Mac} = \frac{\sum_i t_i\, PV_i}{P_{dirty}}, \qquad D_{mod} = \frac{D_{Mac}}{1 + y/m}, \qquad C = \frac{\sum_i PV_i\, t_i (t_i + 1/m)}{P_{dirty}\,(1 + y/m)^2}
$$

**DV01**, variation de prix pour une baisse de 1 point de base de toute la courbe (différence centrée) :

$$
DV01 = \frac{P_{dirty}(\text{courbe} - 1\,bp) - P_{dirty}(\text{courbe} + 1\,bp)}{2}
$$

**Taux plat et contrôle du DV01.** Les pricers d'obligation et de future acceptent un taux (float) comme une courbe (`as_curve`). Le DV01 translate les taux zéro continus : au premier ordre il vaut $D_{Mac} \cdot P \cdot 10^{-4}$, la duration de Macaulay, et non la duration modifiée, plus petite d'un facteur $1 + y/m$ (avec $y_c = m \ln(1 + y/m)$, $\partial P/\partial y_c = D_{Mac} P$). Le contrôle de la page compare donc le DV01 à $D_{Mac} P \cdot 10^{-4}$ ; l'ancien contrôle échouait sur une obligation annuelle dès que $y > 5\,\%$.

### 4.2 Future sur action ou indice

Avec des taux déterministes, le prix d'un future est égal à celui d'un forward. Par portage (*cost of carry*) :

$$
F = \frac{S\, e^{-qT}}{P(0,T)}
$$

### 4.3 Future obligataire (un seul livrable)

On porte l'obligation jusqu'à la livraison $T_d$ : on l'achète au prix plein, on encaisse les coupons versés avant la livraison, et on livre.

$$
F_{dirty} = \frac{P_{dirty}(0) - \sum_{t_i \le T_d} CF_i\, P(0,t_i)}{P(0,T_d)}, \qquad F = \frac{F_{dirty} - AI(T_d)}{CF}
$$

où $CF$ est le facteur de conversion. Simplifications : un seul titre livrable (pas d'option *cheapest-to-deliver*), pas d'option de calendrier, pas d'ajustement de convexité entre future et forward.

**Coupon le jour de la livraison.** Un coupon payé à la date de livraison (à $10^{-12}$ an près) compte parmi les flux déjà versés : le prix du future est continu de part et d'autre d'une date de coupon.

### 4.4 FRA

*Fichier : `qplat/pricers/fra.py`*

Un FRA $a \times b$ fixe le taux simple $K$ de la période $[T_1, T_2]$, de longueur $\tau$ en ACT/360. Les deux dates sont comptées en mois depuis le spot et reportées en *modified following* ; le fixing a lieu 2 jours ouvrés avant $T_1$. Règlement en $T_1$ pour le payeur du taux fixe :

$$
\frac{N\,\tau\,(L - K)}{1 + L\,\tau}
$$

Sur une seule courbe, le taux forward et la valeur sont :

$$
F = \frac{1}{\tau}\left(\frac{P(0,T_1)}{P(0,T_2)} - 1\right), \qquad V = N\,\tau\,P(0,T_2)\,(F - K) = N\left[P(0,T_1) - (1 + K\tau)\,P(0,T_2)\right]
$$

La seconde forme est la réplication : acheter $N$ zéro-coupons de maturité $T_1$ et vendre $N(1 + K\tau)$ zéro-coupons de maturité $T_2$. Sur une seule courbe, la valeur ne demande aucun modèle de taux.

**En portefeuille**, le FRA est valorisé sur la courbe jusqu'à $T_1$, puis vaut zéro. Les fixings ne sont pas enregistrés : entre le fixing et le règlement, le forward de la courbe remplace le taux constaté, et le P&L final réglé n'est pas conservé.

**Limite.** La courbe est celle des emprunts d'État : le forward n'est pas un FRA Euribor ou Term SOFR coté.

---

## 5. Modèle de Black-Scholes-Merton

*Fichier : `qplat/pricers/black_scholes.py`*

### 5.1 Dynamique

Sous la probabilité risque-neutre $\mathbb{Q}$, le sous-jacent suit un mouvement brownien géométrique dont la dérive est le taux forward de la courbe moins le rendement du dividende :

$$
\frac{dS_t}{S_t} = \big(f(t) - q\big)\,dt + \sigma\, dW_t
$$

Ce qui donne, pour une échéance $T$ :

$$
S_T = \frac{S_0\, e^{-qT}}{P(0,T)} \exp\!\left(-\tfrac{1}{2}\sigma^2 T + \sigma \sqrt{T}\, Z\right), \qquad Z \sim \mathcal{N}(0,1)
$$

$\ln S_T$ est donc gaussien et $\mathbb{E}^{\mathbb{Q}}[S_T]$ est égal au forward. Pour un payoff européen, la courbe n'intervient qu'au travers du taux zéro à l'échéance $r = z(T)$.

### 5.2 Formule de prix

Avec $\varphi = +1$ pour un call et $\varphi = -1$ pour un put :

$$
d_1 = \frac{\ln(S/K) + (r - q + \tfrac{1}{2}\sigma^2)\,T}{\sigma\sqrt{T}}, \qquad d_2 = d_1 - \sigma\sqrt{T}
$$

$$
V = \varphi \left[ S e^{-qT} N(\varphi d_1) - K e^{-rT} N(\varphi d_2) \right]
$$

$N$ est la fonction de répartition de la loi normale centrée réduite et $n$ sa densité. $N(\varphi d_2)$ est la probabilité risque-neutre de finir dans la monnaie.

**Parité call-put** : $C - P = S e^{-qT} - K e^{-rT}$.

### 5.3 Grecques en formule fermée

$$
\Delta = \varphi\, e^{-qT} N(\varphi d_1) \qquad\qquad \Gamma = \frac{e^{-qT}\, n(d_1)}{S \sigma \sqrt{T}}
$$

$$
\nu = S e^{-qT} n(d_1) \sqrt{T} \qquad\qquad \rho = \varphi\, K T e^{-rT} N(\varphi d_2)
$$

$$
\Theta = -\frac{S e^{-qT} n(d_1)\, \sigma}{2\sqrt{T}} - \varphi\, r K e^{-rT} N(\varphi d_2) + \varphi\, q S e^{-qT} N(\varphi d_1)
$$

Le theta suppose que le taux zéro reste constant quand le temps passe.

**Theta avec une courbe.** Le taux entre par $P(0,T) = e^{-r(T) T}$, dont la dérivée logarithmique est le forward instantané $f(T) = \partial [r(T)T]/\partial T$ et non le taux zéro $r(T)$ : dans le terme $-\varphi\, r K e^{-rT} N(\varphi d_2)$, $r$ devient $f(T)$, pris juste avant $T$ (le temps avance, l'échéance raccourcit ; c'est la dérivée qui compte à un pilier). Sur une courbe plate, $f = r$. Le prix est borné à 0 : jamais de $-0$ affiché « −0,0000 ».

### 5.4 Volatilité implicite

*Fichier : `qplat/pricers/black_scholes.py` (`implied_volatility`)*

On cherche $\sigma_{imp}$ telle que $V_{BS}(\sigma_{imp}) = V_{marché}$, par la méthode de Brent sur $[10^{-4}\,;\,5]$ avec une tolérance de $10^{-10}$. Le prix doit d'abord respecter les bornes de non-arbitrage, sinon la fonction renvoie NaN :

$$
\max\!\big(\varphi(S e^{-qT} - K e^{-rT}),\, 0\big) < V < \begin{cases} S e^{-qT} & \text{call} \\ K e^{-rT} & \text{put} \end{cases}
$$

**Sans valeur temps.** Un prix égal, à l'arrondi près ($10^{-12}$ de la borne haute), au prix à la vol minimale $10^{-4}$ (par exemple un call très dans la monnaie coté à son intrinsèque actualisé) ne détermine pas la vol : les deux solveurs, scalaire et vectorisé, rendent la borne $10^{-4}$ ; un prix nettement en dessous rend NaN. Le solveur vectorisé accepte le type d'option en texte ou en `OptionType`.


### 5.5 La page Cours : le calcul montré pas à pas

*Fichiers : `qplat/pricers/black_scholes.py` (`bs_breakdown`, `implied_vol_bisection`), `qplat/theory/replication.py` (`expected_value_under`), `qplat/theory/hedging.py` (`one_step_hedged_pnl`), `qplat/pricers/rates.py` (`yield_shift_profile`), `api/routers/learn.py`*

La page Cours suit un seul contrat réel d'une leçon à l'autre. Dans la dernière chaîne d'options stockée du SPY, on prend l'échéance la plus proche de 91 jours (au moins 30), puis le call coté des deux côtés dont le strike est le plus proche du cours. Son prix de marché est le milieu bid/ask. $T$ est compté en ACT/365F jusqu'à la clôture de 16 h à New York, $r$ est le taux zéro de la courbe USD à $T$, $q$ le rendement du dividende et $\sigma$ la volatilité réalisée sur un an (section 22.2).

**Formule décomposée.** Chaque étape intermédiaire est renvoyée :

$$
d_1 = \frac{\ln(S/K) + (r - q + \sigma^2/2)\,T}{\sigma\sqrt{T}}, \qquad d_2 = d_1 - \sigma\sqrt{T}, \qquad C = \underbrace{S e^{-qT} N(d_1)}_{\text{jambe action}} - \underbrace{K e^{-rT} N(d_2)}_{\text{jambe cash}}
$$

La jambe action est la couverture, $\Delta = e^{-qT} N(d_1)$ action par call ; $N(d_2)$ est la probabilité risque-neutre que le call finisse dans la monnaie.

**Valeur naïve.** Pour montrer que le prix ne dépend pas de la probabilité réelle $p$ de hausse, on calcule aussi l'espérance actualisée sous $p$ :

$$
V_p = \frac{1}{R^N} \sum_{j=0}^{N} \binom{N}{j} p^j (1-p)^{N-j}\, \text{payoff}_j
$$

Elle n'est égale au prix de réplication que pour $p = \pi = (R - d)/(u - d)$.

**Volatilité implicite par dichotomie.** Le prix d'un call croît avec $\sigma$ (vega positif). On encadre donc la racine dans $[1\,\%\,;\,100\,\%]$, on évalue le prix au milieu et on garde la moitié qui contient le prix coté, jusqu'à une largeur inférieure à $10^{-4}$ : 14 itérations, puisque $0{,}99 / 2^{14} < 10^{-4}$. La racine est celle de la méthode de Brent (section 5.4), à $10^{-4}$ près. Chaque ligne du tableau montre l'encadrement avant sa division ; l'intervalle restant après le dernier essai en est la moitié, sous $10^{-4}$.

**Grecques et couverture (leçon 5).** Les grecques du call sont celles de `BlackScholesPricer` en unités desk (vega et rho pour un point, theta par jour). Chacune est comparée à une réévaluation complète : cours $+1$ \$ (prévision $\Delta + \tfrac12\Gamma$), volatilité $+1$ point, un jour de moins, taux $+1$ point. Pour la journée du vendeur couvert, on vend le call au prix $V_0$, on achète $\Delta_0$ actions financées au taux $r$, et l'on réévalue après un mouvement $m$ sur $dt = 1/365$ :

$$
\text{P\&L}_{\text{couvert}} = (V_0 - \Delta_0 S)\,e^{r\,dt} + \Delta_0 S(1+m) + \Delta_0 S\,(e^{q\,dt} - 1) - V(S(1+m),\,T - dt) \;\approx\; \tfrac12\,\Gamma S^2\left(\sigma^2 dt - m^2\right)
$$

Le vendeur couvert gagne tant que $|m| < \sigma\sqrt{dt}$ et perd au-delà (Hull, chapitre 19 ; Derman et Kamal, 1999). Sans mouvement, son gain n'est pas le theta seul. L'équation de Black-Scholes donne :

$$
\tfrac12\,\Gamma S^2 \sigma^2\,dt = -\Theta\,dt + \big(rV - (r - q)\,\Delta S\big)\,dt
$$

C'est le theta moins le portage de la couverture : l'intérêt sur l'argent emprunté pour acheter les $\Delta$ actions, net de leur dividende et de la prime placée. Pour un call, $\Delta S > V$ : le portage est un coût. La page affiche les deux termes. Le non-couvert gagne $V_0 e^{r\,dt} - V(S(1+m), T - dt)$.

**Taux et duration (leçon 6).** La leçon suit la dernière courbe des rendements au pair du Trésor américain (section 3). Les deux premiers barreaux du bootstrap sont refaits à la main : le bon à 6 mois en taux simple, $P(0;0{,}5) = 1/(1 + r_{6M} \times 0{,}5)$, puis l'obligation à 1 an au pair, dont les deux coupons ne laissent qu'une inconnue :

$$
P(0;1) = \frac{1 - \tfrac{c}{2}\,P(0;0{,}5)}{1 + \tfrac{c}{2}}
$$

Le résultat coïncide avec le facteur d'actualisation de la courbe du moteur. Une obligation au pair de 2, 10 ou 30 ans (coupon semestriel égal au rendement au pair du pilier) est ensuite actualisée flux par flux et vaut 100. Son prix après un choc $\Delta y$ de son rendement (composé deux fois par an) est comparé au développement de Taylor $\Delta P / P \approx -D_{\text{mod}}\,\Delta y + \tfrac12 C\,(\Delta y)^2$, avec la duration modifiée et la convexité de `DiscountingBondPricer.analytics` (Hull, chapitre 4 ; Fabozzi, chapitre 4).

Références : Hull, *Options, Futures and Other Derivatives*, chapitres 13 et 15 ; Cox, Ross et Rubinstein (1979) ; cours Continuous-Time Finance de l'EDHEC, séance 2.

---

## 6. Arbre binomial de Cox-Ross-Rubinstein

*Fichier : `qplat/pricers/binomial.py` — défaut : 500 pas*

### 6.1 Construction

On découpe $[0, T]$ en $N$ pas de $\Delta t = T/N$ :

$$
u = e^{\sigma \sqrt{\Delta t}}, \qquad d = \frac{1}{u}, \qquad S_{i,j} = S_0\, u^{\,i - 2j} \quad (j = 0, \dots, i)
$$

Sur chaque pas, le facteur d'actualisation et la probabilité risque-neutre sont tirés de la courbe :

$$
P_i = \frac{P(0, t_{i+1})}{P(0, t_i)}, \qquad p_i = \frac{e^{-q\Delta t}/P_i - d}{u - d}
$$

Ce choix de $p_i$ garantit $\mathbb{E}[S_{i+1} \mid S_i] = S_i\, e^{-q\Delta t}/P_i$, c'est-à-dire une croissance au taux forward. Si $p_i \notin\, ]0,1[$, l'arbre est rejeté pour arbitrage.

**Aux bornes.** Les spots des nœuds $S u^{i-2j}$ sont calculés en logarithmes et bornés à $e^{\pm 700}$ : à 500 % de vol sur 30 ans, $u^N$ dépasse la capacité des flottants (prix infini, grecques NaN). Les nœuds bornés sont à plus de 12 écarts-types, même sous la mesure action qui pondère le payoff d'un call : leur valeur n'atteint pas la racine.

### 6.2 Induction à rebours

À l'échéance, $V_{N,j} = \text{payoff}(S_{N,j})$. Puis pour $i = N-1, \dots, 0$ :

$$
C_{i,j} = P_i \left[ p_i\, V_{i+1,j} + (1 - p_i)\, V_{i+1,j+1} \right]
$$

$$
V_{i,j} = \begin{cases} C_{i,j} & \text{exercice européen} \\ \max\!\big(C_{i,j},\, \text{payoff}(S_{i,j})\big) & \text{exercice américain} \end{cases}
$$

Le prix est $V_{0,0}$. Pour une américaine, un nœud est marqué « exercice optimal » quand $\text{payoff}(S_{i,j}) > C_{i,j}$.

### 6.3 Frontière d'exercice et convergence

Pour un put américain, la **frontière d'exercice** à la date $t_i$ est le plus haut spot où l'exercice est optimal (pour un call, le plus bas). On ne garde que les pas pairs, car les nœuds CRR alternent entre deux grilles de prix, ce qui ferait zigzaguer la frontière.

Le prix CRR converge vers Black-Scholes à la vitesse $O(1/N)$, avec une oscillation selon la parité de $N$ (visible sur le graphique de convergence).

Le delta et le gamma de l'arbre sont lus sur les trois nœuds du pas 2, $S u^2$, $S$ et $S d^2$ (Hull, chapitre 21) :

$$
\Delta = \frac{V_{u^2} - V_{d^2}}{S u^2 - S d^2}, \qquad \Gamma = \frac{\dfrac{V_{u^2} - V_S}{S u^2 - S} - \dfrac{V_S - V_{d^2}}{S - S d^2}}{\tfrac12 (S u^2 - S d^2)}
$$

Un bump de spot de 1 % est plus petit que l'écart entre nœuds $2\sigma\sqrt{T/N}$ dès que la vol est forte : il déplace les nœuds terminaux par rapport au strike, et la différence seconde capte ce bruit (gamma deux fois trop grand sur NVDA à 50 % de vol, ou nul quand aucun nœud ne tombe dans la fenêtre du bump). Lu sur les nœuds, le gamma reste à moins de 1 % de Black-Scholes de 100 à 2 000 pas. Vega, theta et rho restent calculés par différences finies (section 9).

---

## 7. Monte Carlo

*Fichiers : `qplat/pricers/paths.py`, `qplat/pricers/monte_carlo.py` — défaut : 100 000 trajectoires, graine 42*

### 7.1 Simulation exacte

Entre deux dates $t_{k-1}$ et $t_k$ (pas $\Delta_k$), la simulation est exacte (pas d'erreur de discrétisation) :

$$
S_{t_k} = S_{t_{k-1}} \exp\!\left( \ln\frac{P(0,t_{k-1})}{P(0,t_k)} - q\Delta_k - \tfrac{1}{2}\sigma^2 \Delta_k + \sigma\sqrt{\Delta_k}\, Z_k \right)
$$

Pour une option européenne, une seule étape (de $0$ à $T$) suffit.

### 7.2 Estimateur et intervalle de confiance

$$
\hat V = P(0,T)\, \frac{1}{M} \sum_{m=1}^{M} \text{payoff}\big(S_T^{(m)}\big)
$$

**Variables antithétiques.** Les tirages sont faits par paires $(Z, -Z)$. L'erreur standard est calculée sur les $\lfloor M/2 \rfloor$ moyennes de paires $\bar Y_k = \tfrac{1}{2}\big(Y(Z_k) + Y(-Z_k)\big)$ ; avec un nombre impair de trajectoires, le dernier $Z$, sans partenaire, est écarté de ce calcul :

$$
SE = \frac{\text{écart-type}(\bar Y)}{\sqrt{M/2}}, \qquad IC_{95\%} = \hat V \pm 1{,}96 \cdot SE
$$

L'erreur décroît en $1/\sqrt{M}$ : diviser l'erreur par deux coûte quatre fois plus de trajectoires.

**Nombres aléatoires communs.** Chaque appel utilise la même graine. Les prix « bumpés » qui servent aux grecques partagent donc les mêmes $Z$, et le bruit s'annule dans la différence.

Pour les produits à plusieurs dates (barrières, asiatiques, cliquets, autocalls), les tirages sont faits date par date **en partant de l'échéance**. Le $k$-ième $Z$ avant l'échéance ne dépend donc pas du nombre de dates. Le décalage d'un jour du theta peut faire passer un fixing ou retirer un pas de la grille quotidienne : seule la colonne de cette date disparaît, toutes les autres gardent leurs tirages. Pour une barrière en observation continue, le theta garde en plus le nombre de pas du jour : les deux prix ne diffèrent que par la longueur des pas.

**Call par la parité.** Un call européen est évalué comme le put de même strike plus le forward, $C = P + S e^{-qT} - K P(0,T)$ (parité exacte : une variable de contrôle sur $S_T$ de coefficient 1 et de moyenne connue), dans deux cas. Si $\sigma\sqrt T > 1$, $\mathrm{Var}(S_T) = F^2(e^{\sigma^2 T} - 1)$ explose et la moyenne empirique de $S_T$ reste loin de $F$ : à 500 % de vol sur 30 ans, toutes les trajectoires finissent près de 0 et le call, qui vaut le spot, sortait à 0 ± 0, avec un delta supérieur à 1 ; le payoff du put est borné par $K$. Et en échantillonnage préférentiel d'un call dans la monnaie ($K < F$), où le décalage automatique viserait un strike qui n'a rien de rare (section 7.3). La règle ne dépend pas du spot en Monte Carlo simple : les chocs de spot des grecques ne changent jamais d'estimateur.

### 7.3 Échantillonnage préférentiel (Girsanov)

Option `importance` des pricers Monte Carlo (vanilles européennes et exotiques, trajectoires Black-Scholes). Le mouvement brownien est simulé avec une dérive $\theta$ : chaque incrément $\sqrt{\Delta t}\,z$ devient $\sqrt{\Delta t}\,(z + \theta\sqrt{\Delta t})$. Chaque trajectoire est ensuite repondérée par la dérivée de Radon-Nikodym :

$$
\frac{dP}{dQ} = \exp\left(-\theta W_T + \tfrac12 \theta^2 T\right), \qquad \mathbb E_P[\text{payoff}] = \mathbb E_Q\left[\text{payoff} \cdot \frac{dP}{dQ}\right]
$$

Avec `importance="auto"`, $\theta^* = \left(\ln(K/F) + \tfrac12\sigma^2 T\right)/(\sigma T)$ place la médiane de $S_T$ au strike. L'estimateur reste sans biais. Pour une option très hors de la monnaie, la variance est divisée par plusieurs centaines ou milliers : environ 1 600 pour un call à 150 % du spot à 6 mois. Pour une option à la monnaie, il n'y a presque rien à gagner (section 19.5).

### 7.4 Longstaff-Schwartz (exercice américain)

Défaut : 50 dates d'exercice, régression polynomiale de degré 3 sur $x = S/K$.

1. Simuler les trajectoires aux dates $t_1, \dots, t_M$ ; initialiser $CF = \text{payoff}(S_{t_M})$.
2. Pour $k = M-1, \dots, 1$ :
   - actualiser les cash-flows d'un pas : $CF \leftarrow CF \cdot P(0,t_{k+1})/P(0,t_k)$ ;
   - parmi les trajectoires **dans la monnaie** en $t_k$, régresser $CF$ sur $(1, x, x^2, x^3)$ pour obtenir la continuation estimée $\hat C(x)$ ;
   - pour ces trajectoires, si $\text{payoff}(S_{t_k}) > \hat C(x)$, exercer : $CF \leftarrow \text{payoff}(S_{t_k})$.
3. Prix $= P(0, t_1) \cdot \overline{CF}$, ou la valeur d'exercice immédiat si elle est supérieure.

Utiliser les mêmes trajectoires pour la régression et la valorisation crée un léger biais. La frontière d'exercice estimée est approximative, mais le prix reste précis : se tromper de décision près de la frontière, là où exercer et continuer valent presque autant, ne coûte presque rien.

**Plancher européen.** Une option américaine vivante vaut au moins l'option européenne de même strike sur la durée restante. La continuation estimée est donc remplacée par $\max\big(\hat C(x),\ V^{BS}(S_{t_k}, T - t_k)\big)$, avec le taux forward de la courbe entre $t_k$ et $T$. Le bruit de régression ne peut plus déclencher un exercice qui n'est jamais optimal : un call sans dividende n'est jamais exercé et vaut le call européen (Merton, 1973), alors que la régression seule le plaçait en moyenne 0,7 % en dessous.

**Grecques à politique figée.** Les grecques réutilisent la politique d'exercice (coefficients de régression à chaque date, décision à $t = 0$) estimée sur l'option non bumpée (Glasserman, *Monte Carlo Methods in Financial Engineering*, section 8.6). Réestimer la régression à chaque bump changeait la règle d'exercice entre deux prix : un rho de +0,59 au lieu de −0,16, un gamma de call de 0,029 à 0,064 au lieu de 0,0157. À politique figée, le changement de règle n'a pas d'effet au premier ordre (théorème de l'enveloppe). Le pas de spot du delta et du gamma vaut $h = S \max(1\,\%,\ 0{,}2\,\sigma\sqrt{T})$ : les trajectoires qui franchissent la frontière entre deux bumps ajoutent au gamma un bruit en $1/h^2$, qu'un pas à l'échelle de la dispersion de $S_T$ garde petit, au prix d'un biais en $h^2$ de quelques pour cent. Sur le put de Longstaff-Schwartz ($S = 36$), delta, gamma, vega et rho restent à 3, 10, 6 et 12 % de l'arbre à 1 000 pas ; le theta, à 25 %, est le moins précis (50 dates d'exercice contre un exercice continu).

---

## 8. Options à barrière

*Fichier : `qplat/pricers/barrier.py`*

### 8.1 Définitions

Une barrière $H$ active (*in*) ou désactive (*out*) une option vanille de strike $K$ si le sous-jacent la touche (*down* : par le bas, *up* : par le haut). Le **rebate** $R$ est payé au moment de la touche pour une *out*, ou à l'échéance pour une *in* jamais activée.

**Parité in/out** : $V_{in} + V_{out} = V_{vanille}$ (sans rebate).

### 8.2 Formule fermée de Reiner-Rubinstein (observation continue)

Avec $b = r - q$, $\varphi = \pm 1$ (call/put) et $\eta = +1$ (down) ou $-1$ (up) :

$$
\mu = \frac{b - \sigma^2/2}{\sigma^2}, \qquad \lambda = \sqrt{\mu^2 + \frac{2r}{\sigma^2}}
$$

$$
x_1 = \frac{\ln(S/K)}{\sigma\sqrt T} + (1+\mu)\sigma\sqrt T, \qquad x_2 = \frac{\ln(S/H)}{\sigma\sqrt T} + (1+\mu)\sigma\sqrt T
$$

$$
y_1 = \frac{\ln(H^2/(SK))}{\sigma\sqrt T} + (1+\mu)\sigma\sqrt T, \qquad y_2 = \frac{\ln(H/S)}{\sigma\sqrt T} + (1+\mu)\sigma\sqrt T, \qquad z = \frac{\ln(H/S)}{\sigma\sqrt T} + \lambda\sigma\sqrt T
$$

Les six briques :

$$
A = \varphi S e^{(b-r)T} N(\varphi x_1) - \varphi K e^{-rT} N(\varphi x_1 - \varphi\sigma\sqrt T)
$$

$$
B = \varphi S e^{(b-r)T} N(\varphi x_2) - \varphi K e^{-rT} N(\varphi x_2 - \varphi\sigma\sqrt T)
$$

$$
C = \varphi S e^{(b-r)T} (H/S)^{2(\mu+1)} N(\eta y_1) - \varphi K e^{-rT} (H/S)^{2\mu} N(\eta y_1 - \eta\sigma\sqrt T)
$$

$$
D = \varphi S e^{(b-r)T} (H/S)^{2(\mu+1)} N(\eta y_2) - \varphi K e^{-rT} (H/S)^{2\mu} N(\eta y_2 - \eta\sigma\sqrt T)
$$

$$
E = R e^{-rT} \left[ N(\eta x_2 - \eta\sigma\sqrt T) - (H/S)^{2\mu} N(\eta y_2 - \eta\sigma\sqrt T) \right]
$$

$$
F = R \left[ (H/S)^{\mu+\lambda} N(\eta z) + (H/S)^{\mu-\lambda} N(\eta z - 2\eta\lambda\sigma\sqrt T) \right]
$$

Combinaisons selon le type :

| Type | $K > H$ | $K < H$ |
|---|---|---|
| Down-and-in call | $C + E$ | $A - B + D + E$ |
| Up-and-in call | $A + E$ | $B - C + D + E$ |
| Down-and-in put | $B - C + D + E$ | $A + E$ |
| Up-and-in put | $A - B + D + E$ | $C + E$ |
| Down-and-out call | $A - C + F$ | $B - D + F$ |
| Up-and-out call | $F$ | $A - B + C - D + F$ |
| Down-and-out put | $A - B + C - D + F$ | $F$ |
| Up-and-out put | $B - D + F$ | $A - C + F$ |

Si la barrière est déjà franchie, une *in* vaut la vanille de Black-Scholes et une *out* vaut le rebate. Avec une courbe, $r = z(T)$.

**Calcul aux bornes.** Les termes réfléchis $(H/S)^{p}\,N(x)$ sont calculés en logarithmes, $\exp\big(p\ln(H/S) + \ln N(x)\big)$ : à vol très faible, $p \sim 1/\sigma^2$ déborde alors que $N(x)$ s'annule, et le produit reste fini. $\lambda = \sqrt{\mu^2 + 2r/\sigma^2}$ ne sert qu'au rebate d'une *out*. Il n'est calculé que s'il y a un rebate, et la formule refuse ce seul cas quand $\mu^2 + 2r/\sigma^2 < 0$ (taux et portage négatifs). Plus largement, une erreur arithmétique aux bornes d'un formulaire répond 422 avec un message, jamais 500.

**Limite avec une courbe pentue.** Il n'existe pas de formule fermée pour une barrière sous des taux dépendant du temps : $r = z(T)$ en est une approximation. Sur une courbe très pentue (0 % à 3 mois, 5 % à 3 ans) elle s'écarte d'environ un point du Monte Carlo, qui suit les forwards, et le contrôle « Monte Carlo contre formule » de la page le signale au lieu de le masquer.

### 8.3 Observation discrète : correction de Broadie-Glasserman-Kou

Une barrière observée $m$ fois par an est approchée par une barrière continue décalée en s'éloignant du spot :

$$
H' = H\, e^{\pm \beta \sigma \sqrt{\Delta t}}, \qquad \Delta t = \frac{1}{m}, \qquad \beta = -\frac{\zeta(1/2)}{\sqrt{2\pi}} \approx 0{,}5826
$$

(signe $+$ pour une barrière up, $-$ pour une barrière down).

### 8.4 Monte Carlo

- **Observation discrète** : on simule exactement aux dates d'observation et on teste la barrière à chaque date. Le rebate d'une *out* est actualisé depuis la date de touche.
- **Observation continue** (252 pas par an) : entre deux points simulés du même côté de la barrière, la probabilité que le pont brownien l'ait touchée vaut

$$
p_k = \exp\!\left( -\frac{2 \ln(H/S_k)\, \ln(H/S_{k+1})}{\sigma^2 \Delta t} \right)
$$

On en déduit la valeur *out* = $P(0,T) \cdot \mathbb{E}\big[\text{payoff} \cdot \prod_k (1 - p_k)\big]$, puis la valeur *in* = vanille − *out*.

- **Barrière déjà franchie** : si le spot est déjà au-delà de la barrière, une *out* vaut son rebate payé tout de suite et une *in* vaut la vanille, comme dans la formule fermée.

---

## 9. Grecques par différences finies

*Fichier : `qplat/pricers/base.py` (`FiniteDifferencePricer`)*

Toutes les méthodes numériques (arbre, Monte Carlo, barrière, autocall) héritent d'une seule implémentation par bump-and-reprice ; l'arbre lit toutefois son delta et son gamma sur ses nœuds (section 6) :

| Grecque | Formule | Bump |
|---|---|---|
| Delta | $\dfrac{V(S+h) - V(S-h)}{2h}$ | $h = 1\,\% \times S$ |
| Gamma | $\dfrac{V(S+h) - 2V(S) + V(S-h)}{h^2}$ | $h = 1\,\% \times S$ |
| Vega | $\dfrac{V(\sigma+h) - V(\sigma-h)}{2h}$ | $h = \min(0{,}01,\ \sigma/2)$ |
| Theta | $\dfrac{V(t+\delta) - V(t)}{\delta}$ | $\delta = \min(1/365,\ T/2)$ ; toutes les dates sont raccourcies de $\delta$ |
| Rho | $\dfrac{V(r+h) - V(r-h)}{2h}$ | $h = 1$ bp, shift parallèle de la courbe |

Pour un autocall, le niveau initial (strike de référence) reste figé pendant le bump de spot : c'est le sous-jacent qui bouge, pas les barrières.

**Exceptions au pas de spot de 1 %.**

- **Barrière vivante** (formule fermée et Monte Carlo) : $h = \min(1\,\%\, S,\ \tfrac12 |S - H|)$, pour que $S \pm h$ restent du côté vivant. Une différence centrée à travers la barrière mélange l'option vivante et l'option désactivée, et ne donne le delta d'aucune des deux : à 0,5 % de la barrière, le delta Monte Carlo d'un up-and-out sortait positif (+0,48) au lieu de −0,04.
- **Option américaine en Monte Carlo** : $h = S \max(1\,\%,\ 0{,}2\,\sigma\sqrt{T})$ et politique d'exercice figée (section 7.4).

---

## 10. Autocall Phoenix / Athena

*Fichiers : `qplat/instruments/structured.py`, `qplat/pricers/autocall.py` — défaut : 100 000 trajectoires*

### 10.1 Paramètres

Nominal $N$, dates d'observation $t_1 < \dots < t_n$, niveau initial $S_{init}$, coupon $c$ par période, barrières (en % de $S_{init}$) : autocall $B_{ac}$, coupon $B_c$, protection $B_p$, effet mémoire.

La maturité doit compter un nombre entier de périodes d'observation : une maturité de 2,5 ans en observations annuelles est refusée (moteur, schéma de l'API et modèles) au lieu d'être arrondie en silence.

### 10.2 Payoff sur une trajectoire

Performance à chaque date : $\pi_k = S_{t_k} / S_{init}$. Tant que le produit est vivant, à chaque date $t_k$ :

1. **Coupon** : si $\pi_k \ge B_c$, versement de $c N (1 + m_k)$, où $m_k$ est le nombre de coupons manqués depuis le dernier paiement (0 sans effet mémoire). Sinon $m_{k+1} = m_k + 1$.
2. **Remboursement anticipé** ($k < n$) : si $\pi_k \ge B_{ac}$, versement de $N$ et fin du produit.
3. **Échéance** ($k = n$) : versement de $N$ si $\pi_n \ge B_p$, sinon de $N \pi_n$ (perte en capital).

La valeur est l'espérance de la somme des flux actualisés $\sum_k \text{flux}_k\, P(0, t_k)$. Comme le payoff ne dépend que des dates d'observation, la simulation exacte à ces seules dates suffit.

Une **Athena** correspond au cas $B_c = B_{ac}$.

### 10.3 Indicateurs

- Probabilité de remboursement à chaque date, probabilité de payer un coupon à chaque date.
- Probabilité de perte : $\mathbb{Q}(\text{vivant à } t_n \text{ et } \pi_n < B_p)$.
- Durée de vie espérée : $\mathbb{E}[\text{date de remboursement}]$.
- **Coupon au pair** : la valeur de $c$ qui donne un prix de 100 %, trouvée par Brent sur $[0\,;\,0{,}5]$. Les nombres aléatoires étant communs, le prix est une fonction lisse de $c$.

**Lecture des grecques.** Le porteur est en général vendeur de volatilité ($\nu < 0$), car il a vendu un put down-and-in implicite. Le delta peut être négatif quand les coupons sont élevés par rapport aux taux : une hausse du sous-jacent accélère un rappel défavorable au porteur.

---

## 11. Options digitales, asiatiques et cliquets

*Fichiers : `qplat/instruments/exotics.py`, `qplat/pricers/exotics.py`*

Les trois produits exposent la même interface Monte Carlo : des dates d'observation et un payoff calculé sur les spots simulés à ces dates. Un seul moteur (`MonteCarloExoticPricer`) les price donc sous Black-Scholes, Heston ou volatilité locale. Comme partout, les grecques sont obtenues par différences finies (section 9), avec des nombres aléatoires communs pour le Monte Carlo.

### 11.1 Digitales

Une digitale **cash-or-nothing** paie un montant $Q$ si l'option finit dans la monnaie ; une **asset-or-nothing** paie $S_T$. Avec $d_{1,2}$ de Black-Scholes :

$$
\text{CoN}_{call} = Q\, e^{-rT} N(d_2), \qquad \text{CoN}_{put} = Q\, e^{-rT} N(-d_2)
$$

$$
\text{AoN}_{call} = S e^{-qT} N(d_1), \qquad \text{AoN}_{put} = S e^{-qT} N(-d_1)
$$

**Relations vérifiées par les tests** : $\text{CoN}_{call} + \text{CoN}_{put} = Q e^{-rT}$, et une vanille se décompose en $C = \text{AoN}_{call} - K \cdot \text{CoN}_{call}/Q$.

**Réplication par call spread.** Une digitale cash est la dérivée du prix du call par rapport au strike :

$$
\text{CoN}_{call} = -Q\, \frac{\partial C}{\partial K} = \lim_{w \to 0} \frac{Q}{w} \left[ C(K - w/2) - C(K + w/2) \right]
$$

L'interface affiche la convergence du call spread vers la digitale quand sa largeur $w$ diminue.

**Grecques.** Le delta $Q e^{-rT} n(d_2) / (S\sigma\sqrt T)$ devient un pic autour de $K$ près de l'échéance, et le gamma change de signe en $K$. Le vega, $-Q e^{-rT} n(d_2)\, d_1 / \sigma$, est négatif quand le call est dans la monnaie : plus de volatilité éloigne la probabilité de finir au-dessus du strike de 1.

**Correction de smile.** Avec un smile $\sigma(K)$, le prix du call est $C(K) = C_{BS}(K, \sigma(K))$. En dérivant :

$$
\text{CoN}_{call} = Q \left[ D_{BS}(\sigma(K)) - \mathcal{V}_{BS}(K)\, \frac{\partial \sigma}{\partial K} \right]
$$

Avec un skew négatif ($\partial\sigma/\partial K < 0$), le call digital est plus cher que le prix Black-Scholes. Le calcul est fait par différence centrée de $C(K)$ sur la surface SVI. Sous Heston, la digitale est la même différence appliquée aux prix de la formule de Lewis.

### 11.2 Options asiatiques

Payoff $(\varphi(A - K))^+$ payé au dernier fixing, où $A$ est la moyenne arithmétique ou géométrique de $S$ sur $n$ fixings équirépartis $t_1 < \dots < t_n$.

**Moyenne géométrique : formule fermée exacte.** Avec $g_i = \int_0^{t_i} (f(s) - q)\,ds = -\ln P(0, t_i) - q t_i$, $\ln G = \frac1n \sum_i \ln S_{t_i}$ est gaussien :

$$
m = \ln S + \frac1n \sum_i \left( g_i - \tfrac12 \sigma^2 t_i \right), \qquad v = \frac{\sigma^2}{n^2} \sum_{i,j} \min(t_i, t_j)
$$

$$
V_{geo} = P(0, t_n) \cdot \varphi \left[ e^{m + v/2} N(\varphi d_1) - K N(\varphi d_2) \right], \qquad d_1 = \frac{m - \ln K + v}{\sqrt v}, \quad d_2 = d_1 - \sqrt v
$$

Avec un seul fixing, on retrouve Black-Scholes. Quand $n \to \infty$, on retrouve la formule continue de Kemna-Vorst (vol $\sigma/\sqrt3$).

**Moyenne arithmétique : approximation de Lévy (1992).** La somme de log-normales n'est pas log-normale. On l'approche par une log-normale de mêmes deux premiers moments. Avec $F_i = S e^{g_i}$ :

$$
M_1 = \frac1n \sum_i F_i, \qquad M_2 = \frac{1}{n^2} \sum_{i,j} F_i F_j\, e^{\sigma^2 \min(t_i, t_j)}
$$

$$
V_{Lévy} = P(0, t_n) \cdot \text{Black}\left(M_1, K, \ \Sigma^2 = \ln(M_2 / M_1^2)\right)
$$

L'approximation surévalue légèrement le prix quand la volatilité est forte (queue droite trop épaisse).

**Monte Carlo avec variable de contrôle.** L'asiatique géométrique $Y$, calculé sur les mêmes trajectoires que l'arithmétique $X$, a un prix exact $\mathbb{E}[Y]$ et lui est très corrélé :

$$
\hat V = \overline{X} - \beta \left( \overline{Y} - \mathbb{E}[Y] \right), \qquad \beta = \frac{\text{Cov}(X, Y)}{\text{Var}(Y)}
$$

La variance est divisée par $1/(1 - \rho_{XY}^2)$, typiquement plusieurs centaines pour un call ATM : à précision égale, il faut des centaines de fois moins de trajectoires. Les paires antithétiques sont moyennées avant l'estimation de $\beta$.

**Grecques.** Le delta d'un call asiatique est plus faible que celui de la vanille, et le vega aussi : la moyenne a une volatilité effective réduite (environ $\sigma/\sqrt3$ en continu).

### 11.3 Cliquets

Dates de reset $t_0 = 0 < t_1 < \dots < t_n$, rendements de période $R_i = S_{t_i} / S_{t_{i-1}} - 1$, floor et cap locaux $f, c$, floor et cap globaux $F, C$ (chacun optionnel) :

$$
\text{payoff} = N \cdot \min\left( \max\left( \sum_{i=1}^n \min(\max(R_i, f), c),\ F \right),\ C \right) \quad \text{payé en } t_n
$$

**Sans bornes globales : formule fermée.** Sous Black-Scholes, $1 + R_i$ est log-normal de moyenne $\Phi_i = \frac{P(0,t_{i-1})}{P(0,t_i)} e^{-q(t_i - t_{i-1})}$ et de variance $\sigma^2 (t_i - t_{i-1})$, indépendamment du niveau de $S$. Chaque période est un call spread à départ différé :

$$
\mathbb{E}[\min(\max(R_i, f), c)] = f + C_{Bl}(\Phi_i, 1 + f) - C_{Bl}(\Phi_i, 1 + c)
$$

($C_{Bl}$ : call de Black non actualisé), d'où $V = N\, P(0, t_n) \sum_i \mathbb{E}[\cdot]$. Le floor global est une option sur la somme : il faut le Monte Carlo.

**Grecques.** Le payoff ne dépend que de rendements : **delta et gamma sont nuls** sous Black-Scholes, et le moteur les retrouve exactement (zéro numérique). Le vega est souvent **négatif** : avec des caps locaux, plus de volatilité fait perdre plus de performance sur les périodes cappées qu'elle n'en fait gagner. Le graphique du prix en fonction de la volatilité montre ce profil, parfois non monotone (le floor global, lui, est long vol).

**Risque de modèle.** Le prix ne dépend que des **volatilités forward** et du smile forward. La volatilité locale, calibrée sur les vanilles d'aujourd'hui, produit un skew forward qui s'aplatit. Heston conserve un skew forward proche du skew actuel. Les deux modèles reproduisent les mêmes vanilles mais donnent des prix de cliquet différents : c'est l'exemple classique du risque de modèle (onglet *Modèles de volatilité → Digitale, asiatique, cliquet*).

---

## 12. Swaps de variance et de volatilité

*Fichiers : `qplat/pricers/variance.py`, `api/routers/variance.py`*

### 12.1 Le contrat

Un swap de variance paie à l'échéance $N_{var}\,(\sigma_R^2 - K_{var})$, où $\sigma_R^2$ est la variance réalisée des rendements logarithmiques quotidiens, annualisée et sans retrait de la moyenne (convention de marché) :

$$
\sigma_R^2 = \frac{252}{n} \sum_{i=1}^{n} \ln^2\!\frac{S_i}{S_{i-1}}
$$

Les vols sont cotées en points (100 σ). Le notionnel variance se déduit du notionnel vega : $N_{var} = N_{vega} / (2 K_{vol})$. Près du strike, un point de vol réalisée au-dessus de $K_{vol}$ rapporte donc environ $N_{vega}$.

Le swap de **volatilité** paie $N_{vega}(\sigma_R - K_{vol})$ : c'est un payoff linéaire en vol, alors que le swap de variance est convexe.

### 12.2 Strike juste par réplication statique

Pour une trajectoire continue, le lemme d'Itô appliqué à $\ln S$ donne

$$
\int_0^T \sigma_t^2\, dt = 2 \int_0^T \frac{dS_t}{S_t} - 2 \ln\frac{S_T}{S_0}
$$

La variance réalisée est donc un contrat log, couvert en delta par la position dynamique $2/S_t$. Le contrat log se décompose en une bande d'options hors de la monnaie pondérées en $1/K^2$ (Carr et Madan ; Demeterfi, Derman, Kamal et Zou, 1999). Avec $F$ le forward et $P(0,T)$ le facteur d'actualisation :

$$
K_{var} = \frac{2}{T\, P(0,T)} \left[ \int_0^F \frac{\text{Put}(K)}{K^2}\, dK + \int_F^\infty \frac{\text{Call}(K)}{K^2}\, dK \right]
$$

Le strike juste ne dépend que du **smile du jour** : aucun modèle n'intervient, à condition que les trajectoires soient continues.

**Mise en œuvre.** L'intégrale est calculée en log-moneyness $k = \ln(K/F)$, puisque $dK/K^2 = e^{-k}\,dk/F$. Elle porte sur ±10 écarts-types ATM (4 001 points), avec les prix de Black issus de la surface SVI (section 15). La page affiche la contribution de chaque strike : les puts portent l'essentiel de la variance (77 % sur SPY), ce qui place $\sqrt{K_{var}}$ nettement au-dessus de la vol ATM.

**Validation par Heston.** Sous Heston, la variance réalisée espérée a une formule fermée :

$$
\mathbb{E}\left[ \frac{1}{T}\int_0^T v_t\, dt \right] = \theta + (v_0 - \theta)\, \frac{1 - e^{-\kappa T}}{\kappa T}
$$

En répliquant le smile produit par Heston, on retrouve cette valeur à $10^{-4}$ près en relatif (test automatique).

### 12.3 Strikes cotés : la formule du VIX

Le CBOE applique la même formule aux strikes cotés :

$$
\sigma^2 = \frac{2}{T} \sum_i \frac{\Delta K_i}{K_i^2}\, e^{rT}\, Q(K_i) - \frac{1}{T}\left( \frac{F}{K_0} - 1 \right)^2
$$

- $Q(K_i)$ est le milieu de fourchette de l'option hors de la monnaie (moyenne du call et du put en $K_0$).
- $K_0$ est le premier strike sous le forward.
- La bande s'arrête après deux bids nuls consécutifs.
- Le forward est tiré de la parité call-put : la plateforme prend la médiane des forwards implicites à ±10 % du spot, plus robuste aux cotations aberrantes des strikes lointains que la règle du strike minimisant $|C - P|$.

Le VIX interpole ensuite linéairement en temps les variances totales des deux échéances qui encadrent 30 jours, puis annualise.

**Validation.** Cette formule est appliquée chaque jour aux chaînes SPY stockées, et comparée au VIX officiel (`^VIX`, téléchargé avec les taux). Sur les 35 jours stockés du 12 octobre au 4 décembre 2026, l'écart médian est de 0,48 point, et 31 jours sur 35 sont à moins d'un point ; ces chaînes sont figées dans `tests/data/vix_spy_chains.json.gz` et le test `test_recomputed_vix_against_the_official_vix_on_stored_spy_chains` recalcule ce chiffre. Les écarts restants s'expliquent par :
- SPY au lieu de l'indice S&P 500 ;
- l'heure du snapshot, comparée à la clôture du VIX ;
- des options américaines au lieu d'européennes.

La bande cotée s'arrête où les cotations disparaissent. Elle sous-estime donc un peu la variance par rapport à la surface SVI, qui extrapole les ailes.

La bande de strikes parcourt tous les strikes cotés, bids nuls compris : filtrer les bids nuls avant la boucle cachait les deux bids nuls consécutifs auxquels le livre blanc arrête la bande, qui reprenait plus loin.

### 12.4 Swap de volatilité et convexité

$\sqrt{\cdot}$ est concave, donc par l'inégalité de Jensen $\mathbb{E}[\sigma_R] = \mathbb{E}\left[\sqrt{\sigma_R^2}\right] \le \sqrt{\mathbb{E}[\sigma_R^2]} = \sqrt{K_{var}}$. L'écart, ou **convexité**, dépend de la variance de la variance réalisée : il faut donc un modèle.

La page compare plusieurs approches :
- **Black-Scholes** (vol constante) : la convexité est presque nulle ; il ne reste que le bruit d'échantillonnage quotidien.
- **Heston** : on simule la variance intégrée $\frac1T\int v\,dt$ par un schéma d'Euler à troncature complète ; on calcule aussi la variance réalisée de trajectoires quotidiennes.
- **Volatilité locale** : variance réalisée des trajectoires simulées. Elle doit retrouver la réplication, puisqu'elle reprice toutes les vanilles.

L'approximation au second ordre $\mathbb{E}[\sqrt V] \approx \sqrt{\mathbb{E}V} - \text{Var}(V)/(8\,\mathbb{E}[V]^{3/2})$ est affichée pour comparaison. Elle se dégrade quand la vol de la variance est forte.

### 12.5 Valeur et risques d'un swap en cours de vie

À la date $t$, la variance totale espérée combine la partie réalisée (lue dans l'historique) et la partie implicite restante :

$$
\mathbb{E}[\sigma_R^2] = \frac{t}{T}\, \sigma^2_{R}(0,t) + \frac{T-t}{T}\, K_{var}(t,T), \qquad V_t = P(t,T)\, N_{var} \left( \mathbb{E}[\sigma_R^2] - K_{vol}^2 \right)
$$

Le **vega**, pour un point de vol implicite sur la durée restante, vaut $P(t,T)\, N_{var}\, \frac{T-t}{T}\, 2\sigma_{impl}$ ; à la monnaie et au départ, il est égal à $N_{vega}$. Le profil de payoff (variance contre vol) illustre la convexité.

### 12.6 Prime de risque de variance

Le VIX de la date $t$ est comparé à la vol réalisée de SPY sur les 21 séances suivantes, c'est-à-dire ce que paie un swap de variance à un mois conclu en $t$. L'historique couvre 2 ans.

On affiche :
- la part des jours où l'implicite dépasse le réalisé ;
- la prime moyenne en points de vol ;
- le P&L d'une vente mensuelle de swap de variance, de notionnel vega 1 : $(K^2 - \sigma_R^2)/(2K)$.

Le profil est celui d'une assurance vendue : une petite prime gagnée presque tous les mois, et de grosses pertes lors des chocs de volatilité (Carr et Wu, 2009).

---

## 13. Smile de volatilité implicite

*Fichiers : `qplat/analytics/smile.py`, `qplat/data/market.py`*

1. **Sélection des échéances** : pour chaque horizon cible (7, 14, 30, 60, 90, 180, 270, 365 et 545 jours), on retient l'échéance cotée la plus proche.
2. **Temps jusqu'à l'échéance** : mesuré à la seconde, depuis l'heure du snapshot jusqu'à 16h00 (New York) le jour d'expiration, divisé par 365 jours.
3. **Prix retenu** : le mid $(bid + ask)/2$ s'il existe une cotation des deux côtés, sinon le dernier prix traité.
4. **Filtres** : options hors de la monnaie uniquement (puts sous le spot, calls au-dessus), moneyness $K/S \in [0{,}7\,;\,1{,}3]$, plus de 2 jours avant l'échéance.
5. **Inversion** : volatilité implicite par Brent (section 5.4), avec le taux zéro $z(T)$ de la courbe et le dividende du sous-jacent.
6. **Structure par terme ATM** : pour chaque échéance, la volatilité implicite du strike le plus proche de la monnaie.

---

## 14. Modèle de Heston (volatilité stochastique)

*Fichiers : `qplat/models/heston.py`, `qplat/models/market_models.py`*

### 14.1 Dynamique

$$
\frac{dS_t}{S_t} = \big(f(t) - q\big)\,dt + \sqrt{v_t}\, dW^1_t, \qquad dv_t = \kappa(\theta - v_t)\,dt + \sigma\sqrt{v_t}\, dW^2_t, \qquad d\langle W^1, W^2\rangle_t = \rho\, dt
$$

| Paramètre | Rôle |
|---|---|
| $v_0$ | variance initiale ($\sqrt{v_0}$ = vol courte) |
| $\theta$ | variance de long terme |
| $\kappa$ | vitesse de retour à la moyenne (demi-vie $\ln 2 / \kappa$) : pente de la structure par terme |
| $\sigma$ | volatilité de la variance : convexité du smile |
| $\rho$ | corrélation spot / variance : $\rho < 0$ crée le skew baissier |

La **condition de Feller** $2\kappa\theta > \sigma^2$ garantit que la variance ne touche jamais zéro. Elle est souvent violée par les calibrations sur actions.

### 14.2 Fonction caractéristique

On note $X_T = \ln(S_T/S_0) - (r - q)T$. Sous la forme « little Heston trap » (Albrecher et al., 2007), qui évite les discontinuités du logarithme complexe :

$$
a = \kappa - \rho\sigma i u, \qquad d = \sqrt{a^2 + \sigma^2 (iu + u^2)}, \qquad g = \frac{a - d}{a + d}
$$

$$
C(u) = \frac{\kappa\theta}{\sigma^2}\left[(a - d)T - 2\ln\frac{1 - g e^{-dT}}{1 - g}\right], \qquad D(u) = \frac{a - d}{\sigma^2}\cdot\frac{1 - e^{-dT}}{1 - g e^{-dT}}
$$

$$
\varphi_T(u) = \mathbb{E}\big[e^{iuX_T}\big] = \exp\big(C(u) + D(u)\, v_0\big)
$$

**Vol de vol qui s'annule.** $(a - d)/\sigma^2$ est écrit $A = -(iu + u^2)/(a + d)$, puisque $a^2 - d^2 = -\sigma^2(iu + u^2)$, et le logarithme comme $\ln(1 + w)$ avec $w = g(1 - e^{-dT})/(1 - g) = \sigma^2 W$, divisé par $\sigma^2$ au moyen de $\ln(1+w)/w$ (série $1 - w/2 + w^2/3$ sous $10^{-5}$). Le quotient direct s'annulait à l'arrondi quand $\sigma \to 0$ (une erreur de 2 sur un call à $\sigma = 10^{-8}$) ; cette forme tend vers Black-Scholes.

### 14.3 Prix européen : formule de Lewis

$$
C(K) = S e^{-qT} - \frac{\sqrt{SK}\, e^{-(r+q)T/2}}{\pi} \int_0^{\infty} \mathrm{Re}\!\left[e^{iux}\, \varphi_T\!\left(u - \tfrac{i}{2}\right)\right] \frac{du}{u^2 + 1/4}, \qquad x = \ln\frac{S}{K} + (r-q)T
$$

L'intégrale est calculée par quadrature de Gauss-Legendre (400 nœuds) sur $[0, U]$, avec $U = \sqrt{80 / (v_{min} T)}$ borné entre 100 et 3000. L'intégrande décroît comme $e^{-vTu^2/2}$. La fonction caractéristique ne dépend que de $T$ : elle est évaluée une seule fois par échéance pour tous les strikes. Les puts s'obtiennent par parité call-put.

**Vérifications** : avec une vol de vol quasi nulle et $v_0 = \theta$, le prix redonne Black-Scholes à $10^{-5}$ près. Il concorde aussi avec la simulation Monte Carlo de Heston.

**Échéances très courtes.** La borne d'intégration $\sqrt{80/(v_{\min} T)}$ n'est plus plafonnée à 3 000 (le plafond tronquait l'intégrale sous $T \approx 10^{-5}$ : +58 % sur un call à la monnaie à $T = 10^{-6}$). Au-delà, l'intégrale est découpée en panneaux de 400 nœuds : des panneaux croissant d'un facteur 4 depuis $[0, 2]$ (le pic de $1/(u^2 + 1/4)$), aucun plus large qu'une cinquantaine de périodes de $e^{iux}$ pour le log-moneyness le plus éloigné. Toutes les échéances cotées gardent le panneau unique utilisé pour la calibration.

### 14.4 Calibration

Points utilisés : la partie liquide du smile, soit les échéances de 14 jours ou plus, la zone $|\ln(K/S)| \le \max(0{,}08\,;\,0{,}35\sqrt{T})$, et au plus 25 options par échéance.

On minimise par moindres carrés bornés (Trust Region Reflective) les erreurs de prix normalisées par le vega Black-Scholes, qui sont au premier ordre des erreurs de volatilité implicite :

$$
\min_{v_0,\kappa,\theta,\sigma,\rho} \sum_j \left(\frac{V^{Heston}_j - V^{marché}_j}{\nu^{BS}_j}\right)^2
$$

Bornes : $v_0, \theta \in [10^{-4}, 1{,}5]$, $\kappa \in [0{,}05, 15]$, $\sigma \in [0{,}01, 3]$, $\rho \in [-0{,}99, 0{,}99]$. Point de départ : $v_0$ et $\theta$ tirés des vols implicites de la plus courte et de la plus longue échéance, $\kappa = 2$, $\sigma = 0{,}6$, $\rho = -0{,}6$.

**Paramètres en butée.** Un paramètre qui finit à moins de $10^{-4}$ fois la largeur de son intervalle d'une borne est signalé. L'optimiseur s'est alors arrêté sur la contrainte et non sur un optimum intérieur : le marché demande une valeur hors du domaine retenu (par exemple $\kappa = 15$ ou $\sigma = 3$ sur un titre très volatil), et le paramètre affiché vaut la borne. La page le dit à côté du paramètre et dans les contrôles ; la calibration n'est pas pour autant déclarée en échec, puisque l'erreur de volatilité reste mesurée et affichée.

La qualité affichée (RMSE et erreur maximale) est l'écart **exact** de volatilité implicite après inversion des prix du modèle. Sur des données synthétiques, la calibration retrouve les paramètres à $10^{-3}$ près en relatif.

### 14.5 Simulation (exotiques sous Heston)

Schéma d'Euler à troncature complète sur $(\ln S, v)$, avec 252 pas par an et des variables antithétiques. On note $v^+ = \max(v, 0)$ :

$$
\ln S_{t+\Delta} = \ln S_t + \ln\frac{P(0,t)}{P(0,t+\Delta)} - q\Delta - \tfrac{1}{2}v_t^+\Delta + \sqrt{v_t^+ \Delta}\, Z_1
$$

$$
v_{t+\Delta} = v_t + \kappa(\theta - v_t^+)\Delta + \sigma\sqrt{v_t^+\Delta}\left(\rho Z_1 + \sqrt{1-\rho^2}\, Z_2\right)
$$

**Grille de simulation.** Chaque intervalle entre deux dates d'observation est découpé en $\lceil \Delta t \cdot n_{\text{an}} \rceil$ pas égaux (même règle pour la volatilité locale, section 15.4). Le nombre de pas, donc de tirages, ne bouge pas quand les dates raccourcissent d'un jour : le theta garde des nombres aléatoires communs. L'ancienne union avec une grille uniforme ajoutait des dates quasi dupliquées et décalait tous les tirages suivants (theta instable d'une graine à l'autre).

---

## 15. Surface de volatilité SVI et volatilité locale de Dupire

*Fichier : `qplat/models/svi.py`*

### 15.1 SVI par échéance

On note $k = \ln(K/F_T)$ la log-moneyness par rapport au forward, et $w(k) = \sigma_{imp}^2(k)\,T$ la variance implicite totale. La paramétrisation SVI « raw » de Gatheral :

$$
w(k) = a + b\left(\rho\,(k - m) + \sqrt{(k-m)^2 + s^2}\right)
$$

Chaque échéance (au moins 7 jours, au moins 6 points, $|k| \le 0{,}5$) est ajustée par moindres carrés sur $w$. Des pénalités, et non des contraintes exactes, poussent vers l'absence d'arbitrage. Elles portent sur une grille qui couvre les strikes cotés et les ailes que la réplication d'un swap de variance intègre, soit $|k| \le \max(0{,}5\,;\ 10\,\sigma_{ATM}\sqrt T)$ : un ajustement contraint seulement près de la monnaie peut placer son minimum hors des données et donner une aile absurde (strike de variance de 67 % pour une vol ATM de 24 %).

- **Positivité** : $a + b\,s\sqrt{1 - \rho^2} \ge 0$.
- **Papillon** (densité risque-neutre positive), avec la fonction de Durrleman :

$$
g(k) = \left(1 - \frac{k\, w'}{2w}\right)^2 - \frac{w'^2}{4}\left(\frac{1}{w} + \frac{1}{4}\right) + \frac{w''}{2} \ \ge 0
$$

- **Ailes** : $b\,(1 + |\rho|) \le 2$. C'est la borne de Lee (2004) : la variance totale ne peut croître plus vite que $2|k|$ dans les ailes ; au-delà, le smile n'est compatible avec aucune loi de $S_T$ (formule des moments de Lee).
- **Calendrier** : $w_{T_{i+1}}(k) \ge w_{T_i}(k)$ sur $|k| \le 0{,}5$. Les échéances sont ajustées par maturité croissante, chacune contrainte à rester au-dessus de la précédente. La contrainte ne porte pas sur les ailes extrapolées, où une échéance courte mal cotée entraînerait toutes les suivantes.

Les violations qui restent sont mesurées et affichées sur $|k| \le 0{,}5$ (onglet SVI de la page Modèles).

### 15.2 Interpolation entre échéances

La variance totale est interpolée linéairement en $T$ à $k$ fixé, ce qui préserve l'absence d'arbitrage calendaire. Avant la première échéance et après la dernière, la volatilité implicite est prolongée à plat.

### 15.3 Volatilité locale de Dupire

La volatilité locale est l'unique fonction $\sigma_{loc}(S, t)$ telle que $dS/S = (r - q)\,dt + \sigma_{loc}\,dW$ reproduise tous les prix européens. Exprimée en variance totale (Gatheral, *The Volatility Surface*, éq. 1.10) :

$$
\sigma_{loc}^2(k, T) = \frac{\partial w / \partial T}{g(k, T)}
$$

$w'$ et $w''$ sont analytiques en SVI, et $\partial w/\partial T$ vient de l'interpolation entre échéances. Là où $g \le 0$ ou $\partial w / \partial T \le 0$ (arbitrage), la volatilité locale n'est pas définie et vaut NaN.

### 15.4 Simulation sous volatilité locale

On précalcule $\sigma_{loc}$ sur une grille de 60 maturités × 81 moneyness ($k \in [-1, 1]$), interpolée bilinéairement. Les trous d'arbitrage sont comblés par la volatilité implicite, et les valeurs bornées entre 1 % et 300 %. Schéma d'Euler sur $\ln S$ avec 252 pas par an :

$$
\ln S_{t+\Delta} = \ln S_t + \ln\frac{P(0,t)}{P(0,t+\Delta)} - q\Delta - \tfrac{1}{2}\sigma_{loc}^2\Delta + \sigma_{loc}\sqrt{\Delta}\, Z, \qquad \sigma_{loc} = \sigma_{loc}\!\left(\ln\frac{S_t}{F_t},\, t\right)
$$

**Vérification** : une surface plate redonne une volatilité locale plate, et le Monte Carlo sous volatilité locale reprice les vanilles de la surface à 1,5 % près en vol implicite (écart relatif mesuré sur une surface SPY de 15 à 85 jours, strikes de 0,95 à 1,05 fois le forward, 200 000 trajectoires). La volatilité locale est lue sur une grille en $k$ resserrée près de la monnaie (pas de 0,0025 sur $|k| \le 0{,}3$) : avec un pas de 0,025, l'interpolation linéaire d'un smile convexe surévaluait les vanilles courtes de 2 à 5 %.

### 15.5 Exotiques : comparaison des modèles

Le même produit (barrière en observation quotidienne, autocall) est pricé sous trois hypothèses :
- **Black-Scholes**, avec la vol implicite ATM de la surface à la maturité du produit ;
- **Heston** calibré ;
- **volatilité locale**.

Les trois modèles s'accordent sur les vanilles ATM. L'écart de prix entre eux mesure donc le **risque de modèle** dû au smile et à la dynamique de la volatilité. Un autocall avec protection basse est en général surévalué par une vol plate, qui ignore le skew baissier.

La même comparaison existe pour la digitale (avec en plus le prix « BS + pente du smile » et la formule de Lewis sous Heston), l'asiatique et le cliquet (section 11).

### 15.6 Historique de la surface

Chaque jour, la dernière photo utilisable des chaînes d'options (section 22) est calibrée par SVI, avec la courbe de taux de ce jour-là. On en garde :
- la **vol ATM à maturité constante** (1, 3, 6 et 12 mois), lue au forward ($k = 0$) sur la surface interpolée ;
- le **skew 3 mois** : $\sigma(K/F = 0{,}9) - \sigma(K/F = 1{,}1)$ à 91 jours. Il est positif quand les puts sont plus chers que les calls, ce qui est le cas habituel sur les actions ;
- la **pente** de la structure par terme : vol ATM 1 an moins vol ATM 1 mois. Elle devient négative en période de stress, quand la vol court terme s'envole ;
- une **grille** de la surface : 17 points de $K/F$ (de 0,80 à 1,20) × 9 maturités (14 jours à 18 mois). Une case au-delà de la dernière échéance cotée ce jour-là reste vide : on n'extrapole pas. Un jour dont les échéances ne dépassent pas 3 mois (téléchargement partiel) est ignoré.

La page affiche ces séries, et la surface en 3D à une date passée ou sa variation depuis cette date. Le calcul tourne à chaque rafraîchissement des options (table `vol_surface_history`). L'historique remonte aussi loin que les photos d'options stockées, car le rafraîchissement en garde une par jour au-delà d'une semaine.

**Vérification** : sur des chaînes synthétiques pricées avec un smile connu, la vol ATM et le skew sont retrouvés à 0,3 point près.

Un jour dont le seul relevé n'a aucune cotation à deux côtés (téléchargement avant l'ouverture : derniers prix seulement) n'est pas une observation de marché : il est sauté.

---

## 16. Portefeuille et gestion des risques

*Fichiers : `qplat/risk/portfolio.py`, `api/routers/portfolio.py`*

### 16.1 Positions et valorisation

Types de positions : actions, options européennes ou américaines, barrières, digitales, asiatiques, cliquets, autocalls, obligations, futures sur indices, CDS, caps et floors, options de change EUR/USD, swaps de variance. Les maturités sont saisies en dates et converties en ACT/365F à la date de valorisation.

Chaque position est valorisée avec le pricer adapté :

| Type | Pricer |
|---|---|
| Option européenne | Black-Scholes |
| Option américaine | arbre CRR à 200 pas |
| Barrière | formule fermée (BGK si l'observation est discrète) |
| Digitale | formule fermée de Black-Scholes |
| Asiatique | Monte Carlo avec variable de contrôle (arithmétique), formule fermée (géométrique), 20 000 trajectoires |
| Cliquet | Monte Carlo, 20 000 trajectoires |
| Autocall | Monte Carlo, 20 000 trajectoires |
| Obligation | actualisation sur la courbe |
| Future | portage, avec une valeur égale à $(F - F_{entrée})$ × nominal |
| Cap / floor | caplets en Black-76 ou Bachelier sur la courbe de la devise (section 21.1) ; strike ATM figé à l'ajout ; quantité = nominal |
| Swap de variance | variance réalisée depuis le départ (historique) + strike juste de la durée restante répliqué sur la surface SVI (section 12.5) ; quantité = notionnel vega |
| Option de change | Garman-Kohlhagen à la vol du smile de la position (ATM, RR et BF saisis) au strike ; sous-jacent EUR/USD ; quantité = nominal en EUR |
| CDS | bootstrap de la courbe de spreads de la position, puis jambes ISDA (section 20) ; quantité = nominal, positive pour un acheteur de protection |

**Données de marché** : dernier cours, dividende, courbe de la devise. La volatilité est la vol ATM de la surface SVI à la maturité de la position quand le sous-jacent a des options cotées, sinon la vol réalisée sur un an.

**Produits en cours de vie.** Une asiatique ou un cliquet commencé avant la date de valorisation a déjà des fixings observés. Ils sont lus dans l'historique des cours en base : dernier cours de clôture à la date du fixing ou avant. Si l'historique manque, c'est le spot actuel qui est utilisé.
- **Asiatique** : les fixings passés entrent dans la moyenne. La formule géométrique, l'approximation de Lévy et le Monte Carlo moyennent sur les $n$ fixings du contrat, dont $n_{passés}$ sont déjà connus.
- **Cliquet** : les périodes terminées sont accumulées (somme des rendements bornés localement). La période en cours a un niveau de référence figé, le cours au dernier reset ; au départ, c'est le niveau initial fixé à l'ajout de la position. Dès qu'il est lancé, le cliquet a donc un delta non nul, alors qu'il en a un nul avant son départ.
- Une fois tous les fixings connus, la valeur est le payoff, sans plus aucune sensibilité.

Pour le theta, un fixing qui tombe pendant le décalage d'un jour est fixé au spot du jour.

**Échéance et flux du jour.** Une option, digitale, barrière ou option de change qui expire à la date de valorisation vaut son payoff au spot du jour (valeur intrinsèque, delta de 0 ou ±1) ; pour une barrière, l'état activé ou désactivé est lu sur le spot du jour, comme le fait la formule fermée avant l'échéance. Une option expirée la veille ou avant ne vaut plus rien dans le book (elle est réglée). Une obligation ne compte plus dans son prix un flux payé à la date de valorisation : ce flux est encaissé, et l'explication du P&L le compte comme tel (section 16.5).

**Caps déjà lancés.** L'échéancier est construit sur les dates du contrat. Les caplets dont le paiement est passé sont ignorés. Le caplet de la période en cours a déjà été fixé, mais les fixings SOFR / Euribor ne sont pas stockés : il est valorisé à sa valeur intrinsèque, avec un fixing approché par le taux de la courbe jusqu'à sa date de paiement.

**Options de change.** Le risque de change est tenu à part du risque actions. Le delta EUR/USD des options de change est affiché séparément du delta cash (qui reste l'exposition actions équivalente), EUR/USD n'entre pas dans la VaR historique et ne subit pas les chocs de spot actions. Il a ses propres chocs de ±2, 5 et 10 %, qui revalorisent les options de change et, de façon cohérente, la conversion en euros de toutes les positions en dollars : un choc $x$ multiplie EUR/USD par $1 + x$ et le taux de conversion USD → EUR par $1/(1 + x)$. Le choc de vol des stress tests translate la vol ATM du smile coté de la position. Le rho additionne les sensibilités aux taux USD et EUR, puisque les chocs de taux translatent les deux courbes. Le vega des caps est exprimé pour 1 % de vol log-normale ou 1 bp de vol normale, selon le modèle.

**Swaps de variance.**
- **Strike** : par défaut, le strike juste du jour pour toute la période, figé à l'ajout.
- **Delta** : nul.
- **Gamma** : chaque rendement quotidien $r$ ajoute $10^4 r^2 / T$ points de variance. Le P&L d'un mouvement de 1 % vaut donc $N_{var}/T$ (actualisé), un terme exactement quadratique qui entre dans la VaR historique comme un gamma.
- **Vega** : pour un point de vol implicite sur la durée restante. Le choc de vol des stress tests translate la vol implicite restante ; le choc de spot ne réévalue pas le swap (surface figée), son effet de variance réalisée passe par le gamma.
- **Theta** : la variation de valeur d'une journée sans mouvement, à surface inchangée en temps restant. La variance implicite de cette journée n'est pas réalisée : l'acheteur de variance paie ce portage.
- **Avant la date de départ** : la variance implicite est la variance forward entre le départ $t_1$ et l'échéance $t_2$, $\sigma^2_{fwd} = \big(\sigma^2(t_2)\,t_2 - \sigma^2(t_1)\,t_1\big)/(t_2 - t_1)$. Aucun rendement n'est encore compté : le gamma est nul, et le theta ne fait que rapprocher la date de départ.

Les montants sont convertis en **euros**, avec le dernier taux EUR/USD stocké en base. Les positions sont enregistrées dans la table SQLite `positions` (conditions du contrat en JSON, prix d'entrée par unité).

### 16.2 Sensibilités agrégées

Pour une position de quantité $Q$ et de multiplicateur $M$, avec $fx$ le taux de change vers l'euro :

$$
\Delta_{cash} = \Delta\, S\, Q M \cdot fx, \qquad \Gamma_{1\%} = \tfrac{1}{2}\, \Gamma\, (0{,}01\, S)^2\, Q M \cdot fx
$$

$\Gamma_{1\%}$ est le P&L du terme de gamma pour un mouvement de 1 % du sous-jacent. Le vega est donné pour 1 point de vol, le theta par jour, le rho pour 1 % de taux, et la DV01 pour les obligations et les CDS. Les agrégats sont présentés par sous-jacent, par book et par type d'instrument.

**Positions CDS.**
- **CS01** : variation pour +1 bp sur toute la courbe de spreads.
- **Jump-to-default** : P&L si l'émetteur fait défaut immédiatement, $\pm N(1-R) - V$.
- **Theta** : valeur un jour plus tard à courbes de spreads et de taux inchangées (roll-down), plus la prime payée sur la journée, $\mp N\,c/360$. La valeur affichée ne contient pas la prime courue : celle-ci est un flux, compté dans le P&L réel (section 16.5).
- **Rho** : IR01 × 100.

Ces mesures sont agrégées, avec en plus le pire défaut isolé et le nominal net de protection. Une position CDS garde sa courbe de spreads dans ses paramètres. On la met à jour depuis la liste des positions. Le prix d'entrée est conservé, si bien que l'effet de l'écartement ou du resserrement des spreads apparaît dans le P&L.

### 16.3 Stress tests

Chaque scénario est une **revalorisation complète** du book :

- **Grille actions × volatilité** : chocs relatifs sur tous les sous-jacents actions (EUR/USD exclu) de −20 % à +20 %, croisés avec des chocs absolus de vol de −5 à +10 points.
- **Chocs de taux** : translations parallèles de ±50 et ±100 points de base, appliquées à toutes les courbes. Pour les CDS, les spreads cotés sont conservés et la courbe de défaut est re-bootstrapée.
- **Chocs de spreads de crédit** : translations de −25, +25, +50, +100 et +200 bp de toutes les courbes CDS, avec revalorisation complète.
- **Chocs de change** : EUR/USD de −10 % à +10 %, qui revalorisent les options de change et la conversion en euros des positions en dollars.

Sous un choc de vol, la vol ATM du smile d'une option de change a le même plancher de 1 % que les vols actions. Une position valorisée dans le cas de base mais qui ne se revalorise pas sous un choc est sortie du P&L de ce scénario et listée sous la grille, avec le choc et l'erreur. Elle n'est jamais comptée à zéro, ce qui afficherait la perte de toute sa valeur.

La VaR historique ne porte que sur les sous-jacents actions ; le change passe par ses propres chocs. Il n'existe pas d'historique public de spreads CDS : le risque de crédit est donc mesuré par les chocs de spreads et le jump-to-default.

### 16.4 Value at Risk et Expected Shortfall (1 jour)

**VaR historique.** On rejoue les rendements journaliers réels, sur les dates communes à tous les sous-jacents du book (environ 2 ans). Le P&L de chaque scénario $s$ est approché à l'ordre 2 (delta-gamma) :

$$
\text{P\&L}_s = \sum_{i} \left[\Delta_{cash,i}\, r_{i,s} + \tfrac{1}{2}\,\Gamma_i S_i^2\, r_{i,s}^2\right]
$$

$$
\text{VaR}_\alpha = -\,\text{quantile}_{1-\alpha}(\text{P\&L}), \qquad \text{ES}_\alpha = -\,\mathbb{E}\big[\text{P\&L} \mid \text{P\&L} \le -\text{VaR}_\alpha\big]
$$

**VaR paramétrique (delta-normale).** Avec $\Sigma$ la matrice de covariance des rendements sur le même historique :

$$
\text{VaR}_\alpha = z_\alpha \sqrt{\Delta_{cash}^\top\, \Sigma\, \Delta_{cash}}, \qquad z_{95\%} = 1{,}645, \quad z_{99\%} = 2{,}326
$$

La VaR couvre le risque actions. Les risques de taux et de volatilité sont mesurés par les stress tests.

### 16.5 Explication du P&L

On compare la revalorisation complète à la clôture précédente et au dernier cours, en décomposant pour chaque position :

$$
\text{P\&L} = \underbrace{\Delta_{cash}\, r}_{\text{delta}} + \underbrace{\Gamma_{1\%}\left(\frac{r}{1\%}\right)^2}_{\text{gamma}} + \underbrace{\Theta \cdot \text{jours}}_{\text{theta}} + \text{résiduel}
$$

Le P&L réel est la variation de valeur **plus les flux encaissés** entre les deux dates : coupons et remboursements des obligations, prime des CDS ($\mp N\,c \cdot \text{jours}/360$). Sans eux, un jour de coupon se lirait comme une perte du coupon. Le theta compte les mêmes flux sur une journée.

Un résiduel faible valide les sensibilités. Un résiduel important signale des effets d'ordre supérieur ou un saut de marché.

**Simplifications** : l'état « coupons manqués » des autocalls déjà en vie n'est pas suivi ; la volatilité et les taux sont supposés inchangés dans l'explication du P&L.

---

## 17. Allocation de portefeuille

*Fichiers : `qplat/allocation/estimation.py`, `qplat/allocation/optimize.py`, `qplat/allocation/backtest.py`, `api/routers/allocation.py`*

### 17.1 Données

L'univers est celui de la plateforme : actions, ETF et indices, avec environ 2 ans de clôtures quotidiennes. Les rendements sont calculés en **euros**. Un actif en dollars vu par un investisseur européen vaut $P_{EUR} = P_{USD} / \text{EURUSD}$ : son rendement inclut le risque de change. Seules les dates où tous les actifs cotent sont gardées. Tout est annualisé avec 252 jours.

### 17.2 Estimation et erreur d'estimation

**Covariance de Ledoit et Wolf (2004).** La covariance empirique $S$ est rétrécie vers une cible $F = m I$, où $m$ est la variance moyenne. L'intensité est estimée sur les données :

$$
\hat\Sigma = \delta^* F + (1 - \delta^*) S, \qquad \delta^* = \min\left(1, \frac{\hat b^2}{\hat d^2}\right), \quad \hat d^2 = \frac{\|S - F\|^2}{p}, \quad \hat b^2 = \frac{1}{n^2 p}\sum_t \|x_t x_t' - S\|^2
$$

La matrice obtenue est toujours définie positive, et $\delta^*$ diminue quand le nombre d'observations augmente.

**Rendements espérés de James et Stein (Jorion, 1986).** Les moyennes sont rétrécies vers la moyenne commune $\bar\mu$ :

$$
\hat\mu_{JS} = w\, \bar\mu \mathbf{1} + (1 - w)\, \hat\mu, \qquad w = \min\left(1, \frac{p - 2}{n\,(\hat\mu - \bar\mu\mathbf 1)' \hat\Sigma^{-1} (\hat\mu - \bar\mu \mathbf 1)}\right)
$$

Sur 2 ans de données, $w = 1$ : les écarts entre rendements moyens ne sont pas statistiquement distinguables. C'est la raison principale des mauvaises performances de la moyenne-variance « naïve » (Michaud, 1989).

### 17.3 Problème d'optimisation

$$
\max_w \; \mu' w - \frac{\gamma}{2} w' \Sigma w - \lambda_1 \|w\|_1 - \lambda_2 \|w\|_2^2 - \frac{c}{h}\, \|w - w_0\|_1
$$

$$
\text{s.c.} \quad \mathbf 1' w = 1, \qquad -s_{max} \le w_i \le w_{max}
$$

- **γ** : aversion au risque.
- **$\lambda_1$, $\lambda_2$** : pénalités elastic-net (LASSO et ridge).
- **$c$** : coût proportionnel. Il est amorti sur la durée de détention $h$ (en années) pour être comparable à un rendement annuel.
- **$w_0$** : le portefeuille actuel (1/N par défaut).

Les termes non dérivables sont rendus lisses en dédoublant les variables : $w = u - v$ et $w - w_0 = b - s$, avec $u, v, b, s \ge 0$. On obtient un programme quadratique résolu par SLSQP, avec gradients exacts. Les variables inutiles sont supprimées : $v$ en long-only, $(b, s)$ sans coûts.

**Résultats fermés utilisés comme tests**, sans autre contrainte que le budget :

$$
w_{GMV} = \frac{\Sigma^{-1}\mathbf 1}{\mathbf 1'\Sigma^{-1}\mathbf 1}, \qquad w^* = w_{GMV} + \frac{1}{\gamma}\left( \Sigma^{-1}\mu - \frac{\mathbf 1'\Sigma^{-1}\mu}{\mathbf 1'\Sigma^{-1}\mathbf 1}\Sigma^{-1}\mathbf 1 \right), \qquad \sigma^2(\bar\mu) = \frac{a\bar\mu^2 - 2b\bar\mu + c}{ac - b^2}
$$

avec $a = \mathbf 1'\Sigma^{-1}\mathbf 1$, $b = \mathbf 1'\Sigma^{-1}\mu$, $c = \mu'\Sigma^{-1}\mu$.

**Frontière efficiente.** On cherche la variance minimale pour une grille de rendements cibles, du portefeuille de variance minimale au rendement maximal atteignable. La page superpose trois frontières :
- la frontière sans contrainte (formule fermée) ;
- la frontière avec ventes à découvert bornées ;
- la frontière long-only.

**Portefeuille tangent** (Sharpe maximal) : on prend le meilleur point de la grille, puis on affine par une recherche par section dorée sur le rendement cible.

**Contributions au risque** : $RC_i = w_i (\Sigma w)_i / w'\Sigma w$, qui somment à 1. **Nombre effectif d'actifs** : $1/\sum w_i^2$.

### 17.4 LASSO et elastic-net

En long-only, $\|w\|_1 = \mathbf 1' w = 1$ est constant : la pénalité L1 ne change rien. La contrainte de non-vente à découvert agit alors elle-même comme une régularisation (Jagannathan et Ma, 2003). Avec des ventes à découvert, la pénalité L1 réduit l'exposition brute et met des poids exactement à zéro (Brodie et al., 2009).

L'onglet LASSO trace le chemin de régularisation du portefeuille de variance minimale :
- la covariance est estimée sur les 60 % premiers jours ;
- la volatilité est mesurée sur les 40 % suivants ;
- on suit, selon $\lambda_1$, le nombre d'actifs, l'exposition brute et les volatilités dans et hors échantillon.

C'est l'arbitrage biais-variance : la vol dans l'échantillon augmente avec $\lambda_1$, tandis que la vol hors échantillon baisse d'abord, puis remonte.

### 17.5 Backtest hors échantillon

Le backtest est *walk-forward*. À chaque rebalancement $t$ (tous les 21 jours par défaut), la règle ne voit que les rendements des $W$ jours qui précèdent $t$, strictement ; un test vérifie l'absence de *look-ahead*. Les poids dérivent ensuite avec les prix. Les coûts $c \sum_i |w_i^{new} - w_i^{drift}|$ sont prélevés à chaque rebalancement.

Les stratégies comparées sont :
- **1/N** ;
- **minimum variance long-only** (Ledoit-Wolf, poids plafonnés) ;
- **moyenne-variance** avec moyennes empiriques et ventes à découvert ;
- **moyenne-variance long-only** avec shrinkage ;
- **minimum variance elastic-net** avec shorts ;
- **moyenne-variance pénalisée par les coûts**.

On mesure le rendement annualisé, la volatilité, le Sharpe (taux EUR 3 mois), le drawdown maximal, la rotation et les coûts cumulés.

Le résultat reproduit celui de DeMiguel, Garlappi et Uppal (2009) :
- le 1/N est difficile à battre ;
- la moyenne-variance aux moyennes empiriques avec shorts accumule une rotation énorme et une volatilité élevée ;
- le minimum variance donne la volatilité la plus faible ;
- les contraintes, le shrinkage et la pénalisation des coûts réduisent l'erreur d'estimation et la rotation.

Avec 2 ans d'historique, l'échantillon reste court : les écarts sont indicatifs.

---

## 18. Recherche : portefeuilles volatility-managed

*Fichiers : `qplat/research/vol_managed.py`, `api/routers/research.py`*

### 18.1 Données

Les facteurs quotidiens de la bibliothèque de Kenneth French sont téléchargés une fois par semaine dans la table `factor_returns` :
- marché (Mkt-RF), taille (SMB) et valeur (HML), depuis juillet 1926 ;
- momentum, depuis novembre 1926 ;
- rentabilité (RMW) et investissement (CMA), depuis juillet 1963 ;
- taux sans risque.

Les rendements mensuels sont obtenus en composant les rendements quotidiens. La variance réalisée d'un mois est la somme des carrés des écarts des rendements quotidiens à leur moyenne du mois :

$$
RV_t = \sum_{d \in t} \left( f_d - \bar f_t \right)^2
$$

### 18.2 La stratégie (Moreira et Muir, 2017)

$$
f^\sigma_{t+1} = \frac{c}{RV_t}\, f_{t+1}
$$

L'exposition au mois $t+1$ est inversement proportionnelle à la variance réalisée du mois $t$. Deux versions sont proposées :
- **Comme dans l'article**, $c$ est choisi sur tout l'échantillon pour que $f^\sigma$ ait la même volatilité que $f$.
- **En temps réel**, $c_t$ n'utilise que le passé : rapport des écarts-types de $f$ et de $f/RV$ sur une fenêtre croissante, après 10 ans d'historique. Sur une sous-période (une décennie par exemple), $c_t$ garde tout l'historique antérieur au mois $t$, et pas seulement les mois de la fenêtre.

Deux options de robustesse s'ajoutent :
- un plafond de levier ;
- des coûts proportionnels à la variation d'exposition, $|w_t - w_{t-1}|$.

### 18.3 Le test

$$
f^\sigma_{t+1} = \alpha + \beta f_{t+1} + \varepsilon_{t+1}
$$

Les écarts-types sont de Newey et West (6 retards, noyau de Bartlett). L'**appraisal ratio** $\alpha / \sigma_\varepsilon$ (annualisé) mesure le gain de Sharpe obtenu en combinant $f$ et $f^\sigma$ :

$$
SR_{new}^2 = SR_{f}^2 + \left(\frac{\alpha}{\sigma_\varepsilon}\right)^2
$$

Un alpha positif signifie que la stratégie élargit la frontière moyenne-variance. Comme robustesse, on calcule aussi l'alpha contre les trois facteurs Fama-French.

**Réplication.** Sur 1926-2015 (l'échantillon de l'article), le facteur marché donne α = 4,9 % par an, β = 0,60 et un appraisal ratio de 0,33, comme le Tableau I de Moreira et Muir. Ces trois chiffres sont recalculés par la suite de tests sur le panel mensuel du facteur marché figé dans `tests/data/ff_mkt_rf_monthly_1926_2015.csv` (1 074 mois, juillet 1926 à décembre 2015). L'effet est fort sur le marché, le momentum et la rentabilité, faible ou nul sur la taille et l'investissement.

### 18.4 Pourquoi ça marche

On classe les mois en quintiles de variance réalisée du mois précédent. Du quintile le plus calme au plus agité :
- la volatilité du mois suivant augmente fortement, car la volatilité est persistante ;
- le rendement moyen n'augmente pas en proportion.

Le rapport moyenne / variance, qui fixe l'exposition optimale $w^* = \mu / (\gamma \sigma^2)$ d'un investisseur moyenne-variance, baisse donc avec la volatilité passée. Réduire l'exposition après un mois agité suit cette règle. La stratégie évite aussi une partie des krachs, qui arrivent dans des périodes déjà volatiles : 1929-1932, 2008, et le krach du momentum de 2009.

### 18.5 Limites

- **Constante en temps réel.** L'alpha baisse nettement quand $c$ est estimé sans regarder le futur (Cederburg, O'Doherty, Wang et Yan, 2020).
- **Levier.** L'exposition dépasse 10 fois le facteur après des mois très calmes. La plafonner réduit l'alpha.
- **Implémentation.** Le marché est négociable (futures), mais les facteurs long-short sont des portefeuilles théoriques, sans coûts de transaction ni contraintes de vente à découvert.
- **Stabilité dans le temps.** L'alpha varie beaucoup d'une décennie à l'autre (graphique par décennie).

---

## 19. Théorie appliquée : réplication, couverture, calcul stochastique, P et Q, taux court, régression prédictive

*Fichiers : `qplat/theory/replication.py`, `qplat/theory/hedging.py`, `qplat/theory/stochastic.py`, `qplat/theory/measures.py`, `qplat/theory/vasicek.py`, `qplat/theory/predictive.py`, `api/routers/theory.py`*

### 19.1 Réplication dans l'arbre binomial

À chaque période, l'action passe de $S$ à $uS$ ou $dS$, et le compte en banque est multiplié par le taux brut $R$. À chaque nœud, l'option est répliquée par $\Delta$ actions et $B$ en banque :

$$
\Delta = \frac{V_u - V_d}{S_u - S_d}, \qquad B = \frac{V_u - \Delta S_u}{R}, \qquad V = \Delta S + B = \frac{\pi V_u + (1-\pi) V_d}{R}, \qquad \pi = \frac{R - d}{u - d}
$$

La probabilité risque-neutre $\pi$ existe et vaut entre 0 et 1 si et seulement si $d < R < u$. Sinon, l'arbre est refusé, car il existe un arbitrage. Sous $\pi$, $\mathbb E_Q[S_1/S_0] = R$ : l'action rapporte le taux sans risque.

**Vérifications** sur l'exemple du cours ($S_0 = 100$, $u = 1{,}2$, $d = 0{,}8$, $R = 1{,}05$, put $K = 110$, tous testés) :
- **Une période** : $P_0 = 10{,}714$, $\Delta = -0{,}75$, $B = 85{,}714$.
- **Deux périodes** : $P_0 = 11{,}820$ ; aux nœuds intermédiaires, $(\Delta, B) = (-0{,}2917 ; 40)$ et $(-1 ; 104{,}762)$.
- **Probabilités des chemins** : $Q(S_2 = 96) = 2 \times 0{,}625 \times 0{,}375 = 0{,}46875$, et la valorisation directe $\sum Q \times \text{payoff} / R^N$ redonne le prix de l'induction.
- **Autofinancement** : le portefeuille posé au nœud parent vaut, à chaque nœud enfant, exactement l'option. La page l'affiche pour chaque nœud.
- **Convergence** : avec $u = e^{\sigma\sqrt{\Delta t}}$ et $d = 1/u$, l'arbre converge vers Black-Scholes.

**Market maker.** Le teneur de marché vend à l'ask, garde la marge (ask − prix) et rebalance le long d'un chemin choisi. Chaque achat ou vente d'actions est financé par le compte en banque, et la couverture paie exactement le client à l'échéance, quel que soit le chemin.

### 19.2 Couverture dynamique en delta

On vend une option au prix de Black-Scholes avec la vol implicite $\sigma_i$, puis on la couvre $N$ fois. Le sous-jacent suit un mouvement brownien géométrique sous la probabilité réelle : drift $\mu$ et vol réalisée $\sigma_r$, en simulation exacte. Le cash rapporte $r$ et les actions détenues touchent le dividende.

- **Indépendance du drift.** Avec $\sigma_r = \sigma_i$, le P&L moyen est nul quel que soit $\mu$, à l'erreur de discrétisation près. Le prix est le coût de la réplication ; Girsanov change le drift, pas la volatilité.
- **Erreur de couverture.** Elle décroît en $1/\sqrt N$, car la variation quadratique $(dS)^2 = \sigma^2 S^2 dt$ devient déterministe. Approximation de Derman et Kamal :

$$
\text{sd}(\text{P\&L}) \approx \sqrt{\pi/4}\; \mathcal V\, \sigma / \sqrt N
$$

où $\mathcal V$ est le vega. L'écart avec la simulation est inférieur à 10 % (test automatique).

- **Gamma contre theta.** Sur un pas, la position vendue et couverte gagne

$$
\tfrac12\, \Gamma S^2 \left( \sigma_i^2\, dt - \left(\tfrac{dS}{S}\right)^2 \right)
$$

Si $\sigma_r \ne \sigma_i$ :
- couverte avec le delta à la vol implicite, la position a un P&L qui dépend du chemin, de moyenne $\approx \tfrac12 \int \Gamma S^2 (\sigma_i^2 - \sigma_r^2)\, dt$ ;
- couverte avec le delta à la vol réalisée, elle verrouille $BS(\sigma_i) - BS(\sigma_r)$, avec moins de dispersion (Carr, 2005 ; Ahmad et Wilmott, 2005).

### 19.3 Sur données réelles

Chaque mois, on vend un call SPY à la monnaie à 21 jours. Son prix est fixé au VIX du jour (vol implicite à 30 jours du S&P 500). On le couvre ensuite chaque jour avec les vrais cours de clôture, au taux USD et avec le dividende de SPY. Le P&L mensuel :
- est corrélé à 0,99 avec la prévision gamma-theta ;
- gagne la plupart des mois, parce que la vol réalisée est en général sous le VIX ;
- perd lors des mois agités.

C'est la prime de risque de variance de la section 12.6, pondérée par le gamma.

### 19.4 Calcul stochastique, vérifié numériquement

Les résultats classiques du calcul stochastique sont recalculés sur des milliers de trajectoires browniennes simulées exactement : $\Delta B = \sqrt{\Delta t}\, Z$.

- **Scaling.** $B_t \sim N(0, t)$ : les trajectoires restent dans la bande $\pm 1{,}96\sqrt t$ avec une probabilité de 95 %.
- **Variation totale.** $\mathbb E\left[\sum |\Delta B_i|\right] = N \sqrt{T/N}\, \mathbb E|Z| = \sqrt{2NT/\pi} \to \infty$. Les trajectoires n'ont pas de longueur finie, donc l'intégrale de Riemann-Stieltjes ne s'applique pas.
- **Variation quadratique.** $\sum (\Delta B_i)^2 \to T$, de variance $2T^2/N \to 0$ : c'est la règle $(dB)^2 = dt$.
- **Point d'évaluation.** La somme au point gauche $L_N = \sum B_{t_i} \Delta B_i$ tend vers $\tfrac12 B_T^2 - \tfrac12 T$ (d'espérance nulle : l'intégrale d'Itô est une martingale). La somme au point droit $R_N$ tend vers $\tfrac12 B_T^2 + \tfrac12 T$ (d'espérance $T$), car $R_N - L_N = \sum (\Delta B_i)^2$. Le lemme d'Itô le retrouve : $d(B^2) = 2B\,dB + dt$.
- **Martingales.** $B_t$, $B_t^2 - t$ et $e^{\lambda B_t - \lambda^2 t/2}$ ont une espérance constante. $B_t^2$ et $e^{\lambda B_t}$ dérivent, avec $\mathbb E[e^{\lambda B_t}] = e^{\lambda^2 t/2}$ (la transformée de Laplace de l'exercice 3).

### 19.5 Girsanov et échantillonnage préférentiel

Avec $Y = dQ/dP = \exp(\theta B_T - \tfrac12\theta^2 T)$, on a $\mathbb E_P[Y] = 1$ et, sous $Q$, $B_T \sim N(\theta T, T)$ : la densité est la densité sous $P$ multipliée par $Y$. Les trajectoires possibles ne changent pas, seuls leurs poids changent ; la dérive bouge, pas la volatilité. La page vérifie $\mathbb E_P[Y] \approx 1$ et $\mathbb E_P[Y B_T] = \theta T$.

**Application.** On lit le théorème dans l'autre sens : on simule sous une mesure où l'événement rare devient typique, puis on corrige par $dP/dQ$ (section 7.3). La page compare le Monte Carlo simple et l'échantillonnage préférentiel sur un call, un put ou une digitale très hors de la monnaie :
- le prix exact, la réduction de variance et la convergence ;
- l'erreur standard en fonction de $\theta$. Elle est minimale près de $\theta^*$ et remonte au-delà, quand quelques poids deviennent énormes.

### 19.6 Monde réel P et risque-neutre Q sur un vrai titre

**Deux lognormales, une seule vol.** Sous $P$, $\ln S_T \sim N\big(\ln S_0 + (\mu - q - \tfrac12\sigma^2)T,\ \sigma^2 T\big)$ ; sous $Q$, $\mu$ est remplacé par $r$. Girsanov change la dérive de $\lambda = (\mu - r)/\sigma$, le prix de marché du risque, et laisse $\sigma$ inchangée : les deux lois utilisent la vol implicite à la monnaie de la maturité. Pour une lognormale, $\text{mode} = e^{m - s^2} < \text{médiane} = e^{m} < \text{moyenne} = e^{m + s^2/2}$, avec $m$ et $s^2$ la moyenne et la variance de $\ln S_T$. Sous $Q$, la moyenne est le forward $S_0 e^{(r-q)T}$.

**Le $Q$ du marché (Breeden-Litzenberger, 1978).** Avec $C(K) = D\,\mathbb E_Q[(S_T - K)^+]$ :
$$Q(S_T \le K) = 1 + \frac{1}{D}\frac{\partial C}{\partial K}, \qquad q(K) = \frac{1}{D}\frac{\partial^2 C}{\partial K^2}.$$
Les prix de calls viennent de la surface SVI (section 15) sur une grille uniforme de 2 001 strikes, de $F e^{-12\sigma\sqrt T}$ à $F e^{6\sigma\sqrt T}$, et les dérivées sont prises par différences finies centrées. Contrôles affichés : masse de la densité, $\mathbb E_Q[S_T]$ contre le forward (écart de l'ordre de 0,01 % sur SPY), masse négative (arbitrage papillon), masse hors de la grille. Le skew épaissit la queue gauche : à vol ATM égale, $Q(S_T < 0{,}8\,S_0)$ à 3 mois est d'environ 6 % pour SPY, contre 1,5 % pour la lognormale. Pour garder la moyenne au forward, la médiane et le mode remontent au-dessus du spot.

**Le rendement espéré $\mu$.** Trois sources possibles :
- CAPM : $\mu = r + \beta \cdot \text{prime}$, avec $\beta$ estimé contre SPY sur l'historique et la prime de marché égale à la moyenne arithmétique du facteur marché de Fama-French depuis 1926 (environ 7,8 % par an) ;
- historique du titre : $\hat\mu = 252\,\overline{\Delta \ln S} + \tfrac12\hat\sigma^2 + q$, d'erreur standard $\hat\sigma/\sqrt{\text{années}}$, soit environ 12 points pour SPY sur deux ans. C'est la raison du CAPM par défaut ;
- une valeur libre.

La page superpose aussi la loi empirique : les rendements historiques sur l'horizon, en fenêtres qui se chevauchent et donc très corrélées.

**Éventail et noyau de prix.** Les quantiles à 5, 50 et 95 % sont tracés selon l'horizon sous $P$, sous $Q$ lognormale et sous le $Q$ du marché. Le rapport $q/p$ est la densité des prix d'état au facteur d'actualisation près. Pour deux lognormales, il vaut $\exp(-\lambda W_T - \tfrac12\lambda^2 T)$, décroissant en $S_T$ quand $\mu > r$. Avec le smile, il est beaucoup plus pentu à gauche, et sa forme non monotone autour du spot est le *pricing kernel puzzle* (Jackwerth, 2000).

**Tests.** Sur un smile plat, Breeden-Litzenberger redonne la lognormale (densité à $10^{-5}$ près, fonction de répartition à $10^{-5}$ près, moyenne égale au forward). Sont aussi testés : l'ordre mode < médiane < moyenne et les formules fermées, un décalage de tous les quantiles de $e^{(\mu - r)T}$ entre $P$ et $Q$, la queue gauche plus épaisse sous un skew avec la moyenne inchangée, la décroissance du noyau quand $\mu > r$, et l'erreur standard de $\hat\mu$ sur 40 ans simulés.


### 19.7 Taux court : Ornstein-Uhlenbeck et Vasicek

*Fichier : `qplat/theory/vasicek.py`*

**Le processus.** Le taux court suit $dr = \kappa(\theta - r)\,dt + \sigma\, dW$ : il est rappelé vers $\theta$ à la vitesse $\kappa$. Sa loi est gaussienne :

$$
\mathbb E[r_t] = \theta + (r_0 - \theta)e^{-\kappa t}, \qquad \text{Var}(r_t) = \frac{\sigma^2}{2\kappa}\left(1 - e^{-2\kappa t}\right)
$$

La loi stationnaire est $N(\theta, \sigma^2/2\kappa)$ et la demi-vie d'un écart à la moyenne vaut $\ln 2 / \kappa$.

**Données.** Taux 3 mois sur des décennies, téléchargés une fois par semaine dans la table `short_rates` :
- USD : bons du Trésor à 3 mois depuis 1990, publiés par le Trésor américain (rendement simple, converti en taux continu $\ln(1 + 0{,}25\,y)/0{,}25$) ;
- EUR : taux zéro 3 mois de la courbe AAA de la BCE depuis 2004 (déjà continu).

L'échantillon est la dernière observation de chaque mois (par défaut), de chaque semaine, ou chaque jour.

**Estimation par régression.** Échantillonné au pas $\Delta t$, le processus est exactement un AR(1) :

$$
r_{t+\Delta t} = a + b\, r_t + \varepsilon, \qquad b = e^{-\kappa \Delta t}, \quad a = \theta(1 - b), \quad \text{Var}(\varepsilon) = \frac{\sigma^2 (1 - b^2)}{2\kappa}
$$

Les moindres carrés ordinaires donnent $\hat a$, $\hat b$ et l'écart-type des résidus, d'où $\hat\kappa = -\ln \hat b / \Delta t$, $\hat\theta = \hat a / (1 - \hat b)$ et $\hat\sigma$. Les écarts-types de $\hat\kappa$ et $\hat\theta$ viennent de la méthode delta ; l'intervalle de la demi-vie est l'image de l'intervalle à 95 % sur $b$. Si $\hat b \ge 1$, aucun rappel n'est détecté et le processus n'est pas estimé.

**Biais de petit échantillon.** La pente $\hat b$ est biaisée vers le bas, d'environ $-(1 + 3b)/n$ (Kendall, 1954), donc $\hat\kappa$ surestime le rappel. La page le montre par Monte Carlo : 400 trajectoires de même longueur sont simulées exactement avec les paramètres estimés pris comme vrais, et $\kappa$ est réestimé sur chacune. Sur les taux américains mensuels depuis 1990, $\hat\kappa \approx 0{,}12$ (demi-vie de 6 ans), mais l'intervalle à 95 % de la demi-vie va de 3 à 52 ans et la moyenne simulée de $\hat\kappa$ dépasse la vraie valeur de près de moitié. Corrigée du biais de Kendall, la pente est presque égale à 1 : le retour à la moyenne des taux est à peine identifiable. C'est le même biais que celui de Stambaugh (1999) pour les régressions prédictives sur une variable persistante.

**Instabilité.** Les paramètres sont réestimés depuis plusieurs dates de début. Depuis 2009, les taux partent de zéro pour finir vers 4 à 5 % : la pente dépasse 1 et aucun rappel n'apparaît. $\theta$ et la demi-vie changent du tout au tout d'un régime de politique monétaire à l'autre.

**Courbe de Vasicek (1977).** Sous la probabilité risque-neutre, le prix d'un zéro-coupon est affine en $r$ :

$$
P(t, t+\tau) = A(\tau)\, e^{-B(\tau)\, r_t}, \qquad B(\tau) = \frac{1 - e^{-\kappa\tau}}{\kappa}, \qquad \ln A(\tau) = \left(\theta - \frac{\sigma^2}{2\kappa^2}\right)(B - \tau) - \frac{\sigma^2 B^2}{4\kappa}
$$

Le taux zéro $-\ln P/\tau$ part de $r$ et tend vers $\theta - \sigma^2/(2\kappa^2)$ ; le forward instantané vaut $f(0,t) = \mathbb E_Q[r_t] - \tfrac12 \sigma^2 B(t)^2$ (convexité).

**P contre Q.** Girsanov change la dérive, pas la volatilité : $\sigma$ est celui de la série temporelle. Deux courbes sont comparées à la courbe zéro du marché du jour (section 3), avec $r_0$ égal au taux zéro 3 mois :
- **sous P**, avec $\kappa$ et $\theta$ historiques : la courbe que donneraient les seules anticipations de taux, sans prime de risque ;
- **sous Q**, avec $(\kappa_Q, \theta_Q)$ calibrés par moindres carrés sur 11 piliers de 3 mois à 30 ans (plusieurs points de départ, car $\kappa$ petit et $\theta$ grand se compensent).

En novembre 2026 sur le dollar, la calibration donne $\kappa_Q \approx 0{,}11$, proche du $\kappa$ historique, mais $\theta_Q \approx 6\,\%$ contre $\theta \approx 2\,\%$ ; l'écart d'ajustement est de 9 bp. La différence entre les taux 10 ans sous Q et sous P, environ 160 bp, est la prime de terme du modèle. La page trace aussi les forwards à un mois du marché, ceux de Vasicek et la loi du taux court sous P (espérance et quantiles à 5 et 95 %), ainsi que la probabilité d'un taux négatif.

**Limites.** Deux paramètres constants ne reproduisent pas exactement la courbe (Hull-White rend $\theta$ dépendant du temps pour cela). Le modèle gaussien autorise les taux négatifs (Cox-Ingersoll-Ross remplace $\sigma$ par $\sigma\sqrt r$). Un seul facteur déplace tous les taux ensemble : pente et courbure ne bougent jamais indépendamment.

**Tests.** Moments de la simulation exacte, paramètres retrouvés par la régression sur une longue série simulée, absence de rappel sur une série croissante, biais de la pente conforme à Kendall, limites du taux zéro ($r_0$ en 0, $\theta - \sigma^2/2\kappa^2$ à l'infini, moyenne du chemin espéré quand $\sigma \to 0$), forward égal à $-\partial_t \ln P$, prix d'un zéro-coupon égal au Monte Carlo de $\mathbb E[e^{-\int r}]$, calibration aller-retour exacte, probabilité d'un taux négatif.

### 19.8 Régression prédictive et biais de Stambaugh

*Fichier : `qplat/theory/predictive.py`*

**Le système.** Une régression prédictive explique le rendement de la période suivante par une variable connue aujourd'hui, elle-même persistante :

$$
r_{t+1} = \alpha + \beta\, x_t + u_{t+1}, \qquad x_{t+1} = \mu + \rho\, x_t + v_{t+1}, \qquad \gamma = \frac{\text{Cov}(u, v)}{\text{Var}(v)}
$$

En temps continu, c'est une action dont la dérive dépend d'un facteur d'Ornstein-Uhlenbeck : $d\ln X = (a + bY - \tfrac12\sigma_X^2)\,dt + \sigma_X\, dB^X$ et $dY = \theta(\bar Y - Y)\,dt + \sigma_Y\, dB^Y$, avec $d\langle B^X, B^Y\rangle = \varrho\, dt$. Échantillonné au pas $\Delta t$, ce modèle donne exactement le système ci-dessus, avec $\rho = e^{-\theta\Delta t}$ et $\beta = b\,(1 - e^{-\theta\Delta t})/\theta$. Les deux chocs partagent les accroissements de $B^Y$, d'où une covariance non nulle même si $\varrho = 0$ (`continuous_to_discrete`, intégrales en formule fermée, vérifiées contre une simulation fine).

**Le biais.** En petit échantillon, $\hat\rho$ est biaisé vers le bas d'environ $-(1 + 3\rho)/n$ (Kendall, 1954). Comme $u = \gamma v + \eta$ avec $\eta$ indépendant de $v$, l'erreur sur $\rho$ se reporte sur $\beta$ (Stambaugh, 1999) :

$$
\mathbb E[\hat\beta - \beta] = \gamma\, \mathbb E[\hat\rho - \rho] \approx -\gamma\, \frac{1 + 3\rho}{n}
$$

Avec un ratio de valorisation, $\rho$ est proche de 1 et la corrélation des chocs proche de −1 (une hausse du prix fait baisser $D/P$ le même mois) : $\gamma < 0$, donc $\hat\beta$ est biaisé vers le haut, du côté de la « prévisibilité ». Le t de Student n'a plus une loi normale et rejette trop souvent $\beta = 0$.

**Corrections.**
- Stambaugh : $\hat\beta - \hat\gamma\,(-(1 + 3\hat\rho)/n)$.
- Amihud et Hurvich (2004) : $\hat\rho^c = \hat\rho + (1 + 3\hat\rho)/n + 3(1 + 3\hat\rho)/n^2$ (plafonné à 0,9999), résidus corrigés $v^c_{t+1} = x_{t+1} - \hat\mu^c - \hat\rho^c x_t$, puis régression de $r_{t+1}$ sur $x_t$ et $v^c_{t+1}$. Le coefficient de $x_t$ est $\hat\beta^c$, d'écart-type $\sqrt{\widehat{\text{Var}}(\hat\beta^c) + \hat\phi^2 (1 + 3/n + 9/n^2)^2\, \widehat{\text{Var}}(\hat\rho)}$, où $\hat\phi$ est le coefficient de $v^c$.
- Bootstrap sous l'hypothèse nulle : 2 000 historiques où $x$ suit son AR(1) corrigé et où le rendement vaut sa moyenne plus un résidu ; les couples $(u, v)$ sont tirés ensemble pour garder leur corrélation. La p-valeur est la part des historiques dont le $\hat\beta$ dépasse celui observé.

**Simulateur.** La page simule 4 000 échantillons (2 000 au-delà de 600 observations) avec $\beta = 0$, des chocs de variance unité, une persistance $\rho$, une corrélation et une taille $n$ choisies. Elle montre le nuage $(\hat\rho - \rho, \hat\beta)$ autour de la droite de pente $\gamma$, la distribution du t des MCO et d'Amihud-Hurvich, et la vraie fréquence des faux positifs au seuil de 5 %. Avec $\rho = 0{,}98$, une corrélation de −0,95 et 240 mois, le t des MCO dépasse 1,645 dans 19 % des cas ; après correction, 6 %.

**Rendement du dividende (données de Shiller).** Indice composite S&P mensuel depuis 1871 (prix, dividendes sur 12 mois), téléchargé une fois par semaine sur shillerdata.com dans la table `shiller_monthly`. Rendement $r_{t+1} = \ln\big((P_{t+1} + D_{t+1}/12)/P_t\big)$, prédicteur $x_t = \ln(D_t/P_t)$. Les prix de Shiller sont des moyennes mensuelles de clôtures, ce qui ajoute un peu d'autocorrélation aux rendements. Résultats en novembre 2026 :

| Depuis | n | $\hat\rho$ | corr(u, v) | $\hat\beta$ | t | Biais estimé | $\hat\beta^c$ | t corrigé |
|---|---|---|---|---|---|---|---|---|
| 1871 | 1 868 | 0,9978 | −0,97 | −0,0002 | −0,08 | +0,0020 | −0,0021 | −1,07 |
| 1927 | 1 196 | 0,9974 | −0,97 | +0,0017 | 0,66 | +0,0031 | −0,0006 | −0,24 |
| 1950 | 920 | 0,9971 | −0,98 | +0,0053 | 2,07 | +0,0042 | +0,0026 | 1,02 |
| 1990 | 440 | 0,9918 | −0,99 | +0,0074 | 1,22 | +0,0087 | −0,0004 | −0,07 |

Depuis 1950, la régression classique paraît significative (t = 2,07), mais le biais estimé représente 80 % du coefficient ; le bootstrap donne une p-valeur de 0,18 et un seuil réel du t à 5 % de 2,53. Depuis 1990, le biais dépasse le coefficient lui-même.

**Score de sentiment.** Même régression avec, pour $x_t$, la moyenne des scores de Claude (section 23) des titres utilisables avant la clôture de 16 h à New York (une news publiée plus tard compte pour la séance suivante), et pour $r_{t+1}$ le rendement logarithmique de la séance suivante : le SPY pour les news de SPY, QQQ, AAPL, MSFT et NVDA réunies, ou le rendement propre d'un titre seul. Le score peut être lissé par une moyenne exponentielle (demi-vie de 3 ou 10 séances), recommencée après chaque trou de couverture ; le lissage le rend persistant et donc exposé au biais. Seuls les couples de séances consécutives toutes deux couvertes sont utilisés, et l'estimation exige au moins 10 couples. La notation, interrompue du 21 octobre au 23 novembre 2026 (crédit épuisé, section 22.3), a été rattrapée en une fois ; fin novembre 2026, l'échantillon compte 26 à 29 couples de séances selon la série. Sur si peu de données, et après avoir essayé six séries et trois lissages, un coefficient significatif (AAPL, β négatif : surréaction puis retour le lendemain) reste à confirmer hors échantillon ; la page le signale.

**Tests.** Biais simulé conforme à la formule de Stambaugh, pente $\gamma$ du nuage $(\hat\rho - \rho, \hat\beta)$, absence de biais quand les chocs sont indépendants (et taille du test à 5 %), sur-rejet du t des MCO et taille correcte d'Amihud-Hurvich, corrections sur un échantillon, p-valeurs du bootstrap sous l'hypothèse nulle et sous une vraie prévisibilité, passage exact du temps continu au système discret contre un schéma d'Euler fin.

---

## 20. Crédit : CDS et modèle de Merton

*Fichiers : `qplat/credit/cds.py`, `qplat/credit/merton.py`, `api/routers/credit.py`*

### 20.1 Courbe de défaut

Le défaut est le premier saut d'un processus de Poisson d'intensité $\lambda(t)$, constante par morceaux entre des piliers $T_1 < \dots < T_n$ (et constante au-delà du dernier) :

$$
Q(t) = \mathbb{P}(\tau > t) = \exp\left( -\int_0^t \lambda(s)\, ds \right)
$$

**Triangle du crédit** : avec une intensité constante, $s \approx \lambda (1 - R)$.

### 20.2 Les deux jambes d'un CDS

Prime $c$ payée trimestriellement (base ACT/360, échéancier construit à rebours depuis la maturité), recouvrement $R$, courbe d'actualisation $P(0,t)$ :

$$
\text{Protection} = (1 - R) \int_0^T P(0,t)\, dF(t), \qquad F = 1 - Q
$$

$$
\text{RPV01} = \sum_k \alpha_k\, P(0,t_k)\, Q(t_k) \;+\; \underbrace{\int_0^T \alpha(t)\, P(0,t)\, dF(t)}_{\text{prime courue payée au défaut}}
$$

Les intégrales sont calculées sur une grille hebdomadaire qui inclut toutes les dates de paiement et les piliers. Sur chaque sous-intervalle, $\lambda$ et le taux forward $f$ sont constants, et la formule de l'ISDA Standard Model est exacte :

$$
\int_a^b \lambda\, P(t) Q(t)\, dt = \frac{\lambda}{\lambda + f} \left[ P(a)Q(a) - P(b)Q(b) \right]
$$

**Spread au pair** : $s = \text{Protection} / \text{RPV01}$.

**Upfront.** Depuis le Big Bang de 2009, un CDS se traite avec un coupon standard (100 bp pour l'investment grade, 500 bp pour le high yield). La différence se règle à la signature : $U = \text{Protection} - c \cdot \text{RPV01}$, positif si l'acheteur de protection paie.

### 20.3 Bootstrap

On part des spreads au pair cotés pour $T_1 < \dots < T_n$. On résout séquentiellement $\lambda_j$ (Brent) sur le segment $(T_{j-1}, T_j]$ pour que le CDS de maturité $T_j$ reprice son spread, les segments précédents étant déjà fixés. Chaque spread coté est repricé à $10^{-12}$ près. Une courbe trop inversée exigerait une intensité négative : elle est rejetée.

Il n'existe pas de source gratuite de spreads CDS. La plateforme propose donc des courbes types (A, BBB, BB, B, stressée), une saisie libre, et la courbe implicite du modèle de Merton (section 20.6).

**Diagnostic d'échec.** Quand un spread ne trouve pas d'intensité, le message dit pourquoi : survie déjà nulle avant cette échéance, courbe inversée (même une intensité nulle donne un spread trop haut), ou spread trop élevé pour le taux de recouvrement (même une intensité de 20 par an ne l'atteint pas : trop peu de survivants sur le segment, ou $1 - R$ trop petit).

### 20.4 Risques d'une position

Valeur pour l'acheteur de protection : $N(\text{Protection} - c \cdot \text{RPV01})$ ; pour le vendeur, l'opposé.

| Mesure | Définition |
|---|---|
| CS01 | variation de valeur pour +1 bp sur tous les spreads cotés, courbe re-bootstrapée ($\approx N \cdot \text{RPV01} \cdot 10^{-4}$) |
| IR01 | +1 bp sur la courbe de taux, spreads cotés inchangés (re-bootstrap) |
| Recouvrement +1 % | spreads cotés inchangés : un recouvrement plus haut implique une intensité plus forte |
| Jump-to-default | $\pm N(1 - R) - V$ : P&L si l'émetteur fait défaut immédiatement |
| Portage 1 jour | $\mp N c / 360$ |

Le rec01 passe à une différence arrière quand $R + 1\,\%$ rend le bootstrap impossible (recouvrement proche de 1 ou spreads élevés). Le contrôle « CS01 ≈ RPV01 × nominal × 1 bp » de la page est fait sur le contrat au pair : hors du pair, la sensibilité du coupon fixe s'ajoute et l'écart n'est pas une erreur.

### 20.5 Modèle de Merton (1974)

La valeur des actifs $V$ suit un mouvement brownien géométrique de volatilité $\sigma_V$. La dette est un zéro-coupon de nominal $D$ à l'horizon $T$, et le défaut a lieu si $V_T < D$. L'action est donc un call sur les actifs :

$$
E = V N(d_1) - D e^{-rT} N(d_2), \qquad d_{1,2} = \frac{\ln(V/D) + (r \pm \sigma_V^2/2) T}{\sigma_V \sqrt T}
$$

$$
\sigma_E E = N(d_1)\, \sigma_V V \qquad \text{(lemme d'Itô)}
$$

**Calibration.** $E$ (cours × nombre d'actions) et $\sigma_E$ (vol implicite ATM 1 an de la surface SVI quand elle existe, sinon vol réalisée 1 an) sont observés. On résout ces deux équations en $(V, \sigma_V)$ par moindres carrés, en variables logarithmiques normalisées par $E$, avec une tolérance de $10^{-14}$.

**Point de défaut.** Le bilan annuel est téléchargé chaque semaine (Yahoo Finance) et converti dans la devise de cotation si besoin. Par défaut, on prend la convention KMV : $D$ = dette court terme + ½ dette long terme. La dette totale ou une valeur libre sont aussi possibles. Une ligne absente du bilan (case vide chez Yahoo) compte pour 0 ; si la dette totale manque, elle vaut la somme des deux autres.

**Sorties :**

$$
\text{DD} = d_2, \qquad \text{PD}^{\mathbb Q} = N(-d_2), \qquad B = V - E = D e^{-rT} - \text{Put}(V, D)
$$

$$
s = -\frac1T \ln\frac{B}{D e^{-rT}}, \qquad R_{impl} = \frac{\mathbb{E}^{\mathbb Q}[V_T \mid V_T < D]}{D} = \frac{V e^{rT} N(-d_1)}{D\, N(-d_2)}
$$

**Structure par terme.** Avec $V$ et $\sigma_V$ fixés, on recalcule la probabilité de défaut et le spread pour une dette de maturité $T$ variable.

**Sensibilités.**
- Spread en fonction de la vol action.
- Spread en fonction du cours de l'action, à dette inchangée : c'est le lien actions / crédit, base de l'arbitrage de structure du capital.
- Variation du spread pour une baisse de 1 % de l'action.

Dans les deux dernières, le cours bouge parce que $V$ bouge, à $\sigma_V$ et $D$ fixés : on résout $E(V') = E'$ par Brent sur $[E',\, E' + D e^{-rT}]$, puisque $V - De^{-rT} \le E(V) \le V$. La vol action n'est plus une donnée : $\sigma_E = N(d_1)\sigma_V V/E$ monte quand l'action baisse (effet de levier). Recalibrer à $\sigma_E$ constante ferait baisser $\sigma_V$ avec l'action. La sensibilité serait alors trop faible (+0,19 bp au lieu de +0,98 bp pour $E = D$, $\sigma_E = 40\,\%$, 5 ans), voire de signe faux dès que $D/E \ge 3$.

### 20.6 Du structurel au CDS

La survie de Merton $Q(T) = N(d_2(T))$ est échantillonnée chaque trimestre. On en tire une intensité constante par morceaux, puis les spreads CDS au pair avec un recouvrement de marché (en général 40 %, distinct du recouvrement implicite du modèle). Cette courbe peut être envoyée au pricer CDS.

**Survie non décroissante.** Quand $V < D$, $N(d_2(T))$ peut remonter avec $T$ : à long terme, la dérive des actifs ramène $V$ au-dessus de $D$. Par exemple, pour $E = 100$, $D = 300$ et $\sigma_E = 40\,\%$, la PD du modèle vaut 53 % à 3 mois et 39 % à 10 ans. Ce n'est pas une fonction de survie, et aucune intensité positive ne la reproduit. La courbe retient alors le minimum courant de la survie, avec une intensité nulle là où elle remonte. Le moteur émet un `MertonSurvivalWarning`. La page affiche l'écart maximal de probabilité de défaut entre la courbe CDS et le modèle, et la maturité où il est atteint.

**Vol implicite du crédit.** Si l'on saisit un CDS 5 ans observé, on cherche par Brent la vol action $\sigma_E$ pour laquelle Merton redonne ce spread.

**Limite connue.** Pour une grande entreprise peu endettée, Merton donne des spreads quasi nuls, surtout à court terme. Le processus des actifs est continu : une firme à 9 écarts-types de son point de défaut ne peut pas l'atteindre en un an. Les spreads observés sont bien plus élevés : c'est le *credit spread puzzle*. Les extensions classiques ajoutent :
- une barrière franchissable à tout moment (Black-Cox) ;
- un point de défaut incertain (CreditGrades) ;
- des sauts dans la valeur des actifs.

### 20.7 Unwind d'un CDS existant

*Fichier : `qplat/credit/unwind.py`*

Après la signature, le spread au pair $S(t)$ de la maturité restante s'éloigne du coupon $c$. Pour l'acheteur de protection :

$$
\text{MTM}_{clean} = (S(t) - c)\,\text{RPV01}(t), \qquad \text{MTM}_{dirty} = \text{MTM}_{clean} - \text{prime courue}
$$

Pour un CDS traité au pair, $c = S(0)$ : c'est la formule $(S(t) - S(0)) \times \text{RPV01}$. La valeur clean fait repartir le couru d'aujourd'hui, et le couru se règle à part, non actualisé.

**Décomposition du P&L.** Avec $V(T, S)$ la valeur clean à la maturité $T$ sous la courbe de spreads $S$, $\tau$ le temps écoulé et $\text{RPV01}_0$ le RPV01 à la maturité restante sous la courbe d'entrée, le P&L total est $V(T-\tau, S_t) - V(T, S_0)$ plus le portage. Il se décompose exactement :

| Effet | Formule (acheteur) |
|---|---|
| Portage | $-c\,\tau \times 365/360$ (primes payées et courues, non capitalisées) |
| Roll-down | $V(T-\tau, S_0) - V(T, S_0)$ |
| Spread, 1er ordre | $(S(t) - S_{roll}) \times \text{RPV01}_0$ |
| Spread, convexité | $V(T-\tau, S_t) - V(T-\tau, S_0)$ moins le 1er ordre |

La courbe de taux du jour sert aux deux dates : l'effet des taux n'est pas mesuré.

**Unwind ou position opposée.** Prendre la position inverse à $S(t)$ annule les jambes de protection et laisse un flux $S(t) - c$ jusqu'au défaut ou à l'échéance. Son espérance est la valeur d'unwind, mais le montant reçu dépend de la date du défaut.

**Positions en portefeuille.** Chaque CDS détenu est dénoué avec sa propre courbe de spreads. Le P&L de prix part du prix d'entrée, le portage de la date d'ajout. La courbe d'entrée n'est pas conservée : il n'y a donc pas de décomposition roll-down / spread.

### 20.8 Base CDS-obligation

*Fichier : `qplat/credit/basis.py`*

$$
\text{base} = S_{CDS}(T) - \text{spread de l'obligation}
$$

Trois mesures du spread, pour une obligation de prix dirty $B$ et de flux $CF_i$ :
- **z-spread** $z$ (continu) : $\sum_i CF_i\, P(0,t_i)\, e^{-z t_i} = B$ ;
- **asset swap au pair** : $(B_{sans\ risque} - B) / (100 \times A)$, avec $A$ l'annuité sans risque, trimestrielle en ACT/360 ;
- **PECS** (*par-equivalent CDS spread*) : on multiplie la courbe d'intensité du CDS par le facteur $k$ qui redonne $B$, puis on calcule le spread CDS au pair de cette courbe. Il n'y a pas de solution si $B$ dépasse le prix sans risque ou passe sous la valeur de recouvrement.

Prix déduit de la courbe CDS (recouvrement d'une fraction $R$ du nominal, coupon couru perdu) :

$$
B_{CDS} = \sum_i CF_i\, P(0,t_i)\, Q(t_i) + 100\,R \int_0^T P(0,t)\, dF(t)
$$

Le PECS est la comparaison la plus homogène : sa base est nulle quand $B = B_{CDS}$. Le z-spread et l'asset swap gardent alors un écart, car ils ignorent le recouvrement et n'utilisent pas les mêmes conventions.

**Montage.** On achète l'obligation et une protection de nominal $N$ au spread au pair. En cas de défaut à $\tau$, on reçoit $100R + (1-R)N$ ; les flux sont actualisés à la courbe plus un coût de financement. Deux couvertures :
- $N = 100$ : le défaut rend 100, quel que soit le recouvrement ;
- $N = (B - 100R)/(1-R)$ : gain nul en cas de défaut immédiat, pour le recouvrement supposé.

Un CDS au pair vaut zéro. Sans coût de financement, l'espérance du montage est donc exactement la décote $B_{CDS} - B$, quel que soit $N$.

**Limites.** Pas d'option *cheapest-to-deliver*, de repo, de risque de contrepartie ni de jours fériés. Spreads et prix sont saisis. La courbe d'actualisation est celle des emprunts d'État.

---

## 21. Options de taux et de change

*Fichiers : `qplat/pricers/capfloor.py`, `qplat/fx/options.py`, `qplat/fx/smile.py`, `api/routers/caps_fx.py`*

### 21.1 Caps et floors

Un cap de maturité $T$ et de fréquence $f$ est une série de caplets sur les périodes $(t_{i-1}, t_i]$, avec $t_i = i/f$. La première période, déjà fixée aujourd'hui, est exclue. Le taux forward simple est lu sur la courbe :

$$
F_i = \frac{1}{\tau_i} \left( \frac{P(0, t_{i-1})}{P(0, t_i)} - 1 \right), \qquad \tau_i = t_i - t_{i-1}
$$

Le caplet $i$ est une option sur $L_i$, fixé en $t_{i-1}$ et payé en $t_i$.

**Black-76** (taux log-normal) :

$$
\text{Caplet}_i = N \tau_i P(0,t_i) \left[ F_i N(d_1) - K N(d_2) \right], \qquad d_{1,2} = \frac{\ln(F_i/K) \pm \sigma^2 t_{i-1}/2}{\sigma \sqrt{t_{i-1}}}
$$

**Bachelier** (taux normal, utilisable avec des taux nuls ou négatifs ; vol en points de base) :

$$
\text{Caplet}_i = N \tau_i P(0,t_i) \left[ (F_i - K) N(d) + \sigma_n \sqrt{t_{i-1}}\, n(d) \right], \qquad d = \frac{F_i - K}{\sigma_n \sqrt{t_{i-1}}}
$$

Les floorlets sont les puts correspondants.

**Parité** : cap − floor = swap payeur $= \sum_i N \tau_i P(0,t_i)(F_i - K)$. Le strike **ATM** est le taux swap forward des mêmes périodes, $S = \dfrac{P(0,t_1) - P(0,t_n)}{\sum_i \tau_i P(0,t_i)}$ ; à ce strike, cap et floor valent la même chose.

**Prime en running** : prime divisée par l'annuité $\sum_i N \tau_i P(0,t_i)$.

**Vol plate implicite** : la vol unique qui reprice le cap entier, obtenue par Brent. C'est la cotation usuelle du marché.

**Grecques** :
- **DV01** : variation pour une translation de +1 bp de la courbe, vol inchangée ; le **gamma** est la différence seconde sur ±1 bp.
- **Vega** : pour 1 % de vol log-normale ou 1 bp de vol normale.
- **Theta** : toutes les dates rapprochées d'un jour.

Le tableau des caplets donne pour chacun la contribution, le delta pour 1 bp de forward et le vega.

**Limites.**
- Les vols de caps ne sont pas diffusées gratuitement : elles sont saisies.
- Les forwards sont tirés des courbes d'État (Treasury, BCE), pas des courbes swap SOFR / €STR.

**Périodes.** Les caplets sont sur des périodes de $1/f$ comptées à rebours depuis la maturité, $t_i = T - (n - i)/f$ ; une maturité qui n'est pas un multiple de la période laisse une première période courte $[0, t_1]$, celle déjà fixée (2,5 ans annuel : caplets sur 1,5-2,5, et non un seul taux à 15 mois). Les pricers de caps, swaptions, CMS et Hull-White acceptent un taux (float) comme une courbe.

### 21.2 Options de change : Garman-Kohlhagen

Le sous-jacent est le prix d'une unité de devise **étrangère** en devise **domestique** (EUR/USD : étranger EUR, domestique USD). Le taux étranger joue le rôle d'un dividende :

$$
V = \varphi \left[ S e^{-r_f T} N(\varphi d_1) - K e^{-r_d T} N(\varphi d_2) \right], \qquad F = S e^{(r_d - r_f) T}
$$

$r_d$ et $r_f$ sont les taux zéro-coupon USD et EUR à l'échéance. Les points forward $(F - S) \times 10^4$ découlent de la parité des taux couverte, sans base cross-currency.

**Grecques** (formules fermées, vérifiées par différences finies) :
- **Delta** : delta spot $\varphi e^{-r_f T} N(\varphi d_1)$, delta forward $\varphi N(\varphi d_1)$, et delta ajusté de la prime, égal au delta spot moins $V/S$.
- **Gamma, vega, vanna et volga**, ces deux dernières étant les sensibilités croisées qui pilotent le smile.
- **Theta**.
- **Deux rhos** : domestique $\varphi K T e^{-r_d T} N(\varphi d_2)$ et étranger $-\varphi S T e^{-r_f T} N(\varphi d_1)$.

### 21.3 Le smile FX coté en delta

Pour chaque échéance, le marché des changes cote trois nombres.
- **ATM** : la vol du straddle delta-neutre, de strike $K_{ATM} = F e^{\sigma_{ATM}^2 T / 2}$ (les deltas du call et du put s'annulent).
- **Risk reversal 25Δ** : $RR = \sigma_{25C} - \sigma_{25P}$, l'asymétrie du smile.
- **Butterfly 25Δ de marché** (*broker fly*) : une seule vol $\sigma_{ATM} + BF_{mkt}$ price le strangle dont les strikes sont les 25 deltas à cette vol.

**Strike d'un delta** (delta spot, non ajusté de la prime) :

$$
K = F \exp\left( -\varphi N^{-1}\!\left(\varphi\, \Delta\, e^{r_f T}\right) \sigma \sqrt T + \tfrac12 \sigma^2 T \right)
$$

Au-delà d'un an, on prend le delta forward, sans le facteur $e^{r_f T}$.

**Butterfly de smile** (Clark, 2011). Le butterfly de marché n'est pas la moyenne $(\sigma_{25C} + \sigma_{25P})/2 - \sigma_{ATM}$ du smile. On cherche par Brent le butterfly de smile $BF_s$ tel que :
- les piliers sont $\sigma_{25C/P} = \sigma_{ATM} + BF_s \pm RR/2$, à leurs propres strikes 25 delta ;
- le smile qu'ils définissent reprice exactement le strangle de marché.

### 21.4 Interpolation Vanna-Volga

Avec les trois piliers $K_1 < K_2 = K_{ATM} < K_3$ (Castagna et Mercurio, 2007), le prix d'un call de strike $K$ est le prix Black-Scholes à la vol ATM, corrigé par le surcoût de marché des trois options piliers :

$$
C(K) = C_{BS}(K, \sigma_{ATM}) + \sum_{i=1}^{3} x_i(K) \left[ C_{BS}(K_i, \sigma_i) - C_{BS}(K_i, \sigma_{ATM}) \right]
$$

Les poids $x_i(K)$ résolvent le système $3 \times 3$ qui égalise le vega, la vanna et la volga du portefeuille de piliers à ceux de l'option en $K$. La vol affichée est la vol implicite de ce prix. L'approximation au premier ordre est une interpolation de Lagrange des trois vols en $\ln K$ ; elle est tracée en comparaison et s'en écarte dans les ailes.

**Densité risque-neutre** : $q(K) = e^{r_d T} \partial^2 C / \partial K^2$, par différences finies sur les prix Vanna-Volga. Une densité négative signalerait un arbitrage papillon.

**Option pricée sur le smile.** Pour un strike donné par un delta, le strike et la vol dépendent l'un de l'autre : on itère jusqu'au point fixe. L'**effet du smile** est la différence entre la prime à la vol du smile et la prime à la vol ATM.

**Limite.** Les cotations ATM, RR et BF ne sont pas diffusées gratuitement. La vol ATM part de la vol réalisée sur un an d'EUR/USD ; le risk reversal et le butterfly sont saisis.

### 21.5 Swaptions

*Fichiers : `qplat/pricers/swaption.py`, `api/routers/swaptions.py`*

Une swaption européenne d'échéance $T$ donne le droit d'entrer dans un swap $[T_0, T_n]$ au taux fixe $K$. Les dates suivent le calendrier de la devise (section 2.4) : départ 2 jours ouvrés après l'exercice, paiements *modified following*, jambe fixe en 30/360 (EUR) ou ACT/360 (USD).

$$
A(t) = \sum_i \delta_i P(t, T_i), \qquad S(t) = \frac{P(t,T_0) - P(t,T_n)}{A(t)}
$$

Sur une seule courbe, $S$ est une martingale quand $A$ sert de numéraire. La payeuse vaut donc $N A(0)\, \mathbb{E}^A[(S_T - K)^+]$, calculée par Black-76 ou Bachelier. Parité : payeuse − receveuse $= N A(0)(S_0 - K)$.

**Règlement en cash.** Le payoff utilise une annuité qui ne dépend que du taux swap, payée en $T_0$ :

$$
c(S) = \sum_{i=1}^{n} \frac{1/m}{(1 + S/m)^i}
$$

- **Formule de marché** : $N P(0,T_0)\, c(S_0)\, \mathbb{E}[(S_T-K)^+]$. Elle traite $c$ comme un numéraire, ce qu'elle n'est pas.
- **Valeur cohérente** : $N A(0)\, \mathbb{E}^A\!\left[(a S_T + b)\, c(S_T)\, (S_T - K)^+\right]$, où $P(T,T_0)/A(T) = a S_T + b$ est le modèle linéaire du taux swap. On prend $b = 1/\sum_i \delta_i$, et $a$ tel que $a S_0 + b = P(0,T_0)/A(0)$. L'intégrale est calculée par Gauss-Legendre, coupée au strike.

L'écart est faible sur les options courtes et grandit avec l'échéance et la durée du swap.

**Vol Black ou normale.** La règle $\sigma_N \approx \sigma_B F$ n'est valable qu'à la monnaie et pour $\sigma_B\sqrt T$ petit. La page résout la vol exacte à chaque strike.

**Grecques.** DV01 et gamma par translation de la courbe, vol inchangée ; vega pour 1 % de vol Black ou 1 bp de vol normale ; delta $\phi N(\phi d)$, le nominal de swap forward qui couvre le mouvement du taux.

**Caps et swaptions dans un même modèle.** Black suppose les forwards log-normaux pour les caps et le taux swap log-normal pour les swaptions. Or $S_0 = \sum_i w_i F_i$ : les deux hypothèses sont incompatibles. On simule les forwards ensemble (modèle de marché Libor) sous la mesure $T_0$-forward :

$$
\frac{dF_i}{F_i} = \sigma_i \left[ \sum_{j \le i} \frac{\rho_{ij}\, \sigma_j \tau_j F_j}{1 + \tau_j F_j}\, dt + dW_i \right], \qquad \rho_{ij} = e^{-\beta |i-j|}
$$

Schéma log-Euler avec dérive prédicteur-correcteur et tirages antithétiques. On en déduit la vol implicite de chaque swaption, comparée à l'approximation de Rebonato (poids gelés) :

$$
\sigma_S \approx \frac{\sqrt{\sum_{i,j} w_i w_j F_i F_j\, \rho_{ij}\, \sigma_i \sigma_j}}{\sum_i w_i F_i}
$$

**En portefeuille**, la swaption vaut zéro après son échéance : le swap issu de l'exercice n'est pas inscrit.

**Limites.** Vols saisies, une vol par option (pas de smile), courbe d'État au lieu des courbes OIS et swap.

### 21.6 Smile SABR

*Fichiers : `qplat/models/sabr.py`, `api/routers/sabr.py`*

Le forward suit une volatilité locale en puissance de $F$, multipliée par une volatilité stochastique :

$$
dF_t = \alpha_t F_t^{\beta}\, dW_t, \qquad d\alpha_t = \nu\, \alpha_t\, dZ_t, \qquad d\langle W, Z\rangle_t = \rho\, dt
$$

**Formule de Hagan** (Hagan, Kumar, Lesniewski et Woodward, 2002) pour la vol de Black d'une option de strike $K$ et d'échéance $T$ :

$$
\sigma_B(K) = \frac{\alpha}{(FK)^{\frac{1-\beta}{2}}\Big[1 + \frac{(1-\beta)^2}{24}\ln^2\frac{F}{K} + \frac{(1-\beta)^4}{1920}\ln^4\frac{F}{K}\Big]}\cdot\frac{z}{x(z)}\cdot\Big[1 + \Big(\frac{(1-\beta)^2\alpha^2}{24(FK)^{1-\beta}} + \frac{\rho\beta\nu\alpha}{4(FK)^{\frac{1-\beta}{2}}} + \frac{2-3\rho^2}{24}\nu^2\Big)T\Big]
$$

$$
z = \frac{\nu}{\alpha}(FK)^{\frac{1-\beta}{2}}\ln\frac{F}{K}, \qquad x(z) = \ln\frac{\sqrt{1 - 2\rho z + z^2} + z - \rho}{1 - \rho}
$$

Près de la monnaie, $z/x(z) \to 1 - \rho z/2$. Le SABR décalé (taux négatifs) remplace $F$ et $K$ par $F + s$ et $K + s$.

**Pratique de marché.**
- On fixe $\beta$ : $\beta$ et $\rho$ créent tous deux du skew, les calibrer ensemble est mal posé.
- On déduit $\alpha$ de la vol ATM : c'est la plus petite racine positive de la cubique obtenue en posant $K = F$ (West, 2005). Elle n'est retenue que si elle est aussi la racine de plus petit module. Quand $\rho\nu T$ est grand, les deux petites racines deviennent complexes. La seule racine réelle restante est alors parasite (EUR 10 × 10, $\nu = 1$, $\rho = -0{,}85$ : $\alpha = 1{,}87$ au lieu de 0,06, vols de Hagan négatives). Le moteur refuse donc : aucun $\alpha$ ne reproduit cette vol ATM dans le développement de Hagan.
- On cale $\rho$ et $\nu$ sur les ailes.

Le rôle de $\beta$ est surtout dynamique (*backbone*) : avec $\beta = 0$, la vol normale bouge peu quand le forward monte ; avec $\beta = 1$, c'est la vol de Black qui reste fixe.

**Calibration.** Moindres carrés sur les vols de Black, $\beta$ fixé, trois points de départ. Sur les actions, la page calibre le SABR sur une échéance de la chaîne d'options stockée (options hors de la monnaie, $|\ln K/F| \le \max(0{,}1\,;\,0{,}5\sqrt T)$) et le compare à la tranche SVI de la même échéance.

**Laboratoire (taux).** À partir de paramètres saisis (aucune source gratuite ne publie de vols de swaptions), la page montre :
- le smile en vol normale et de Black, et l'effet de chaque paramètre à vol ATM égale ;
- le *backbone* pour $\beta = 0$, $0{,}5$ et $1$ ;
- une variante de comparaison sans $\alpha$ (par exemple $\beta = 1$ à 25 ans) est laissée vide et marquée « aucun α » ; le reste de la page s'affiche ;
- la densité $\partial^2 C/\partial K^2$ (Breeden-Litzenberger) ;
- un Monte Carlo de la vraie dynamique ($\alpha$ log-normal exact, $F$ par Euler, absorbé en 0 si $\beta < 1$), qui mesure l'erreur de la formule.

**Limites.** L'approximation se dégrade loin de la monnaie et aux longues échéances, jusqu'à produire une densité négative dans l'aile basse : un arbitrage papillon. La page le signale. La variante sans arbitrage par équation différentielle (ZABR d'Andreasen et Huge) fait l'objet de la section 21.8.

**Swaptions.** Dans le pricer de swaptions (section 21.5), le modèle « SABR » prend la vol ATM normale et $(\beta, \rho, \nu)$. Chaque strike est valorisé par Black à $\sigma_B(K)$ ; les grecques sont calculées à vol figée au strike.

### 21.7 CMS et ajustements de convexité

*Fichiers : `qplat/pricers/cms.py`, `api/routers/cms.py`*

Un taux payé à une date qui n'est pas celle de son numéraire naturel n'est pas une martingale sous la mesure de paiement : son espérance s'écarte du forward d'un **ajustement de convexité**. On le calcule par **réplication statique** sur le smile (Breeden-Litzenberger) : pour toute fonction $g$ deux fois dérivable,

$$
\mathbb{E}[g(S)] = g(S_0) + \int_{K<S_0} g''(K)\,\mathrm{Put}(K)\,dK + \int_{K>S_0} g''(K)\,\mathrm{Call}(K)\,dK
$$

avec des options non actualisées sous la mesure propre du forward. En particulier $\mathrm{Var}(S) = 2\int_{K<S_0}\mathrm{Put}\,dK + 2\int_{K>S_0}\mathrm{Call}\,dK$. Les intégrales sont calculées par Simpson (2 001 points), coupées à $S_0 + 10\,\sigma_N\sqrt T$ (smile normal ou SABR) ou à 8 écarts types logarithmiques (Black).

**Libor in arrears.** Le taux $L$ de la période $[T, T+\tau]$ payé en $T$ au lieu de $T+\tau$ vaut $V = P(0,T+\tau)\,\tau\,\mathbb{E}^{T+\tau}[L(1+\tau L)]$. Sous Black :

$$
V = P(0,T)\,\tau\,F\,\frac{1 + \tau F e^{\sigma^2 T}}{1 + \tau F}
$$

Sur un autre smile, $\mathbb{E}[L^2]$ est répliqué ; le taux payé en début de période vaut $F + \tau\,\mathrm{Var}(L)/(1 + \tau F)$.

**Coupon CMS.** Le taux swap $S$ fixé en $T$ et payé en $T_p$. Sous la mesure de l'annuité, avec le **modèle linéaire du taux swap terminal** (Hagan, 2003) $P(T,T_p)/A(T) \approx aS + b$, où $b = 1/\sum\delta_i$ et $aS_0 + b = P(0,T_p)/A(0)$ :

$$
\mathbb{E}^{T_p}[S] = \frac{A(0)}{P(0,T_p)}\,\mathbb{E}^A\big[S(aS+b)\big] = S_0 + \frac{A(0)\,a}{P(0,T_p)}\,\mathrm{Var}^A(S)
$$

Sous Bachelier, $\mathrm{Var}^A(S) = \sigma_N^2 T$ et l'ajustement est fermé. Caplet et floorlet CMS de strike $K$, par unité de nominal et de période :

$$
V_{\mathrm{cap}} = A(0)\Big[(aK+b)\,C(K) + 2a\int_K^{\infty} C(x)\,dx\Big], \qquad V_{\mathrm{floor}} = A(0)\Big[(aK+b)\,P(K) - 2a\int_{-\infty}^{K} P(x)\,dx\Big]
$$

et $V_{\mathrm{cap}} - V_{\mathrm{floor}} = P(0,T_p)\,(\mathbb{E}^{T_p}[S] - K)$ quel que soit le smile. Le smile est normal plat, Black plat ou SABR ancré sur la vol ATM normale (section 21.6) ; la page compare les trois à prix ATM égal. Le SABR épaissit l'aile droite, donc l'ajustement : c'est le « conundrum » de Hagan, un prix qui dépend d'options très hors de la monnaie. Aux longues maturités et avec de la vol de vol, l'intégrale ne converge plus vraiment et dépend de la coupure.

**Spread options CMS.** Option sur $S_1 - S_2$ (par exemple CMS 10 ans − CMS 2 ans). On calcule d'abord chaque taux CMS ajusté, puis Bachelier sur l'écart :

$$
\sigma_S^2 = \sigma_1^2 - 2\rho\,\sigma_1\sigma_2 + \sigma_2^2, \qquad V = P(0,T_p)\big[\phi(F-K)\,N(\phi d) + \sigma_S\sqrt{T}\,n(d)\big], \quad d = \frac{F-K}{\sigma_S\sqrt T}
$$

avec $F = \mathbb{E}[S_1] - \mathbb{E}[S_2]$. La corrélation $\rho$ ne se lit sur aucune option vanille : c'est le paramètre de risque principal (les produits de pente de 2008). Un Monte Carlo de deux taux gaussiens corrélés contrôle la formule.

**Hypothèses.** Vols, paramètres SABR et corrélation sont saisis : aucune source gratuite ne publie de vols de swaptions. Les ajustements des spread options utilisent un smile normal plat.

### 21.8 ZABR et smile sans arbitrage

*Fichiers : `qplat/models/zabr.py`, `api/routers/sabr.py`*

Le ZABR (Andreasen et Huge, 2011) généralise le SABR par l'exposant $\gamma$ de la vol de vol :

$$
dF_t = z_t\,\sigma(F_t)\,dW_t, \qquad dz_t = \varepsilon(z_t)\,dZ_t = \nu\,\alpha^{1-\gamma} z_t^{\gamma}\,dZ_t, \qquad z_0 = \alpha, \quad \sigma(F) = (F+s)^{\beta}
$$

$\gamma = 1$ redonne le SABR ; la normalisation $\alpha^{1-\gamma}$ garde à $\nu$ son sens ($\varepsilon(\alpha)/\alpha = \nu$).

**Développement à courte échéance.** Avec $x = (F-K)/\sigma_N$, où $\sigma_N$ est la vol de Bachelier, une option couverte en delta n'est une martingale que si $d[x]_t = dt$ quand l'échéance tend vers 0. Avec $y = \int_K^F du/\sigma(u)$, $x(y,z)$ vérifie donc l'équation eikonale

$$
z^2 x_y^2 + \varepsilon(z)^2 x_z^2 + 2\rho\, z\,\varepsilon(z)\, x_y x_z = 1, \qquad x(0, z) = 0
$$

Pour $\gamma = 1$, elle a une solution fermée : $x = \frac{1}{\nu}\ln\frac{J - \rho + \nu y/\alpha}{1-\rho}$ avec $J = \sqrt{1 - 2\rho\nu y/\alpha + \nu^2y^2/\alpha^2}$. C'est la formule de Hagan à l'ordre 0, sans le terme correctif en $T$.

Pour $\gamma$ quelconque, on la résout par caractéristiques. Le hamiltonien ne dépend pas de $y$, donc $p = x_y$ est constant le long d'un rayon. Le rayon part de $y = 0$ à la vol $z_s$, avec $p = 1/z_s$ et $x_z = 0$. La condition $H = 1$ donne alors une paramétrisation par un angle :

$$
z(\theta) = \frac{z_s \sin\theta}{\sqrt{1-\rho^2}}, \qquad \frac{dx}{d\theta} = \frac{z_s}{\varepsilon(z)\sqrt{1-\rho^2}}, \qquad \frac{dy}{d\theta} = \frac{z_s\, z\,\sin(\theta + \arcsin\rho)}{\varepsilon(z)\sqrt{1-\rho^2}}, \qquad \theta \ge \arccos\rho
$$

On indexe les rayons par l'angle $\theta_e$ où ils atteignent $z = \alpha$. Chaque rayon donne $(y, x, z_s)$ par quadrature de Gauss-Legendre ; le strike est ensuite interpolé en $y$. Le côté $K > F$ s'obtient en changeant $\rho$ en $-\rho$.

**Vol locale effective et EDP.** Le long du rayon, $x_y = 1/z_s$, donc $x(K) = \int_K^F du/\sigma_{loc}(u)$ avec $\sigma_{loc}(K) = \sigma(K)\,z_s(K)$. C'est le lien, à courte échéance, entre vol implicite et vol locale (Berestycki, Busca et Florent, 2002). On résout alors l'équation de Dupire en normal,

$$
\frac{\partial C}{\partial T} = \tfrac12\,\sigma_{loc}(K)^2\,\frac{\partial^2 C}{\partial K^2}, \qquad C(0, K) = (F-K)^+
$$

Le schéma est entièrement implicite : 100 pas de temps, 1 201 strikes de $F - 12$ à $F + 36$ écarts types (ou à partir de $-s$), et $\partial^2C/\partial K^2 = 0$ aux bords. Chaque pas est une M-matrice. Les prix restent donc convexes et décroissants en $K$, la densité est positive, et la masse comme la moyenne ($=F$) sont conservées. La masse qui s'accumule en $-s$ est l'absorption du taux au plancher quand $\beta > 0$. Andreasen et Huge montrent qu'un seul pas implicite suffit déjà à éviter l'arbitrage ; plusieurs pas suivent mieux la vol locale. Dans chaque méthode, $\alpha$ est fixé par la vol ATM : en forme fermée pour le développement ($\sigma_N^{ATM} = \alpha (F+s)^\beta$), par Brent sur le prix ATM pour l'EDP.

**Ce que montre la page.**
- Les smiles de Hagan, du développement ZABR et de l'EDP, à vol ATM égale.
- Les densités : à 10 ans et 3 %, celle de Hagan devient négative dans l'aile basse, ce qui constitue un arbitrage papillon ; celle de l'EDP reste positive.
- L'effet de $\gamma$, et la vol locale effective.

**Limites.** Le développement est d'ordre 0 en $T$. La vol locale effective ne reproduit pas exactement la dynamique stochastique aux longues échéances. La queue droite est coupée au bord de la grille ; la masse qui reste au bord est affichée.

Le contrôle « densité EDP positive » compare le minimum à $-10^{-9}$ fois le pic de la densité : le schéma implicite est sans arbitrage par construction (M-matrice), et un minimum de $-8{,}5 \cdot 10^{-10}$ contre un pic de 141 n'est que de l'arrondi (l'ancien seuil absolu de $-10^{-10}$ s'affichait en rouge à 0,1 an).

### 21.9 Modèle de Hull-White et swaptions bermudéennes

*Fichiers : `qplat/models/hull_white.py`, `api/routers/hull_white.py`*

Le modèle de Hull-White à un facteur (Hull et White, 1990) est un Vasicek (section 19.7) dont la dérive dépend du temps :

$$
dr_t = [\theta(t) - a\,r_t]\,dt + \sigma\,dW_t
$$

On l'écrit sous la forme G1++ de Brigo et Mercurio : $r_t = x_t + \varphi(t)$ avec $dx_t = -a\,x_t\,dt + \sigma\,dW_t$, $x_0 = 0$, et

$$
\varphi(t) = f(0,t) + \frac{\sigma^2}{2a^2}\left(1 - e^{-at}\right)^2
$$

Ce choix de $\varphi$ fait reprendre exactement au modèle la courbe du jour, quels que soient $a$ et $\sigma$.

**Zéro-coupons.** Le prix d'un zéro-coupon est exponentiel-affine en $x$ :

$$
P(t,T \mid x) = \frac{P(0,T)}{P(0,t)}\exp\Big\{\tfrac12\big[V(t,T) - V(0,T) + V(0,t)\big] - B(t,T)\,x\Big\}, \qquad B(t,T) = \frac{1 - e^{-a(T-t)}}{a}
$$

$$
V(t,T) = \frac{\sigma^2}{a^2}\left[T - t + \frac{2}{a}e^{-a(T-t)} - \frac{1}{2a}e^{-2a(T-t)} - \frac{3}{2a}\right]
$$

**Options européennes.** Sous la mesure forward de maturité $T_0$, le rapport $R_i = P(T,T_i)/P(T,T_0)$ est log-normal en $T$, de vol

$$
\sigma_i = \big[B(T,T_i) - B(T,T_0)\big]\sqrt{\frac{\sigma^2(1 - e^{-2aT})}{2a}}
$$

Les options sur zéro-coupon et les caplets ont donc une formule de type Black. Une swaption est une option sur une obligation à coupons $c_i$ (le taux fixe, plus le nominal à la fin). Chaque $R_i$ décroît en $x$, donc l'astuce de Jamshidian (1989) s'applique : on cherche le niveau $x^*$ où le swap vaut zéro, et la swaption payeuse est la somme $\sum_i c_i \cdot \text{Put}(R_i, X_i)$ avec $X_i = R_i(x^*)$. La receveuse est la somme des calls.

**Arbre trinomial.** L'arbre de Hull et White (1994) se construit en deux temps. D'abord, un arbre symétrique sur $x$ :

$$
M = e^{-a\Delta t} - 1, \qquad V = \frac{\sigma^2(1 - e^{-2a\Delta t})}{2a}, \qquad \Delta x = \sqrt{3V}, \qquad j_{max} = \left\lceil \frac{0{,}184}{a\Delta t}\right\rceil
$$

Au nœud $j$, les probabilités du branchement normal (vers $j+1$, $j$, $j-1$) sont $p_u = \tfrac16 + \tfrac12(j^2M^2 + jM)$, $p_m = \tfrac23 - j^2M^2$ et $p_d = \tfrac16 + \tfrac12(j^2M^2 - jM)$. Aux bords $\pm j_{max}$, le branchement se replie vers l'intérieur (vers $j$, $j \mp 1$, $j \mp 2$), ce qui garde toutes les probabilités positives. Ensuite, on décale chaque pas de $\alpha_m$, choisi par induction avant sur les prix d'Arrow-Debreu $Q_{m,j}$ :

$$
\alpha_m = \frac{1}{\Delta t}\ln\frac{\sum_j Q_{m,j}\, e^{-j\Delta x\,\Delta t}}{P(0, t_{m+1})}
$$

L'arbre reprend ainsi la courbe du jour à la précision machine.

**Bermudéenne.** Une swaption bermudéenne donne le droit d'entrer, à l'une des dates $T_k$, dans le swap qui court jusqu'à la même date finale au même strike. On remonte l'arbre ; à chaque date d'exercice, la valeur au nœud vaut

$$
V_m = \max\big(\text{swap}_k(x_m),\ \mathbb{E}[e^{-r\Delta t}V_{m+1}]\big)
$$

Le swap est valorisé au nœud par les zéro-coupons fermés ci-dessus. La frontière d'exercice est le niveau de $x$ (converti en taux swap) au-delà duquel exercer vaut mieux qu'attendre.

**Calibration.** On ajuste $\sigma$ (ou $a$ et $\sigma$) aux swaptions européennes co-terminales, par moindres carrés sur les prix relatifs $V_k^{HW}/V_k^{marché} - 1$ (prix de Jamshidian). Les prix de marché viennent d'une vol normale saisie par l'utilisateur.

**Rôle de $a$.** Avec un seul facteur, toutes les maturités sont mues par le même brownien, et $a$ amortit les chocs sur les taux longs. C'est donc $a$ qui règle la corrélation effective entre les swaps des différentes dates d'exercice. À rangée de vols européennes identique, une valeur plus forte de $a$ rend la bermudéenne plus chère. $a$ ne se lit pas sur les européennes seules : c'est un paramètre de risque de modèle. La page le montre en recalant $\sigma$ pour plusieurs valeurs de $a$.

**Ce que montre la page.**
- La rangée co-terminale : prix de marché, prix du modèle et prix de la bermudéenne.
- La frontière d'exercice, en taux swap.
- L'effet du retour à la moyenne $a$.
- Les vols de caplets ATM implicites du modèle.
- Les contrôles : l'arbre reprend la courbe, l'arbre est égal à Jamshidian sur chaque européenne, et la bermudéenne vaut au moins la plus chère des européennes.

**Limites.**
- Un seul facteur : pente et courbure ne bougent pas indépendamment.
- Le modèle est gaussien : les taux peuvent devenir négatifs, et le smile n'est pas reproduit.
- Les dates d'exercice sont ramenées au pas de l'arbre le plus proche (un demi-pas au plus).
- Les vols de swaptions sont des hypothèses saisies, car elles ne sont pas diffusées gratuitement.

**Retour à la moyenne qui s'annule.** $V(t,T) = \sigma^2 g(a\tau)/a^3$ avec $g(x) = x - 2(1 - e^{-x}) + (1 - e^{-2x})/2 \sim x^3/3$ : la forme fermée s'annule à l'arrondi pour $a\tau$ petit (à $a = 10^{-7}$, une swaption valait 12 fois sa limite de Ho-Lee). Sous $x = 10^{-2}$, $g$ vient de sa série $x^3/3 - x^4/4 + 7x^5/60 - x^6/24$ (erreur relative < $10^{-9}$) ; $B$ et la variance de $x$ passent par `expm1`. La limite $a \to 0$ est Ho-Lee, $V = \sigma^2\tau^3/3$. **Prime de choix de la date.** Bermudéenne moins la plus chère des européennes, toutes deux sur le même arbre : l'erreur de discrétisation s'annule (prime nulle avec une seule date). Contre la formule de Jamshidian, le biais propre de l'arbre (−0,4 % à 48 pas par an) sortait en prime négative.

### 21.10 Taux au jour le jour après le LIBOR : €STR, SOFR, OIS, futures et fallbacks

*Fichiers : `qplat/core/indices.py`, `qplat/pricers/rfr.py`, `qplat/data/market.py`, `api/routers/rfr.py` ; références : Henrard (2024), chapitres 6, 8, 10 et 21 ; méthodologies de la BCE et de la Fed de New York ; Hull et White (1990) et Brigo et Mercurio (2006) pour la convexité*

Le LIBOR était un taux à terme déclaré par des banques, connu en début de période. Ses remplaçants, l'€STR (BCE) et le SOFR (Fed de New York), sont des taux au jour le jour issus de transactions réelles. Un taux variable n'est donc plus connu qu'en **fin** de période.

**Données.** Les fixings quotidiens viennent du Data Portal de la BCE (série EST, depuis octobre 2019) et de l'API de la Fed de New York (depuis avril 2018), avec les valeurs officielles qui servent de contrôle : moyennes composées 1 semaine à 12 mois et index (BCE), moyennes 30, 90 et 180 jours et index SOFR (Fed). Le rafraîchissement retélécharge les quinze derniers jours. Une source en panne ne bloque pas l'autre.

**Composition en fin de période.** Le fixing $r_d$ publié pour le jour ouvré $d$ court jusqu'au jour ouvré suivant : celui du vendredi compte trois jours. Sur $[S, E)$, avec $\delta_d = n_d/360$ :

$$
1 + \delta\,r = \prod_d (1 + \delta_d\,r_d), \qquad r^{\text{arith}} = \frac{1}{\delta}\sum_d \delta_d\,r_d
$$

Un départ qui tombe hors jour ouvré prend le fixing précédent. Les deux banques centrales ne datent pas le départ de la même façon :
- la **Fed de New York** recule de 30, 90 ou 180 jours calendaires depuis la date de publication ;
- la **BCE** recule du même nombre de mois, puis applique la règle *modified preceding* sur TARGET : on recule au jour ouvré précédent, sauf si l'on change de mois, auquel cas on avance (dimanche 23 août 2026 → vendredi 21 août, mais dimanche 1ᵉʳ novembre → lundi 2 novembre). Cette règle a été trouvée en testant les trois conventions sur toutes les valeurs publiées.

L'index cumulé vérifie $I(t_2)/I(t_1) = \prod (1 + \delta_d\,r_d)$ sur $[t_1, t_2)$.

**Projection.** Sur une courbe déterministe, la composition des forwards quotidiens donne exactement $P(S)/P(E)$, quelle que soit la base. Une période en cours mélange trois facteurs :

$$
1 + \delta\,r = \underbrace{\prod_{d < k}(1 + \delta_d\,r_d)}_{\text{fixings publiés}} \cdot \underbrace{(1 + r_{\text{dernier}}\,\delta_{k,t})}_{\text{pont jusqu'à aujourd'hui}} \cdot \underbrace{\frac{P(t, \max(S,t))}{P(t, E)}}_{\text{courbe}}
$$

Le pont existe parce que le taux du jour n'est publié que le lendemain (€STR, SOFR) : le dernier fixing est prolongé jusqu'à la date de valorisation.

**OIS (table 21.1).** Pour l'€STR et le SOFR : départ à J+2 ouvrés, périodes annuelles comptées depuis l'échéance (une seule si moins d'un an), base ACT/360 et paiement deux jours ouvrés après la fin de période. Valeur pour le payeur du fixe :

$$
V = N\left[\sum_i \delta_i\,r_i\,P(t,p_i) - K \sum_i \delta_i^{\text{fixe}}\,P(t,p_i)\right], \qquad K_{\text{pair}} = \frac{\sum_i \delta_i\,r_i\,P(t,p_i)}{A}
$$

Sans décalage de paiement, la jambe variable se télescoperait en $P(t,S) - P(t,E)$. Le DV01 est la variation de valeur pour une baisse parallèle de 1 bp de la courbe.

**Futures (chapitre 10).** Le contrat 3M compose le taux d'une date IMM (troisième mercredi de mars, juin, septembre, décembre) à la suivante. Le contrat 1M fait la moyenne arithmétique du mois civil, chaque jour calendaire prenant le taux du dernier jour ouvré. Le prix coté vaut $100(1 - r)$. Margé chaque jour, le future vaut l'espérance du taux sous la probabilité risque-neutre, et non sous la probabilité forward. Sous Hull-White (section 21.9), avec $V(s,t)$ la variance de $\int_s^t x_u\,du$ :

$$
\mathbb{E}^{\mathbb{Q}}\!\left[e^{\int_a^b r_u\,du}\right] = \frac{P(0,a)}{P(0,b)}\exp\!\left\{\tfrac12\left[V(0,b) - V(0,a) + B(a,b)^2\,\mathrm{Var}\,x_a + V(a,b)\right]\right\}
$$

Le taux du future dépasse donc le forward. L'écart croît à peu près comme $\tfrac12\sigma^2 T_s T_e$ (limite de Ho-Lee, $a \to 0$) et disparaît sur la partie déjà fixée d'un contrat en cours.

**Fallbacks ISDA (tables 8.3 et 8.4).** Un contrat qui référençait le LIBOR paie désormais le taux au jour le jour composé sur la période, plus un spread fixe égal à la médiane sur cinq ans de l'écart historique entre les deux taux. Ce spread a été fixé le 5 mars 2021 pour le LIBOR, par exemple 26,161 bp pour l'USD 3M et 27,66 bp pour le GBP 6M. Le fallback s'applique depuis le 1er janvier 2022 pour le LIBOR GBP, EUR, CHF et JPY et les ténors USD 1W et 2M, publiés pour la dernière fois le 31 décembre 2021, et depuis le 1er juillet 2023 pour les autres ténors USD (annonce de la FCA du 5 mars 2021). La page applique ces spreads aux fixings du jour.

**Ce que montre la page.**
- Les fixings, avec les moyennes publiées et recalculées sur deux ans, et les dix dernières publications.
- L'OIS au pair ou déjà en vie, période par période, et la courbe OIS au pair.
- Les futures 3M et 1M avec leur convexité, comparée à l'ordre de grandeur de Ho-Lee.
- Les tables de conventions et de spreads de fallback, et les taux de fallback du jour.

**Limites.**
- Une seule courbe, construite sur les taux d'État (Treasuries, courbe AAA de la BCE), sert à projeter et à actualiser : faute de cotations OIS gratuites, le taux pair est théorique.
- Le calendrier USGS du SOFR est approché par celui de la Fed.
- Le décalage d'observation de deux jours ouvrés de la définition ISDA n'est pas appliqué aux fallbacks.
- La vol de Hull-White des futures est saisie.

**Cas limites.** Le taux d'un jour calendaire est celui du dernier jour ouvré qui le précède, connu ou projeté : valorisé un samedi, le week-end court sur le fixing du vendredi, déjà publié, et un future 1M vaut la même chose le vendredi et le samedi. Le contrôle Ho-Lee des futures est une borne haute ($\leq \tfrac12 \sigma^2 T_s T_e$, le retour à la moyenne ne fait que réduire la convexité) ; l'ordre de grandeur par en dessous n'est vérifié que tant que $a T_e \leq 0{,}5$. Une publication BCE qui n'a encore que l'index (les moyennes arrivent plus tard) ne donne plus de ligne vide, et la clé du cache des fixings compte aussi les moyennes publiées : un rafraîchissement entre l'index et les moyennes ne fige plus la vue sans elles.

### 21.11 Obligations callables et puttables dans Hull-White

*Fichiers : `qplat/instruments/fixed_income.py` (`CallableBond`), `qplat/pricers/callable_bond.py`, `api/routers/hull_white.py` ; références : Hull, *Options, Futures, and Other Derivatives* (arbre de Hull-White) ; Jamshidian (1989) ; Kalotay, Williams et Fabozzi (1993) pour l'OAS et la duration effective*

Une obligation **callable** donne à l'émetteur le droit de la rembourser à un prix fixé $K$ (pied de coupon, pour 100) à certaines dates de coupon. Elle vaut l'obligation classique moins cette option bermudéenne, très proche d'une swaption bermudéenne receveuse. Une **puttable** donne au porteur le droit de la revendre au prix $K$ : elle vaut l'obligation plus l'option.

**Arbre.** On reprend l'arbre trinomial de Hull-White de la section 21.9, calé sur la courbe du jour. Le pas divise la période des coupons ($\Delta t = $ période$/k$) : toutes les dates de coupon tombent au même décalage $\delta \in [0, \Delta t)$ après un pas $t_m$. $V_m(x)$ est la valeur en $t_m$ des flux payés à partir de $t_m$ :

$$
V_m = \mathbb{E}\!\left[e^{-(r+s)\Delta t}\,V_{m+1}\right] + \sum_{t_c \in [t_m, t_{m+1})} c\,P(t_m, t_c \mid x)\,e^{-s(t_c - t_m)}
$$

avec $P(t,T\mid x)$ le zéro-coupon de Hull-White en formule fermée et $s$ l'OAS (nul pour le prix du modèle). À une date d'exercice $t_e$, l'émetteur paie $K$ et le coupon du jour, puis annule les flux suivants :

$$
V_m \leftarrow \min\!\left(V_m,\ (K + c_e)\,P(t_m, t_e \mid x)\,e^{-s(t_e - t_m)}\right) \qquad \text{(puttable : max, au choix du porteur)}
$$

La décision est prise en $t_m$, au plus un pas avant $t_e$, et exactement en $t_e$ quand $\delta = 0$ (cas d'une échéance entière, comme sur la page).

**Volatilité.** $\sigma$ est calée sur les swaptions ATM co-terminales des dates d'exercice : exercice en $k$, fin à l'échéance de l'obligation. Leur vol normale est saisie, $a$ aussi. Le marché procède de la même façon : on cale le modèle sur les options qui ressemblent le plus à celle de l'obligation.

**Contrôle européen.** Avec une seule date d'exercice $T$, l'option est européenne sur les flux restants $a_i$, de strike $K$. Chaque $P(T,t_i\mid x)$ décroît en $x$, donc la décomposition de Jamshidian s'applique : on cherche $x^*$ tel que $\sum a_i P(T,t_i\mid x^*) = K$, et

$$
\text{Call} = \sum_i a_i\,\text{ZBC}\!\left(T, t_i, P(T,t_i\mid x^*)\right)
$$

La callable vaut alors l'obligation moins ce call ; la puttable vaut l'obligation plus le put correspondant. La page compare l'arbre à cette formule sur la première date.

**OAS, duration et convexité effectives.** L'OAS est le spread constant $s$ ajouté au taux court qui fait retrouver un prix de marché, une fois l'option valorisée. Pour une obligation sans option et sans volatilité, c'est le z-spread. La duration et la convexité effectives se calculent en choquant la courbe en parallèle de $\pm\Delta y$ ($\Delta y = 25$ bp : la convexité est une différence seconde divisée par $\Delta y^2$, et un choc de 10 bp amplifie le bruit de l'arbre, la frontière d'exercice sautant d'un nœud à l'autre ; à 25 bp, l'écart avec un choc de 50 bp ou un arbre quatre fois plus fin est de quelques pour cent), à OAS fixé, et en revalorisant l'option à chaque fois :

$$
D = \frac{P_- - P_+}{2P\,\Delta y}, \qquad C = \frac{P_+ + P_- - 2P}{P\,\Delta y^2}
$$

Quand les taux baissent, le prix d'une callable bute sur le prix de call : sa convexité devient négative et sa duration raccourcit.

**Rendements.** La page donne le rendement à chaque date de call (flux jusqu'à $t_e$, remboursement à $K$) et le rendement à l'échéance, sur le prix du modèle. Le rendement au pire (*yield to worst*) est le plus petit d'entre eux.

**Ce que montre la page.**
- Les prix avec et sans option, la valeur de l'option, la duration et la convexité effectives, et l'OAS si un prix de marché est saisi.
- Le prix selon un choc parallèle de la courbe, qui fait apparaître la convexité négative.
- La frontière d'exercice, en taux court critique.
- L'effet de $\sigma$ sur le prix.
- Les rendements à chaque date et le rendement au pire.

**Limites.**
- Un seul facteur, comme en section 21.9.
- Les vols de swaptions et le prix de marché sont saisis : les obligations callables ne sont pas cotées gratuitement.
- Pas de délai de préavis entre la décision et le remboursement, ni de risque de crédit de l'émetteur en dehors de l'OAS.
- Le prix d'exercice est le même à toutes les dates.

---

## 22. Données et orchestration

*Fichiers : `qplat/data/*.py`, `scripts/refresh.py`*

### 22.1 Sources

| Donnée | Source | Fréquence |
|---|---|---|
| Cours de clôture (2 ans) et dernier cours | yfinance | chaque passage |
| Nom, secteur, devise, dividende ($q$ = rendement sur 12 mois glissants) | yfinance | chaque passage |
| Chaînes d'options (US) | yfinance | chaque passage |
| Bilan : nombre d'actions, dettes court et long terme, devise des comptes (modèle de Merton) | yfinance | une fois par semaine |
| Taux USD | Trésor américain (CSV quotidien), repli FRED puis yfinance | chaque passage |
| Taux 3 mois depuis 1990 (USD) et 2004 (EUR), modèle de Vasicek | Trésor américain, BCE | une fois par semaine |
| Taux EUR | API de données de la BCE | chaque passage |
| Fixings €STR et SOFR, moyennes composées et index publiés (section 21.10) | BCE Data Portal (EST), API de la Fed de New York | chaque passage (quinze derniers jours) |
| Taux de change EUR/USD (conversion du portefeuille en euros) | yfinance (EURUSD=X) | chaque passage |
| VIX (vol implicite 30 jours du S&P 500, swaps de variance) | yfinance (^VIX) | chaque passage |
| Indice composite S&P mensuel depuis 1871 : prix, dividendes, bénéfices (régression prédictive) | données de Robert Shiller (shillerdata.com, repli sur la copie de Yale) | une fois par semaine |
| Facteurs Fama-French quotidiens depuis 1926 (marché, SMB, HML, RMW, CMA, momentum, taux sans risque) | bibliothèque de Kenneth French | une fois par semaine |
| News | flux RSS Yahoo Finance (édition FR pour l'Europe), Alpha Vantage en option | chaque passage |

Marché américain fermé, Yahoo Finance renvoie des chaînes d'options sans bid ni ask (0 des deux côtés). Une photo des chaînes n'est donc utilisable que si au moins la moitié de ses cotations sont des deux côtés. Elle doit aussi être complète : un téléchargement interrompu peut ne contenir qu'une échéance, toute cotée des deux côtés. Une photo doit donc avoir au moins la moitié des échéances et le quart des cotations de la plus grosse photo du même sous-jacent. Les chaînes stockées ont 8 ou 9 échéances ; la plus petite photo compte 42 % des cotations de la plus grosse.

Les pages, la conservation d'une photo par jour, l'historique de la surface, le contrôle du VIX et l'export du site appliquent la même règle (`USABLE_SNAPSHOT`, `qplat/data/db.py`). Ils prennent la dernière photo utilisable et complète, à défaut la dernière complète, à défaut la dernière tout court.

### 22.2 Volatilité réalisée

Volatilité par défaut des pricers et vol 1 mois de la vue d'ensemble :

$$
\sigma_{réalisée} = \sqrt{252} \times \text{écart-type}\big(\ln(S_t / S_{t-1})\big)
$$

sur les 252 derniers rendements journaliers (1 an) ou les 21 derniers (1 mois).

### 22.3 Rafraîchissement

Une tâche cron s'exécute toutes les 15 minutes en semaine. Le script ne rafraîchit que les sous-jacents dont le marché est ouvert :

| Marché | Fuseau | Ouverture |
|---|---|---|
| US | New York | 9h30 – 16h00 |
| EU | Paris | 9h00 – 17h30 |

Chaque tâche est journalisée dans la table `refresh_log`. Une erreur sur un sous-jacent n'interrompt pas les autres.

Pour la version en ligne, GitHub Actions exécute la même tâche toutes les heures en semaine (de 7h à 21h UTC), puis republie le site. Le workflow suit quatre règles :
- **Tests d'abord.** La suite de tests tourne en premier : un échec arrête tout avant la publication.
- **Base publiée.** Le workflow repart de la base déjà en ligne, téléchargée avec quatre nouvelles tentatives. Un 404 (rien de publié encore) part d'une base vide. Tout autre échec arrête la publication, et le site en ligne reste tel quel au lieu d'être remplacé par un site sans historique.
- **Contrôle de la base.** `scripts/check_database.py` vérifie la base téléchargée : fichier SQLite, `PRAGMA quick_check`, tables présentes, historique de prix non vide.
- **Données.** Une source qui échoue au rafraîchissement ne bloque jamais la publication. L'export signale ce qui manquera au site, sans s'arrêter : aucune chaîne d'options, ou une photo gardée cotée d'un seul côté ou incomplète. Ces alertes sont des annotations GitHub, reprises dans `manifest.json` (`warnings`).

Le scoring du sentiment ne porte que sur les news de moins de 7 jours, au plus 100 par passage. Ainsi, une interruption, comme un crédit épuisé, ne se transforme jamais en grosse facture de rattrapage.

Un rattrapage fait en local, sur une période plus longue, rejoint le site par le fichier versionné `seed/news_sentiment.json.gz` : `scripts/seed_history.py export` l'écrit depuis la base locale, et le workflow le fusionne avant chaque rafraîchissement. La fusion ne remplace jamais une ligne existante, elle comble seulement les trous.

**Caches.** La clé du cache des options de change contient la valeur du spot (et pas seulement sa date) ; celle du smile contient la version de la courbe ; les ajustements de modèles (marché, Heston, surface, exotiques, dépendants du chemin) sont vidés quand la courbe d'une devise change.

---

## 23. Sentiment des news par IA

*Fichier : `qplat/data/sentiment.py` — modèle `claude-opus-5-5`, effort `low`*

### 23.1 Scoring

Les titres non encore notés sont envoyés à Claude par paquets de 25, regroupés par sous-jacent. La consigne demande, pour chaque titre, l'impact probable sur le cours du sous-jacent dans les prochaines séances, vu par un actionnaire. Les titres sont traités comme des données, jamais comme des instructions. La réponse est contrainte par un schéma JSON :

| Champ | Contenu |
|---|---|
| `score` | nombre dans $[-1\,;\,1]$, borné côté serveur |
| `label` | very_negative, negative, neutral, positive ou very_positive |
| `rationale` | une phrase de justification |

### 23.2 Agrégation

Le sentiment d'un sous-jacent est une moyenne pondérée par la récence, avec une demi-vie de 3 jours. Pour un article d'âge $a$ jours et de score $s$ :

$$
w = 0{,}5^{\,a/3}, \qquad \text{Sentiment} = \frac{\sum w_i\, s_i}{\sum w_i}
$$

Le sentiment d'un secteur est la moyenne des sentiments de ses sous-jacents, pondérée par leur nombre d'articles.

---

## 24. Validation

*Dossier : `tests/` — 513 tests*

| Référence | Vérification |
|---|---|
| Hull, exemple 15.6 | call 4,7594 et put 0,8086 (S = 42, K = 40, r = 10 %, σ = 20 %, T = 0,5) |
| Page Cours | exemple 15.6 de Hull décomposé (d₁ = 0,7693, d₂ = 0,6278, N(d₁) = 0,7791, N(d₂) = 0,7349), jambes action et cash, parité call-put ; dichotomie = Brent à 10⁻⁴ en 14 itérations ; espérance sous p égale au prix seulement en p = π (call du cours : Δ = 0,5, B = −38,095, prix 11,905) ; contrat à la monnaie à environ 3 mois, vol implicite aller-retour ; journée couverte = ½ΓS²(σ²dt − m²) à 2·10⁻³ près, gain ½ΓS²σ²dt à m = 0 = theta moins le portage de la couverture, perte au-delà de σ√dt ; encadrement final de la dichotomie sous 10⁻⁴ ; chaque grecque prévoit la réévaluation complète à 5 % près ; gamma plus haut à 7 jours qu'à 3 mois ; bootstrap à 1 an refait à la main = courbe à 10⁻¹², obligation au pair = 100, D_mod d'un zéro-coupon = T/(1 + y/2), erreurs d'approximation en Δy² (duration) et Δy³ (convexité) |
| Relations d'arbitrage | parité call-put ; parité in/out des barrières ; obligation au pair égale à 100 |
| Grecques | formules fermées comparées aux différences finies |
| Convergence | arbre et Monte Carlo vers Black-Scholes, y compris avec une courbe non plate |
| Longstaff-Schwartz (2001) | put américain S = 36, K = 40, r = 6 %, σ = 20 %, T = 1 : 4,487 par l'arbre (exercice à tout instant, 2 000 pas) et 4,478 ± 0,01 par LSM (50 dates d'exercice par an), contre 4,478 dans le tableau 1 de l'article ; call sans dividende jamais exercé (égal à l'européen) ; grecques à politique figée : rho et gamma stables d'une graine à l'autre, cinq grecques proches de l'arbre |
| Haug, table 4-13 | les 24 valeurs de barrières retrouvées à $10^{-4}$ près ; Monte Carlo : theta à nombres aléatoires communs (même nombre de pas), barrière déjà franchie désactivée, delta du bon signe et de l'option vivante près de la barrière ; formule fermée finie à vol 0,2 %, parité in/out avec taux et dividende négatifs |
| Digitales | valeurs de Haug (cash et asset-or-nothing), parités, limite du call spread, delta et vega en formule fermée, Monte Carlo |
| Asiatiques | un fixing = européenne ; limite de Kemna-Vorst ; géométrique fermée vs Monte Carlo ; variable de contrôle (réduction > 50) ; Lévy à 1 % du Monte Carlo ; theta Monte Carlo quand un fixing passe pendant le décalage d'un jour ; erreur standard antithétique avec un nombre impair de trajectoires |
| Cliquets | formule fermée vs Monte Carlo ; somme des rendements forward ; delta nul ; floor global ; payoff recalculé à la main |
| Bootstrap | chaque quote repricée à $10^{-10}$ près |
| Autocall | cas dégénérés (zéro-coupon, forward prépayé, rappel certain) |
| Arbre | un nœud recalculé à la main redonne la valeur du moteur, gamma lu sur les nœuds à 10 % de Black-Scholes aux réglages de la page (100 à 2 000 pas, vol jusqu'à 50 %, strike à 1 % du spot), profil gamma d'une américaine régulier |
| Heston | limite Black-Scholes, parité, Monte Carlo, paramètres retrouvés par la calibration, paramètre en butée signalé |
| SVI / Dupire | ajustement retrouvé, vol locale d'une surface plate, détection d'arbitrage calendaire, Monte Carlo sous vol locale (vanille ATM à 28 jours à 2 % près sur une surface SPY), ailes d'un smile QQQ réel sous la borne de Lee et strike de variance sous 40 % |
| Risques | swap de variance en portefeuille (valeur nulle au strike juste, vega et gamma au départ, variance réalisée d'un swap en cours de vie, choc de vol) ; cap et option de change en portefeuille (cohérence avec les pricers, caplet en cours à sa valeur intrinsèque, choc de vol sur le smile FX) ; CDS en portefeuille (cohérence avec le moteur crédit, symétrie acheteur/vendeur, choc de spreads ≈ CS01, mise à jour des spreads) ; digitale, asiatique et cliquet en portefeuille, fixings passés lus dans l'historique ; valorisation en euros, cohérence Black-Scholes, stress linéaire exact, VaR historique et paramétrique, explication du P&L ; change tenu à part (delta EUR/USD hors du delta cash, choc actions sans effet sur EUR/USD, VaR sur les seuls sous-jacents actions, choc EUR/USD sur l'option et sur la conversion des positions en dollars) ; option à l'échéance du jour à sa valeur intrinsèque, jour de coupon sans perte (flux encaissé), swap de variance qui démarre sans theta ni gamma fantômes, résiduel nul d'un CDS sans mouvement, position en échec sous un choc signalée et non comptée à zéro, plancher de vol des options de change ; API : paramètre manquant et quantité nulle refusés en 422, sous-jacent sans historique sans erreur |
| Calcul stochastique et Girsanov | variation totale ≈ √(2N/π), variation quadratique → T avec un écart-type √(2/N), sommes d'Itô et au point droit (espérances 0 et T), martingales et non-martingales, Girsanov (E_P[Y] = 1, moyenne θT), échantillonnage préférentiel sans biais avec une variance divisée par plus de 100 hors de la monnaie, grecques Monte Carlo avec échantillonnage préférentiel |
| Théorie appliquée | exemple du cours (put 10,714 puis 11,820, Δ et B de chaque nœud, Q(S₂ = 96) = 0,46875), autofinancement à chaque nœud, absence d'arbitrage d < R < u, market maker couvert sur tous les chemins, convergence de l'arbre vers Black-Scholes, erreur de couverture en 1/√N (Derman-Kamal), indépendance du drift, P&L à vol réalisée ≠ implicite, backtest synthétique |
| Monde réel P et risque-neutre Q | Breeden-Litzenberger sur smile plat = lognormale (densité et répartition à 1e-5, moyenne = forward), mode < médiane < moyenne, quantiles décalés de e^{(μ−r)T}, skew : queue gauche plus épaisse à forward inchangé, noyau de prix décroissant si μ > r, erreur standard de μ̂ en σ/√années |
| Régression prédictive | biais simulé conforme à Stambaugh, pente γ du nuage, absence de biais sans corrélation des chocs, sur-rejet du t des MCO et taille correcte d'Amihud-Hurvich, p-valeurs du bootstrap, passage exact du temps continu au discret |
| Ornstein-Uhlenbeck et Vasicek | moments de la simulation exacte, paramètres retrouvés par régression AR(1), absence de rappel sur une série croissante, biais de la pente conforme à Kendall, limites du taux zéro, forward = −∂ ln P, zéro-coupon = Monte Carlo, calibration aller-retour, probabilité d'un taux négatif |
| Recherche (Moreira-Muir) | rendement mensuel composé et variance réalisée, MCO Newey-West, même volatilité par construction, variance constante → stratégie = facteur, alpha positif sous régimes de volatilité et nul sans, version temps réel sans look-ahead, plafond de levier et coûts, Tableau I sur le facteur marché 1926-2015 (α 4,9 %, β 0,60, appraisal 0,33) |
| Allocation | minimum variance et moyenne-variance sans contrainte égaux aux formules fermées, frontière contrainte au-dessus de la frontière de Markowitz, tangence de Sharpe maximal (y compris la formule Σ⁻¹(μ − r)), long-only et plafonds respectés, LASSO inactif en long-only et actif avec shorts, coûts qui réduisent puis gèlent la rotation, Ledoit-Wolf défini positif et moins rétréci avec plus de données, conversion en euros, backtest sans look-ahead |
| Swaps de variance | variance réalisée (convention sans moyenne), smile plat → σ², réplication du smile de Heston = variance espérée de Heston, convexité du swap de vol (Jensen et approximation), formule du VIX sur une chaîne Black-Scholes, troncature de la bande, interpolation à 30 jours, valeur d'un swap en cours de vie et vega, VIX recalculé sur 35 chaînes SPY stockées contre ^VIX (écart médian 0,48 point) |
| Caps / floors | caplet = Black-76, parité cap − floor = swap, cap = floor au strike ATM, Black ≈ Bachelier près de la monnaie, rejet de Black avec des taux négatifs, vol plate implicite |
| Options de change | Garman-Kohlhagen = Black-Scholes avec dividende étranger, parité, grecques par différences finies, aller-retour delta ↔ strike, straddle delta-neutre, Vanna-Volga reprice les piliers, smile plat, strangle de marché repricé, densité positive |
| CDS | survie d'une courbe par morceaux, jambe de protection en formule fermée, triangle du crédit, bootstrap exact, rejet d'une courbe inversée, CDS au pair de valeur nulle, CS01 ≈ RPV01 × nominal × 1 bp, jump-to-default |
| Merton | aller-retour de la calibration, dette = sans risque − put (Black-Scholes), monotonie en levier et en vol, courbe de survie, survie croissante signalée (V < D), vol implicite d'un spread, choc d'action à σ_V et D fixés (+0,98 bp pour −1 %, spread décroissant en E même très endetté), ligne de dette absente du bilan |
| Calendriers et FRA | dates de Pâques publiées, fériés NYSE et Fed 2026 et TARGET 2025, 252 séances NYSE en 2024, reports et fin de mois, dates d'un swap EUR 5 ans, paiements d'obligation, forward et réplication du FRA, FRA consécutifs chaînés |
| Conventions de marché (Henrard) | trois exemples ACT/ACT ISDA, ajustements des quatre méthodes 30/360, ACT/365A, NL/365, ACT/365L, les quatre stubs ACT/ACT ICMA, BUS/252 sur TARGET, six exemples de report (dont bimensuel et fin de mois), jambe de 15 mois payant à 3, 9 et 15 mois, dates intermédiaires non reportées, les cinq FRA de la table 22.1 (fixing, début, fin, fin du dépôt), dates IMM |
| Swaptions | exemple de Hull (2,07), parité, règlement cash contre Monte Carlo, vols implicites aller-retour, grecques ; modèle de marché Libor : obligations et options sur forwards repricées, taux swap martingale, accord avec Rebonato |
| SABR | Black-Scholes (β = 1, ν = 0) et modèle normal (β = 0, ν = 0) retrouvés, cubique ATM, sens des paramètres et backbone, SABR décalé, calibration aller-retour, densité d'intégrale 1 et densité négative détectée, formule de Hagan contre Monte Carlo à 0,4 point de vol, swaption SABR = Bachelier quand ν → 0, racine parasite de la cubique ATM refusée, lab sans variante β = 1 à 25 ans |
| CMS et convexité | Réplication de E[S²] = formules fermées (Bachelier, Black), Libor in arrears répliqué = formule de Black, a·S₀ + b = P(0,T_p)/A, ajustement normal fermé, parité caplet − floorlet sur trois smiles, limite à vol nulle, SABR (β = 0, ν → 0) = normal, ajustement croissant en ν, spread option : parité, ρ = 1, Monte Carlo, prix décroissant en ρ |
| ZABR | γ = 1 : formule fermée SABR d'ordre 0 retrouvée (9 cas β × ρ), ν = 0 : vol locale exacte, ATM α(F+s)^β, vol locale effective cohérente avec x(K), effet monotone de γ sur les ailes, EDP : densité positive, masse 1 et moyenne F, prix ATM calibré, convergence vers Bachelier, densité de Hagan négative là où l'EDP reste positive |
| Unwind et base CDS-obligation | exemple 400 → 300 bp, RPV01 recalculé à la main, décomposition additive, espérance de la position opposée = valeur d'unwind, z-spread et asset swap aller-retour, base PECS nulle au prix CDS, espérance du montage = décote |
| Hull-White | obligations du modèle = courbe du jour (formule fermée et arbre, à 1e-12 par les prix d'Arrow-Debreu), probabilités de l'arbre dans [0, 1], options sur zéro-coupon et swaption de Jamshidian = Monte Carlo du taux court, parités, limite de Ho-Lee (a → 0), swaption européenne de l'arbre = Jamshidian, bermudéenne ≥ max des européennes et stable en nombre de pas, calibration aller-retour, prime de la bermudéenne croissante en a |
| Obligations callables | arbre sans option = actualisation sur la courbe, une seule date de call = obligation − call de Jamshidian (et puttable = obligation + put) sur trois dates et strikes, parité call − put des options sur obligation, callable < européenne < sans option, prix de call inaccessible → obligation classique, prix décroissant en σ, limite sans volatilité = rachat optimal déterministe, convergence, OAS aller-retour et égal au z-spread sans option, duration effective = duration de la courbe, callable plus courte et de convexité négative, convexité effective par défaut (choc de 25 bp) à 5 % de celle d'un choc de 50 bp, rendement au pire |
| €STR, SOFR et OIS | moyennes composées 1M et 3M de la BCE et 30 et 90 jours de la Fed de New York recalculées à partir des fixings réels (à l'arrondi de publication près), rapports d'index €STR et SOFR, composition sur un week-end et départ hors jour ouvré, tables 6.1, 21.1, 8.3 et 8.4, OIS : jambe variable = Σ (P(s)/P(e) − 1) P(p), valeur nulle au pair, taux pair d'une période en formule fermée, swap en vie sur fixings, futures : dates IMM et mois civil, contrats échus = fixings, convexité nulle sans vol, positive, croissante et de l'ordre de Ho-Lee, espérance de Hull-White contre Monte Carlo, taux de fallback et dates d'effet |
| API | routes testées sur une base de test synthétique, dont une chaîne d'options générée par Heston ; réponses en anglais |
| Publication | relevé d'options partiel (une échéance, tout coté des deux côtés) écarté au profit du relevé complet, en base comme à l'export ; relevé complet plus récent retenu ; relevé partiel gardé s'il est le seul ; alertes d'export (aucune chaîne, relevé coté d'un seul côté) ; base restaurée refusée si vide, page HTML à la place de la base ou sans historique de prix |
| Version anglaise | plus de français dans les formules de provenance (rfr, sabr, hull-white), point décimal en anglais, noms de séries et échéances de change traduits, erreur arithmétique = 422 avec un message traduit |
| Cas limites (revue du 4 décembre 2026) | crédit : bootstrap qui dit pourquoi il échoue (courbe inversée, recouvrement, survie nulle), rec01 en différence arrière, CS01 contrôlé au pair ; caches du change, du smile et des modèles invalidés par le spot et la courbe ; autocall à nombre entier de périodes ; taux : date de négociation d'un FRA un week-end, stub d'une seule période, 30/360 US en fin février, nombre de périodes d'une quote pair, obligation sur un taux plat, future obligataire continu à une date de coupon, TARGET le 31/12/2001, future 1M identique vendredi et samedi, contrôles DV01 et Ho-Lee sans fausse alerte, fixings sans ligne vide et cache à jour ; taux-vol : Hull-White continu quand a → 0, prime de choix nulle avec une date, périodes de cap de la fréquence demandée, pricers sur taux plat, densité ZABR sans fausse alerte ; vanilles : theta fermé = dérivée avec une courbe, Monte Carlo et arbre aux bornes de la page (500 %, 30 ans), delta de call ≤ 1, pas de −0, vol implicite avec `OptionType` et à l'intrinsèque, échantillonnage préférentiel dans la monnaie ; volatilité : règle CBOE des deux bids nuls, Heston à T → 0 et σ → 0, jour sans cotation hors de l'historique, theta Heston stable d'une graine à l'autre |

---

## 25. Limites et extensions possibles

- **Volatilité** : Heston et volatilité locale sont calibrés séparément. Un modèle à volatilité locale-stochastique (LSV) combinerait les deux.
- **Calendrier** : calendriers par règle, sans demi-séances ; échéanciers datés pour les FRA, les caps et les obligations du portefeuille seulement (section 2.4).
- **Future obligataire** : sans option *cheapest-to-deliver* ni ajustement de convexité.
- **Options européennes** : Yahoo ne diffuse pas de chaînes d'options pour l'Europe, donc pas de smile EUR.
- **Courbe OIS** : une seule courbe (taux d'État) projette et actualise ; une construction multi-courbe à partir de cotations OIS séparerait les deux (section 21.10).
- **Taux** : déterministes pour la plupart des pricers. Le modèle de Hull-White (sections 21.9 et 21.11) valorise les swaptions européennes et bermudéennes et les obligations callables ; il pourrait aussi valoriser les produits structurés de taux, et un modèle à deux facteurs (G2++) décorrélerait les maturités.

---

## 26. Références

- Hagan, P., Kumar, D., Lesniewski, A. et Woodward, D. (2002). Managing Smile Risk. *Wilmott Magazine*.
- West, G. (2005). Calibration of the SABR model in illiquid markets. *Applied Mathematical Finance*.
- Hagan, P. (2003). Convexity Conundrums: Pricing CMS Swaps, Caps, and Floors. *Wilmott Magazine*.
- Andreasen, J. et Huge, B. (2011). ZABR – Expansions for the Masses. *SSRN*.
- Andreasen, J. et Huge, B. (2011). Volatility Interpolation. *Risk Magazine*.
- Berestycki, H., Busca, J. et Florent, I. (2002). Asymptotics and calibration of local volatility models. *Quantitative Finance*.
- Brace, A., Gatarek, D. et Musiela, M. (1997). The market model of interest rate dynamics. *Mathematical Finance*.
- Rebonato, R. (2002). *Modern Pricing of Interest-Rate Derivatives*. Princeton.
- O'Kane, D. et Turnbull, S. (2003). *Valuation of Credit Default Swaps*. Lehman Brothers.
- Hull, J., Predescu, M. et White, A. (2004). The relationship between credit default swap spreads, bond yields, and credit rating announcements. *Journal of Banking & Finance*.
- Black, F. & Scholes, M. (1973). *The Pricing of Options and Corporate Liabilities*. Journal of Political Economy.
- Merton, R. (1973). *Theory of Rational Option Pricing*. Bell Journal of Economics.
- Merton, R. (1974). *On the Pricing of Corporate Debt: The Risk Structure of Interest Rates*. Journal of Finance.
- ISDA (2009). *ISDA CDS Standard Model* (conventions du « Big Bang » des CDS).
- Glasserman, P. (2003). *Monte Carlo Methods in Financial Engineering*. Springer (chapitre 4.6, échantillonnage préférentiel).
- Derman, E. & Kamal, M. (1999). *When You Cannot Hedge Continuously: The Corrections of Black-Scholes*. Risk.
- Carr, P. (2005). *FAQ's in Option Pricing Theory*. Journal of Derivatives.
- Ahmad, R. & Wilmott, P. (2005). *Which Free Lunch Would You Like Today, Sir? Delta Hedging, Volatility Arbitrage and Optimal Portfolios*. Wilmott Magazine.
- Moreira, A. & Muir, T. (2017). *Volatility-Managed Portfolios*. Journal of Finance.
- Cederburg, S., O'Doherty, M., Wang, F. & Yan, X. (2020). *On the Performance of Volatility-Managed Portfolios*. Journal of Financial Economics.
- Fama, E. & French, K. (1993, 2015). *Common Risk Factors in the Returns on Stocks and Bonds* ; *A Five-Factor Asset Pricing Model*. Journal of Financial Economics.
- Newey, W. & West, K. (1987). *A Simple, Positive Semi-Definite, Heteroskedasticity and Autocorrelation Consistent Covariance Matrix*. Econometrica.
- Markowitz, H. (1952). *Portfolio Selection*. Journal of Finance.
- Michaud, R. (1989). *The Markowitz Optimization Enigma: Is Optimized Optimal?* Financial Analysts Journal.
- Jorion, P. (1986). *Bayes-Stein Estimation for Portfolio Analysis*. Journal of Financial and Quantitative Analysis.
- Jagannathan, R. & Ma, T. (2003). *Risk Reduction in Large Portfolios: Why Imposing the Wrong Constraints Helps*. Journal of Finance.
- Ledoit, O. & Wolf, M. (2004). *A Well-Conditioned Estimator for Large-Dimensional Covariance Matrices*. Journal of Multivariate Analysis.
- DeMiguel, V., Garlappi, L. & Uppal, R. (2009). *Optimal Versus Naive Diversification: How Inefficient Is the 1/N Portfolio Strategy?* Review of Financial Studies.
- Brodie, J., Daubechies, I., De Mol, C., Giannone, D. & Loris, I. (2009). *Sparse and Stable Markowitz Portfolios*. PNAS.
- Demeterfi, K., Derman, E., Kamal, M. & Zou, J. (1999). *More Than You Ever Wanted to Know About Volatility Swaps*. Goldman Sachs Quantitative Strategies.
- Carr, P. & Madan, D. (1998). *Towards a Theory of Volatility Trading*. Volatility, Risk Publications.
- Carr, P. & Wu, L. (2009). *Variance Risk Premiums*. Review of Financial Studies.
- CBOE (2019). *VIX White Paper: Cboe Volatility Index*.
- Black, F. (1976). *The Pricing of Commodity Contracts*. Journal of Financial Economics.
- Bachelier, L. (1900). *Théorie de la spéculation*. Annales scientifiques de l'École normale supérieure.
- Garman, M. & Kohlhagen, S. (1983). *Foreign Currency Option Values*. Journal of International Money and Finance.
- Castagna, A. & Mercurio, F. (2007). *The Vanna-Volga Method for Implied Volatilities*. Risk.
- Clark, I. (2011). *Foreign Exchange Option Pricing: A Practitioner's Guide*. Wiley.
- O'Kane, D. (2008). *Modelling Single-name and Multi-name Credit Derivatives*. Wiley.
- Cox, J., Ross, S. & Rubinstein, M. (1979). *Option Pricing: A Simplified Approach*. Journal of Financial Economics.
- Reiner, E. & Rubinstein, M. (1991). *Breaking Down the Barriers*. Risk.
- Broadie, M., Glasserman, P. & Kou, S. (1997). *A Continuity Correction for Discrete Barrier Options*. Mathematical Finance.
- Longstaff, F. & Schwartz, E. (2001). *Valuing American Options by Simulation: A Simple Least-Squares Approach*. Review of Financial Studies.
- Svensson, L. (1994). *Estimating and Interpreting Forward Interest Rates*. NBER Working Paper.
- Lewis, A. (2001). *A Simple Option Formula for General Jump-Diffusion and Other Exponential Lévy Processes*.
- Heston, S. (1993). *A Closed-Form Solution for Options with Stochastic Volatility*. Review of Financial Studies.
- Albrecher, H., Mayer, P., Schoutens, W. & Tistaert, J. (2007). *The Little Heston Trap*. Wilmott Magazine.
- Dupire, B. (1994). *Pricing with a Smile*. Risk.
- Gatheral, J. (2006). *The Volatility Surface*. Wiley.
- Gatheral, J. & Jacquier, A. (2014). *Arbitrage-free SVI Volatility Surfaces*. Quantitative Finance.
- Lee, R. (2004). *The Moment Formula for Implied Volatility at Extreme Strikes*. Mathematical Finance.
- Glasserman, P. (2003). *Monte Carlo Methods in Financial Engineering*. Springer.
- Haug, E. G. (2007). *The Complete Guide to Option Pricing Formulas*. McGraw-Hill.
- Hull, J. (2022). *Options, Futures, and Other Derivatives*. Pearson.
- Vasicek, O. (1977). *An Equilibrium Characterization of the Term Structure*. Journal of Financial Economics.
- Kendall, M. (1954). *Note on Bias in the Estimation of Autocorrelation*. Biometrika.
- Stambaugh, R. (1999). *Predictive Regressions*. Journal of Financial Economics.
- Amihud, Y. et Hurvich, C. (2004). *Predictive Regressions: A Reduced-Bias Estimation Method*. Journal of Financial and Quantitative Analysis.
- Goyal, A. et Welch, I. (2008). *A Comprehensive Look at the Empirical Performance of Equity Premium Prediction*. Review of Financial Studies.
- Shiller, R. (2000). *Irrational Exuberance*. Princeton University Press (données mensuelles du S&P depuis 1871).
- Cox, J., Ingersoll, J. & Ross, S. (1985). *A Theory of the Term Structure of Interest Rates*. Econometrica.
- Hull, J. & White, A. (1990). *Pricing Interest-Rate-Derivative Securities*. Review of Financial Studies.
- Henrard, M. (2024). *Interest Rate Instruments and Market Conventions Guide*, post-LIBOR edition. muRisQ et OpenGamma.
- Banque centrale européenne. *Compounded €STR average rates and index* (méthodologie de calcul publiée avec les séries EST).
- Federal Reserve Bank of New York. *SOFR Averages and Index* (méthodologie de calcul).
- ISDA (2020). *IBOR Fallbacks Supplement* (Supplement 70 aux 2006 ISDA Definitions).
- Hull, J. & White, A. (1994). *Numerical Procedures for Implementing Term Structure Models I: Single-Factor Models*. Journal of Derivatives.
- Jamshidian, F. (1989). *An Exact Bond Option Formula*. Journal of Finance.
- Brigo, D. & Mercurio, F. (2006). *Interest Rate Models – Theory and Practice*. Springer.
- Kalotay, A., Williams, G. et Fabozzi, F. (1993). *A Model for Valuing Bonds and Embedded Options*. Financial Analysts Journal.

import { Link } from "react-router-dom";
import { ReplicatedResults } from "../components/ReplicatedResults";
import { STATIC_MODE } from "../engine/bridge";
import { tr } from "../lib/i18n";
import { TEST_COUNT } from "../lib/tour";
import { AuthorLine, useStartTour } from "../components/Tour";

/** About Argus: what it is, what it covers, how it runs, why the numbers can be trusted. Facts only. */

type Pair = [string, string];
const t = (p: Pair) => tr(p[0], p[1]);

const AREAS: { title: Pair; text: Pair; links: { to: string; label: Pair }[] }[] = [
  {
    title: ["Pricing", "Pricing"],
    text: ["Options vanille et américaines (Black-Scholes, arbre binomial, Monte Carlo, Longstaff-Schwartz), barrières, digitales, asiatiques, cliquets, autocalls, avec les grecques partout.",
      "Vanilla and American options (Black-Scholes, binomial tree, Monte Carlo, Longstaff-Schwartz), barriers, digitals, Asians, cliquets, autocalls, with Greeks everywhere."],
    links: [{ to: "/options", label: ["Options vanille", "Vanilla options"] }, { to: "/methods", label: ["Méthodes", "Methods"] },
      { to: "/exotics", label: ["Exotiques", "Exotics"] }, { to: "/structured", label: ["Structurés", "Structured"] }],
  },
  {
    title: ["Volatilité", "Volatility"],
    text: ["Smile implicite calculé sur les chaînes d'options, surfaces SVI, vol locale de Dupire, Heston calibré, swaps de variance et VIX recalculé.",
      "Implied smile computed from option chains, SVI surfaces, Dupire local vol, calibrated Heston, variance swaps and a recomputed VIX."],
    links: [{ to: "/volatility", label: ["Vol implicite", "Implied vol"] }, { to: "/models", label: ["Modèles", "Models"] },
      { to: "/variance", label: ["Variance", "Variance"] }],
  },
  {
    title: ["Taux, change et crédit", "Rates, FX and credit"],
    text: ["Courbes zéro-coupon USD et EUR, obligations, futures et FRA, calendriers de jours ouvrés et conventions de marché (treize bases de calcul, périodes irrégulières), caps, floors et swaptions (Black-76, Bachelier, smile SABR et ZABR sans arbitrage), swaptions bermudéennes et obligations callables dans le modèle de Hull-White (OAS, duration effective), €STR et SOFR (moyennes composées recalculées, OIS, futures et convexité, fallbacks du LIBOR), CMS et spread options CMS (ajustement de convexité par réplication), options de change avec smile Vanna-Volga, CDS (pricing, unwind, base avec les obligations) et modèle de Merton.",
      "USD and EUR zero-coupon curves, bonds, futures and FRAs, business-day calendars and market conventions (thirteen day counts, stubs), caps, floors and swaptions (Black-76, Bachelier, SABR smile and arbitrage-free ZABR), Bermudan swaptions and callable bonds in the Hull-White model (OAS, effective duration), €STR and SOFR (compounded averages recomputed, OIS, futures and convexity, LIBOR fallbacks), CMS and CMS spread options (convexity adjustment by replication), FX options with a Vanna-Volga smile, CDS (pricing, unwind, basis against bonds) and the Merton model."],
    links: [{ to: "/rates", label: ["Courbes", "Curves"] }, { to: "/rates-fx", label: ["Taux et change", "Rates and FX"] },
      { to: "/credit", label: ["Crédit", "Credit"] }],
  },
  {
    title: ["Portefeuille et allocation", "Portfolio and allocation"],
    text: ["Un livre de positions de tous ces produits : VaR et expected shortfall, stress tests, P&L explain ; allocation moyenne-variance avec estimateurs robustes et backtest contre 1/N.",
      "A book holding all of these products: VaR and expected shortfall, stress tests, P&L explain; mean-variance allocation with robust estimators and a backtest against 1/N."],
    links: [{ to: "/portfolio", label: ["Portefeuille", "Portfolio"] }, { to: "/allocation", label: ["Allocation", "Allocation"] }],
  },
  {
    title: ["Recherche et théorie", "Research and theory"],
    text: ["Portefeuilles à volatilité pilotée (Moreira et Muir) sur les facteurs Fama-French depuis 1926, et des laboratoires de finance en temps continu : réplication, couverture delta, calcul stochastique, Girsanov, probabilités P et Q.",
      "Volatility-managed portfolios (Moreira and Muir) on the Fama-French factors since 1926, and continuous-time finance labs: replication, delta hedging, stochastic calculus, Girsanov, P and Q measures."],
    links: [{ to: "/research", label: ["Recherche", "Research"] }, { to: "/theory", label: ["Théorie appliquée", "Applied theory"] }],
  },
];

const STACK: { name: string; role: Pair }[] = [
  { name: "qplat", role: ["Moteur Python (numpy, scipy, pandas) : instruments, pricers, modèles, risque, données.", "Python engine (numpy, scipy, pandas): instruments, pricers, models, risk, data."] },
  { name: "FastAPI", role: ["API qui expose le moteur à l'interface.", "API exposing the engine to the interface."] },
  { name: "React", role: ["Interface (TypeScript, Vite, ECharts) avec une page d'explication par sujet.", "Interface (TypeScript, Vite, ECharts) with an explainer page per topic."] },
  { name: "Pyodide", role: ["Sur la version en ligne, tout le moteur Python tourne dans le navigateur, en WebAssembly : aucun serveur.", "On the online version, the whole Python engine runs in the browser, in WebAssembly: no server."] },
];

const SOURCES: { name: Pair; what: Pair }[] = [
  { name: ["Yahoo Finance", "Yahoo Finance"],
    what: ["chaînes d'options US, cours de clôture sur 2 ans, fiche des titres (secteur, dividende, bilan), change EUR/USD, VIX ; l'essentiel du volume",
      "US option chains, two years of closing prices, company data (sector, dividend, balance sheet), EUR/USD, VIX; most of the volume"] },
  { name: ["Flux RSS Yahoo Finance", "Yahoo Finance RSS feeds"],
    what: ["news des titres (édition française pour l'Europe)", "news for each stock (French edition for Europe)"] },
  { name: ["Claude (Anthropic)", "Claude (Anthropic)"],
    what: ["note de sentiment de chaque news", "a sentiment score for each news item"] },
  { name: ["Bibliothèque de Kenneth French", "Kenneth French data library"],
    what: ["facteurs Fama-French quotidiens depuis 1926", "daily Fama-French factors since 1926"] },
  { name: ["Trésor américain et BCE", "US Treasury and ECB"],
    what: ["courbes de taux USD et EUR, taux 3 mois depuis 1990 (USD) et 2004 (EUR) ; repli sur la FRED pour l'USD",
      "USD and EUR rate curves, 3-month rates since 1990 (USD) and 2004 (EUR); FRED as a fallback for USD"] },
  { name: ["BCE et Fed de New York", "ECB and New York Fed"],
    what: ["fixings quotidiens de l'€STR et du SOFR, moyennes composées et index publiés", "daily €STR and SOFR fixings, published compounded averages and indices"] },
  { name: ["Robert Shiller", "Robert Shiller"],
    what: ["S&P mensuel depuis 1871 : prix, dividendes, bénéfices", "monthly S&P since 1871: prices, dividends, earnings"] },
];

/** What Argus does not do (methodology §25 and §18.5, §16.4, §22.2): stated so a reader knows where each number stops. */
const LIMITS: { title: Pair; items: Pair[] }[] = [
  {
    title: ["Modèles", "Models"],
    items: [
      ["Taux déterministes dans la plupart des pricers. Hull-White, à un facteur, ne sert qu'aux swaptions et aux obligations callables : sans G2++, toutes les maturités bougent ensemble.",
        "Deterministic rates in most pricers. Hull-White, a one-factor model, only serves swaptions and callable bonds: without G2++, all maturities move together."],
      ["Une seule courbe (taux d'État) projette et actualise : pas de construction multi-courbe à partir des cotations OIS.",
        "A single curve (government rates) both projects and discounts: no multi-curve build from OIS quotes."],
      ["Heston et volatilité locale sont calibrés séparément : pas de modèle à volatilité locale-stochastique (LSV).",
        "Heston and local volatility are calibrated separately: no local-stochastic volatility (LSV) model."],
      ["Future obligataire à un seul livrable, sans option cheapest-to-deliver.",
        "Bond future with a single deliverable, without the cheapest-to-deliver option."],
    ],
  },
  {
    title: ["Données", "Data"],
    items: [
      ["Yahoo ne diffuse pas de chaînes d'options européennes : pas de smile EUR.",
        "Yahoo publishes no European option chains: no EUR smile."],
      ["La volatilité par défaut des pricers est la volatilité réalisée sur un an, pas une volatilité implicite : le prix affiché n'est pas un prix de marché tant qu'on ne la remplace pas.",
        "The pricers' default volatility is the one-year realised volatility, not an implied one: the price shown is not a market price until it is replaced."],
      ["Sources gratuites, rafraîchies au mieux toutes les heures en ligne : pas de temps réel. Une source en échec laisse les données du passage précédent.",
        "Free sources, refreshed at best every hour online: no real time. A failing source leaves the data of the previous run."],
    ],
  },
  {
    title: ["Risque", "Risk"],
    items: [
      ["La VaR à 1 jour rejoue environ deux ans d'historique avec une approximation delta-gamma, et ne couvre que le risque actions ; taux, volatilité et change passent par les stress tests.",
        "The 1-day VaR replays about two years of history with a delta-gamma approximation and covers equity risk only; rates, volatility and FX go through the stress tests."],
      ["Les obligations callables se valorisent sur leur page, pas encore dans le portefeuille.",
        "Callable bonds are valued on their own page, not yet in the portfolio."],
    ],
  },
  {
    title: ["Recherche", "Research"],
    items: [
      ["Moreira et Muir : la constante de mise à l'échelle est estimée sur tout l'échantillon. Estimée sans regarder le futur, l'alpha baisse nettement (Cederburg, O'Doherty, Wang et Yan, 2020) ; la page permet de tester cette version, un plafond de levier et des coûts.",
        "Moreira and Muir: the scaling constant is estimated on the full sample. Estimated without look-ahead, the alpha drops markedly (Cederburg, O'Doherty, Wang and Yan, 2020); the page lets you test that version, a leverage cap and costs."],
      ["Le sentiment des news est la note d'un modèle de langage : il n'est pas validé comme signal de trading.",
        "News sentiment is a language model's score: it is not validated as a trading signal."],
    ],
  },
];

export default function About() {
  const startTour = useStartTour();
  return (
    <div className="about">
      <div className="page-head">
        <div>
          <h1 className="page-title">{tr("Présentation d'Argus", "About Argus")}</h1>
          <div className="page-sub">{tr("Une plateforme quant de pricing, de risque et de recherche", "A quant pricing, risk and research platform")}</div>
        </div>
      </div>

      <section className="about-lead">
        <p>
          {tr("Argus price des produits dérivés, de taux et de crédit, mesure le risque d'un portefeuille et reproduit des résultats de recherche publiés, sur des données de marché réelles rafraîchies chaque heure. Chaque modèle est expliqué en français simple, documenté avec ses formules et testé contre une référence publiée.",
            "Argus prices derivatives, rates and credit products, measures the risk of a portfolio and reproduces published research results, on real market data refreshed every hour. Every model is explained in plain words, documented with its formulas and tested against a published reference.")}
        </p>
        <p className="secondary">
          {tr("Argus Panoptes, le géant aux cent yeux de la mythologie grecque, surveillait tout sans jamais dormir : la plateforme garde un œil sur chaque sous-jacent.",
            "Argus Panoptes, the hundred-eyed giant of Greek myth, watched everything and never slept: the platform keeps an eye on every underlying.")}
        </p>
        <AuthorLine />
        <p className="about-tour">
          <button className="btn" onClick={() => startTour(0)}>{tr("Faire le parcours guidé, en quatre pages", "Take the guided tour, in four pages")}</button>{" "}
          <Link className="btn ghost" to="/learn">{tr("Débuter : le cours sur les options", "New to options? The course")}</Link>
        </p>
      </section>

      <section className="about-section">
        <h2>{tr("Ce que couvre Argus", "What Argus covers")}</h2>
        <div className="about-areas">
          {AREAS.map((a) => (
            <article key={a.title[1]} className="about-area">
              <h3>{t(a.title)}</h3>
              <p>{t(a.text)}</p>
              <p className="about-links">
                {a.links.map((l, i) => (
                  <span key={l.to}>{i > 0 && " · "}<Link to={l.to}>{t(l.label)}</Link></span>
                ))}
              </p>
            </article>
          ))}
        </div>
      </section>

      <section className="about-section">
        <h2>{tr("Pourquoi faire confiance aux chiffres", "Why the numbers can be trusted")}</h2>
        <p className="about-prose">
          {tr(`${TEST_COUNT} tests automatisés comparent la plateforme à des valeurs publiées : prix de référence, tableaux d'articles, formules fermées. La méthodologie complète, avec toutes les formules, tient en 26 sections.`,
            `${TEST_COUNT} automated tests compare the platform with published values: reference prices, tables from papers, closed-form formulas. The full methodology, with every formula, runs to 26 sections.`)}{" "}
          <Link to="/documentation">{tr("Lire la méthodologie →", "Read the methodology →")}</Link>
        </p>
        <ReplicatedResults />
      </section>

      <section className="about-section">
        <h2>{tr("Limites connues", "Known limits")}</h2>
        <p className="about-prose">
          {tr("Ce qu'Argus ne fait pas, pour savoir jusqu'où va chaque chiffre. Les extensions possibles sont détaillées dans la méthodologie (section 25).",
            "What Argus does not do, so that the reach of each number is clear. Possible extensions are set out in the methodology (section 25).")}{" "}
          <Link to="/documentation">{tr("Lire la méthodologie →", "Read the methodology →")}</Link>
        </p>
        <div className="about-areas about-limits">
          {LIMITS.map((g) => (
            <article key={g.title[1]} className="about-area">
              <h3>{t(g.title)}</h3>
              <ul>{g.items.map((it) => <li key={it[1]}>{t(it)}</li>)}</ul>
            </article>
          ))}
        </div>
      </section>

      <section className="about-section about-two">
        <div>
          <h2>{tr("Comment ça marche", "How it works")}</h2>
          <dl className="about-stack">
            {STACK.map((s) => (
              <div key={s.name}>
                <dt>{s.name}</dt>
                <dd>{t(s.role)}</dd>
              </div>
            ))}
          </dl>
        </div>
        <div>
          <h2>{tr("Données", "Data")}</h2>
          <ul className="about-sources">
            {SOURCES.map((s) => <li key={s.name[1]}><strong>{t(s.name)}</strong>{tr(" : ", ": ")}{t(s.what)}</li>)}
          </ul>
          <p className="muted about-note">
            {STATIC_MODE
              ? tr("Version en ligne : un workflow GitHub Actions rafraîchit les données toutes les heures en semaine et republie le site. Le premier chargement transfère environ 35 Mo, dont 28 Mo pour Python, numpy, scipy et pandas, mis en cache ensuite.",
                "Online version: a GitHub Actions workflow refreshes the data every hour on weekdays and republishes the site. The first load transfers about 35 MB, 28 MB of it for Python, numpy, scipy and pandas, cached afterwards.")
              : tr("Version locale : les données se rafraîchissent à la demande avec le bouton Actualiser.",
                "Local version: data refresh on demand with the Refresh button.")}
          </p>
        </div>
      </section>

      <section className="about-section about-close">
        <p>
          {tr("Un projet personnel, dont le code est public :", "A personal project, with public source code:")}{" "}
          <a href="https://github.com/Camille-Auvity/argus" target="_blank" rel="noreferrer">github.com/Camille-Auvity/argus ↗</a>
        </p>
      </section>
    </div>
  );
}

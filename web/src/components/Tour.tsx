import { ArrowLeft, ArrowRight, X } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { portfolioApi } from "../api/client";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { STATIC_MODE } from "../engine/bridge";
import { useTicker } from "../lib/hooks";
import { tr } from "../lib/i18n";
import { AUTHOR, REPO, setDemoLoading, setIntroDismissed, setTourStep, TEST_COUNT, TOUR, useIntroDismissed, useTourStep } from "../lib/tour";

type Pair = [string, string];
const t = (p: Pair) => tr(p[0], p[1]);

/** Starts the tour at a step and goes to its page. */
export function useStartTour() {
  const navigate = useNavigate();
  const { setTicker } = useTicker();
  const qc = useQueryClient();
  return (step = 0) => {
    const s = TOUR[step];
    if (s.ticker) setTicker(s.ticker);
    setTourStep(step);
    navigate({ pathname: s.to, search: s.search ?? "" });
    if (s.demoBook) {
      setDemoLoading(true);
      portfolioApi.get()
        .then((b) => (b.positions.length ? null : portfolioApi.demo()))
        .then((r) => (r ? qc.invalidateQueries({ queryKey: ["portfolio"] }) : undefined))
        .catch(() => undefined)
        .finally(() => setDemoLoading(false));
    }
  };
}

/** Bar shown at the top of the page while the guided tour runs. `?tour` in the address starts it (link for a CV). */
export function TourBar() {
  const step = useTourStep();
  const { pathname, search } = useLocation();
  const navigate = useNavigate();
  const start = useStartTour();

  useEffect(() => {
    if (new URLSearchParams(search).has("tour")) start(0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search]);

  if (step === null) return null;
  const s = TOUR[step];
  const here = pathname.startsWith(s.to);
  const last = step === TOUR.length - 1;
  const quit = () => setTourStep(null);

  return (
    <aside className="tour-bar" aria-label={tr("Parcours guidé", "Guided tour")}>
      <div className="tour-count num">{step + 1}<span>/{TOUR.length}</span></div>
      <div className="tour-text">
        <div className="tour-title">{t(s.title)}</div>
        {here ? <p>{t(s.look)}</p> : (
          <p>
            {tr("Vous avez quitté le parcours. ", "You have left the tour. ")}
            <button className="link-button" onClick={() => start(step)}>{tr("Revenir à cette étape", "Back to this step")}</button>
          </p>
        )}
      </div>
      <div className="tour-actions">
        <button className="btn ghost icon" onClick={() => start(step - 1)} disabled={step === 0} aria-label={tr("Étape précédente", "Previous step")}>
          <ArrowLeft size={14} />
        </button>
        {last ? (
          <button className="btn primary" onClick={() => { quit(); navigate("/about"); }}>{tr("Terminer", "Finish")}</button>
        ) : (
          <button className="btn primary" onClick={() => start(step + 1)}>{tr("Suivant", "Next")} <ArrowRight size={14} /></button>
        )}
        <button className="btn ghost icon" onClick={quit} aria-label={tr("Quitter le parcours", "Leave the tour")} title={tr("Quitter le parcours", "Leave the tour")}>
          <X size={14} />
        </button>
      </div>
    </aside>
  );
}

/** List of the tour's pages; each entry starts the tour at that step. */
export function TourSteps() {
  const start = useStartTour();
  return (
    <ol className="tour-steps">
      {TOUR.map((s, i) => (
        <li key={s.to}>
          <button className="tour-step" onClick={() => start(i)}>
            <span className="tour-step-n num">{i + 1}</span>
            <span>{t(s.title)}</span>
          </button>
        </li>
      ))}
    </ol>
  );
}

export function AuthorLine() {
  return (
    <p className="intro-author">
      {tr("Conçu et développé par ", "Designed and built by ")}<strong>{AUTHOR.name}</strong>{tr(", étudiant à l'EDHEC Business School", ", student at EDHEC Business School")}
      {" · "}<a href={AUTHOR.github} target="_blank" rel="noreferrer">GitHub ↗</a>
      {AUTHOR.linkedin && <>{" · "}<a href={AUTHOR.linkedin} target="_blank" rel="noreferrer">LinkedIn ↗</a></>}
    </p>
  );
}

/** Overview: who built this, what it proves, and the way into the tour. Dismissed once, it stays out of the way. */
export function IntroBand() {
  const dismissed = useIntroDismissed();
  const step = useTourStep();
  const start = useStartTour();
  if (dismissed) return null;
  return (
    <section className="intro card" aria-labelledby="intro-title">
      <button className="intro-close btn ghost icon" onClick={() => setIntroDismissed(true)} aria-label={tr("Masquer la présentation", "Hide the introduction")}
        title={tr("Masquer la présentation", "Hide the introduction")}>
        <X size={14} />
      </button>
      <div className="intro-main">
        <h2 id="intro-title" className="intro-title">
          {tr("Une plateforme de pricing, de risque et de recherche, dont chaque chiffre est vérifié contre une référence publiée.",
            "A pricing, risk and research platform, where every number is checked against a published reference.")}
        </h2>
        <p className="intro-prose">
          {tr(`Options, volatilité, taux, crédit, portefeuille : ${TEST_COUNT} tests comparent le moteur à Hull, Haug et aux tableaux des articles qu'il reproduit. `,
            `Options, volatility, rates, credit, portfolio: ${TEST_COUNT} tests compare the engine with Hull, Haug and the tables of the papers it reproduces. `)}
          {STATIC_MODE
            ? tr("Tout tourne ici, dans votre navigateur, sur des données de marché rafraîchies toutes les heures en semaine.",
              "Everything runs here, in your browser, on market data refreshed every hour on weekdays.")
            : tr("Tout tourne sur cette machine, sur des données de marché réelles rafraîchies à la demande.",
              "Everything runs on this machine, on real market data refreshed on demand.")}
        </p>
        <AuthorLine />
        <p className="intro-links">
          <Link to="/about">{tr("Ce que couvre Argus", "What Argus covers")}</Link>
          {" · "}<Link to="/learn">{tr("Débuter : le cours sur les options", "New to options? The course")}</Link>
          {" · "}<Link to="/documentation">{tr("Méthodologie", "Methodology")}</Link>
          {" · "}<a href={REPO} target="_blank" rel="noreferrer">{tr("Code source ↗", "Source code ↗")}</a>
        </p>
      </div>
      <div className="intro-tour">
        <div className="intro-tour-head">
          <h3>{tr("Le parcours en quatre pages", "The tour, in four pages")}</h3>
          {step === null && <button className="btn primary" onClick={() => start(0)}>{tr("Commencer", "Start")} <ArrowRight size={14} /></button>}
        </div>
        <TourSteps />
      </div>
    </section>
  );
}

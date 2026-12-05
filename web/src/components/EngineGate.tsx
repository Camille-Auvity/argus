import { Check, LineChart, Loader2, TriangleAlert } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { startEngine, STATIC_MODE, subscribeEngine, type EngineState } from "../engine/bridge";
import { tr } from "../lib/i18n";
import { AUTHOR, TEST_COUNT, TOUR } from "../lib/tour";

const STEPS: [string, string][] = [
  ["Chargement de Python (WebAssembly)", "Loading Python (WebAssembly)"],
  ["Bibliothèques scientifiques : numpy, scipy, pandas", "Scientific libraries: numpy, scipy, pandas"],
  ["Serveur d'API (FastAPI)", "API server (FastAPI)"],
  ["Moteur de pricing et données de marché", "Pricing engine and market data"],
  ["Démarrage de l'application", "Starting the application"],
];

/** Static build only: shows the engine boot sequence until Python is ready in the browser. */
// one step taking longer than this: say so, and offer a retry (the boot goes on meanwhile: a slow line still gets there)
const SLOW_STEP_MS = 45_000;

export function EngineGate({ children }: { children: ReactNode }) {
  const [state, setState] = useState<EngineState | null>(null);
  const [slow, setSlow] = useState(false);
  const step = state?.status === "loading" ? state.progress.done : -1;

  useEffect(() => {
    setSlow(false);
    if (!STATIC_MODE || step < 0) return;
    const timer = setTimeout(() => setSlow(true), SLOW_STEP_MS);
    return () => clearTimeout(timer);
  }, [step]);

  useEffect(() => {
    if (!STATIC_MODE) return;
    const unsubscribe = subscribeEngine(setState);
    startEngine().catch(() => undefined);
    return unsubscribe;
  }, []);

  if (!STATIC_MODE || state?.status === "ready") return <>{children}</>;

  const done = state?.status === "loading" ? state.progress.done : 0;
  if (state?.status === "error") {
    return (
      <div className="boot">
        <div className="boot-card card">
          <Brand />
          <div className="error-box" role="alert">
            <TriangleAlert size={14} style={{ verticalAlign: -2, marginRight: 6 }} />
            {tr("Le moteur n'a pas pu démarrer :", "The engine could not start:")} {state.message}
            <div style={{ marginTop: 10 }}><button className="btn" onClick={() => window.location.reload()}>{tr("Réessayer", "Retry")}</button></div>
          </div>
        </div>
      </div>
    );
  }
  // While Python boots (10 to 30 s on a first visit), the screen says what Argus is and who built it.
  return (
    <div className="boot">
      <div className="boot-card boot-wide card">
        <div className="boot-pitch">
          <Brand />
          <h1>{tr("Pricing, risque et recherche quantitative, chaque chiffre vérifié contre une référence publiée.",
            "Pricing, risk and quantitative research, every number checked against a published reference.")}</h1>
          <p>
            {tr("Conçu et développé par ", "Designed and built by ")}<strong>{AUTHOR.name}</strong>
            {tr(", étudiant à l'EDHEC Business School. ", ", student at EDHEC Business School. ")}
            <a href={AUTHOR.github} target="_blank" rel="noreferrer">GitHub ↗</a>
            {AUTHOR.linkedin && <>{" · "}<a href={AUTHOR.linkedin} target="_blank" rel="noreferrer">LinkedIn ↗</a></>}
          </p>
          <ul className="boot-proofs">
            <li><b className="num">{TEST_COUNT}</b><span>{tr("tests automatisés contre Hull, Haug, des formules fermées et les tableaux d'articles",
              "automated tests against Hull, Haug, closed-form formulas and tables from papers")}</span></li>
            <li><b className="num">{tr("4,9 %", "4.9%")}</b><span>{tr("d'alpha annuel sur 1926-2015 : le Tableau I de Moreira et Muir (2017), reproduit sur les données de Fama et French",
              "annual alpha over 1926-2015: Table I of Moreira and Muir (2017), reproduced on the Fama-French data")}</span></li>
            <li><b className="num">1 h</b><span>{tr("entre deux rafraîchissements des marchés en semaine ; tous les calculs se font dans ce navigateur",
              "between two market refreshes on weekdays; every calculation runs in this browser")}</span></li>
          </ul>
          <p className="muted" style={{ fontSize: 13, marginBottom: 0 }}>
            {tr("Sur la page d'accueil, un parcours guidé de quatre pages : ", "On the home page, a guided tour of four pages: ")}
            {TOUR.map((s) => tr(s.short[0], s.short[1])).join(", ")}.
          </p>
        </div>
        <div className="boot-engine">
          <h2>{tr("Démarrage du moteur", "Starting the engine")}</h2>
          <p className="secondary boot-engine-why" style={{ marginTop: 0, fontSize: 13 }}>
            {tr("Python, numpy et scipy démarrent dans votre navigateur : aucun serveur, tous les prix sont calculés sur votre machine.",
              "Python, numpy and scipy start in your browser: no server, every price is computed on your machine.")}
          </p>
          <div className="boot-bar" aria-hidden><span style={{ width: `${(done / STEPS.length) * 100}%` }} /></div>
          <ol className="boot-steps">
            {STEPS.map((s, i) => (
              <li key={s[1]} className={i < done ? "done" : i === done ? "active" : ""}>
                {i < done ? <Check size={14} /> : i === done ? <Loader2 size={14} className="spin" /> : <span className="dot" />}
                {tr(s[0], s[1])}
              </li>
            ))}
          </ol>
          {slow && (
            <div className="error-box" role="status" style={{ marginBottom: 12 }}>
              {tr("Cette étape prend plus de temps que prévu : connexion lente, ou un serveur (jsDelivr, GitHub Pages) qui ne répond pas.",
                "This step is taking longer than expected: a slow connection, or a server (jsDelivr, GitHub Pages) that does not answer.")}
              <div style={{ marginTop: 8 }}><button className="btn" onClick={() => window.location.reload()}>{tr("Réessayer", "Retry")}</button></div>
            </div>
          )}
          <p className="muted" style={{ fontSize: 12, marginBottom: 0 }}>
            {tr("Première visite : environ 35 Mo à télécharger, dont 28 Mo pour Python, numpy, scipy et pandas. Les visites suivantes utilisent le cache du navigateur.",
              "First visit: about 35 MB to download, 28 MB of it for Python, numpy, scipy and pandas. Later visits use the browser cache.")}
          </p>
        </div>
      </div>
    </div>
  );
}

function Brand() {
  return (
    <div className="brand" style={{ padding: 0, marginBottom: 18 }}>
      <div className="brand-mark"><LineChart size={17} /></div>
      <div>
        <div className="brand-name">ARGUS</div>
        <div className="brand-sub">{tr("Plateforme quant de pricing et de risque", "Quant pricing and risk platform")}</div>
      </div>
    </div>
  );
}

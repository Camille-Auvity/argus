import { useSyncExternalStore } from "react";

/** Who built Argus and the facts quoted on the first screens. LINKEDIN stays empty until the exact URL is known: the
 *  link is shown only when it is set. TEST_COUNT is the size of the pytest suite (README and About quote the same). */
export const AUTHOR = {
  name: "Camille Auvity",
  github: "https://github.com/Camille-Auvity",
  linkedin: "",
};
export const REPO = "https://github.com/Camille-Auvity/argus";
export const TEST_COUNT = 388;

type Pair = [string, string];

export interface TourStep {
  to: string;
  title: Pair;
  short: Pair;                      // name in a list
  look: Pair;                       // what to look at on this page
  ticker?: string;                  // underlying to select on arrival
  demoBook?: boolean;               // load the demo book on arrival when the book is empty (first online visit)
}

/** The guided tour: four pages that show, in a few minutes, what the platform does and why its numbers hold. */
export const TOUR: TourStep[] = [
  {
    to: "/research/vol-managed",
    title: ["Un article publié, reproduit sur données réelles", "A published paper, reproduced on real data"],
    short: ["Moreira et Muir (2017)", "Moreira and Muir (2017)"],
    look: ["Choisissez « 2015 » dans Fin : le facteur marché donne un alpha de 4,9 % par an, un bêta de 0,60 et un appraisal ratio de 0,33, comme le Tableau I de Moreira et Muir (2017). Laissez « Dernier mois » pour voir si l'effet tient depuis.",
      "Pick “2015” under End: the market factor gives an alpha of 4.9% a year, a beta of 0.60 and an appraisal ratio of 0.33, as in Table I of Moreira and Muir (2017). Keep “Latest month” to see whether the effect has held since."],
  },
  {
    to: "/models/heston",
    ticker: "SPY",
    title: ["Heston calibré sur la chaîne d'options du SPY", "Heston calibrated to the SPY option chain"],
    short: ["Heston sur le SPY", "Heston on the SPY"],
    look: ["Les points sont les vols implicites du marché, la courbe le smile du modèle calibré. Lisez l'erreur en points de vol, la condition de Feller et le sens de chaque paramètre : ρ négatif fait le skew baissier.",
      "The dots are market implied vols, the line the calibrated model's smile. Read the error in vol points, the Feller condition and what each parameter means: a negative ρ makes the downside skew."],
  },
  {
    to: "/rates-fx/callable",
    title: ["Une obligation callable dans un arbre de Hull-White", "A callable bond in a Hull-White tree"],
    short: ["obligation callable en Hull-White", "callable bond in Hull-White"],
    look: ["La volatilité du modèle est calée sur les swaptions co-terminales du jour. Le graphique montre la convexité négative quand les taux baissent ; les cartes voisines donnent la frontière d'exercice et la duration effective, et l'OAS dès qu'un prix de marché est saisi.",
      "The model volatility is fitted to today's co-terminal swaptions. The chart shows the negative convexity when rates fall; the cards around it give the exercise boundary and the effective duration, and the OAS once a market price is entered."],
  },
  {
    to: "/portfolio/risques",
    demoBook: true,
    title: ["Un livre de positions, revalorisé en entier", "A book of positions, fully revalued"],
    short: ["risques du portefeuille", "portfolio risk"],
    look: ["Un livre de démonstration sur les deux marchés (options, structurés, taux, CDS) est chargé s'il est vide. Chaque case de la grille de stress reprice tout le livre (actions × volatilité). Suivent la distribution du P&L sur scénarios historiques, les chocs de taux et de spreads, et l'explication du P&L depuis la clôture.",
      "A demo book across both markets (options, structured products, rates, CDS) is loaded if the book is empty. Each cell of the stress grid reprices the whole book (equity × volatility). Then come the P&L distribution over historical scenarios, the rate and spread shocks, and the P&L explain since the close."],
  },
];

// ------------------------------------------------------------------ tour state (per tab: sessionStorage)

const KEY = "argus-tour";
const listeners = new Set<() => void>();

function read(): number | null {
  try {
    const v = sessionStorage.getItem(KEY);
    const n = v === null ? NaN : Number(v);
    return Number.isInteger(n) && n >= 0 && n < TOUR.length ? n : null;
  } catch {
    return null;
  }
}

let current = read();

export function setTourStep(step: number | null) {
  current = step !== null && step >= 0 && step < TOUR.length ? step : null;
  try {
    if (current === null) sessionStorage.removeItem(KEY);
    else sessionStorage.setItem(KEY, String(current));
  } catch {
    /* private mode: the tour still works for this page view */
  }
  listeners.forEach((l) => l());
}

export function useTourStep(): number | null {
  return useSyncExternalStore((l) => { listeners.add(l); return () => listeners.delete(l); }, () => current);
}

// ------------------------------------------------------------------ intro band (per browser: localStorage)

const INTRO_KEY = "argus-intro-dismissed:v1";
const introListeners = new Set<() => void>();

function introRead(): boolean {
  try {
    return localStorage.getItem(INTRO_KEY) === "1";
  } catch {
    return false;
  }
}

let introDismissed = introRead();

export function setIntroDismissed(v: boolean) {
  introDismissed = v;
  try {
    if (v) localStorage.setItem(INTRO_KEY, "1");
    else localStorage.removeItem(INTRO_KEY);
  } catch {
    /* ignore */
  }
  introListeners.forEach((l) => l());
}

export function useIntroDismissed(): boolean {
  return useSyncExternalStore((l) => { introListeners.add(l); return () => introListeners.delete(l); }, () => introDismissed);
}

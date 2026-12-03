import { useQuery } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { explainApi, type VanillaProvenance, type VanillaRequest } from "../api/client";
import { num, pct } from "../lib/format";
import { locale, tr } from "../lib/i18n";
import { Formula } from "./Formula";
import { Card, ErrorBox, Segmented, Skeleton } from "./ui";

/** "Where does this number come from?": inputs and their source, the calculation with today's numbers,
 *  how each method works and is set, and the checks that tie the methods together. */

type Source = "market" | "estimated" | "typed" | "contract";
const SOURCE: Record<Source, [string, string]> = {
  market: ["Marché", "Market"], estimated: ["Estimé", "Estimated"], typed: ["Saisi", "Typed"], contract: ["Contrat", "Contract"],
};
const close = (a: number, b: number | null | undefined, rel = 1e-6) => b != null && Math.abs(a - b) <= rel * Math.max(Math.abs(b), 1e-12);
const day = (iso?: string | null) => (iso ? new Date(`${iso.slice(0, 10)}T12:00:00Z`).toLocaleDateString(locale(), { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }) : "—");
const DOC = {
  bs: ["5-modele-de-black-scholes-merton", "5-black-scholes-merton-model"],
  tree: ["6-arbre-binomial-de-cox-ross-rubinstein", "6-cox-ross-rubinstein-binomial-tree"],
  mc: ["7-monte-carlo", "7-monte-carlo"],
  vol: ["22-2-volatilite-realisee", "22-2-realised-volatility"],
  curves: ["3-courbes-de-taux", "3-rate-curves"],
} as const;
const docLink = (k: keyof typeof DOC, label: ReactNode) => <Link to={`/documentation#${tr(DOC[k][0], DOC[k][1])}`}>{label}</Link>;

function Badge({ s }: { s: Source }) {
  return <span className={`badge source-${s}`}>{tr(...SOURCE[s])}</span>;
}

interface Row { label: string; value: string; source: Source; detail: ReactNode }

export function VanillaProvenance({ req, ticker, ccy }: { req: VanillaRequest; ticker: string; ccy: string }) {
  const [tab, setTab] = useState<"inputs" | "calc" | "methods" | "checks">("inputs");
  const body = { ...req, ticker };          // req is already debounced by the page
  const { data, error, isFetching } = useQuery({ queryKey: ["vanilla-provenance", body], queryFn: () => explainApi.vanillaProvenance(body), retry: false });
  return (
    <Card title={tr("D'où viennent ces chiffres ?", "Where do these numbers come from?")} actions={
      <div className="card-controls">
        <Segmented value={tab} onChange={setTab} options={[
          { value: "inputs", label: tr("Paramètres", "Inputs") }, { value: "calc", label: tr("Calcul", "Calculation") },
          { value: "methods", label: tr("Méthodes", "Methods") }, { value: "checks", label: tr("Contrôles", "Checks") }]} />
      </div>
    } flush>
      {error ? <div className="card-body"><ErrorBox error={error} /></div> : !data ? <div className="card-body"><Skeleton height={220} /></div> : (
        <div className={isFetching ? "busy" : ""}>
          {tab === "inputs" && <Inputs d={data} ccy={ccy} />}
          {tab === "calc" && <Calculation d={data} />}
          {tab === "methods" && <Methods d={data} />}
          {tab === "checks" && <Checks d={data} />}
        </div>
      )}
    </Card>
  );
}

// ----------------------------------------------------------------------------- inputs

function Inputs({ d, ccy }: { d: VanillaProvenance; ccy: string }) {
  const i = d.inputs, m = i.market, r = i.rate;
  const days = Math.round(i.T * 365);
  const rows: Row[] = [
    close(i.spot, m.spot)
      ? { label: "Spot", value: `${num(i.spot, 2)} ${ccy}`, source: "market", detail: tr(`Dernier cours en base (Yahoo Finance) du ${day(m.spot_date)}.`, `Last price stored (Yahoo Finance), ${day(m.spot_date)}.`) }
      : { label: "Spot", value: `${num(i.spot, 2)} ${ccy}`, source: "typed", detail: m.spot != null ? tr(`Dernier cours en base : ${num(m.spot, 2)} (${day(m.spot_date)}).`, `Last price stored: ${num(m.spot, 2)} (${day(m.spot_date)}).`) : "" },
    close(i.vol, m.vol, 1e-4)
      ? { label: tr("Volatilité", "Volatility"), value: pct(i.vol, 2), source: "estimated", detail: <>{tr(`Vol réalisée : √252 × écart-type des ${m.vol_returns} derniers rendements quotidiens ln(Sₜ/Sₜ₋₁), du ${day(m.vol_from)} au ${day(m.spot_date)}. C'est la vol passée, pas la vol implicite des options : le prix n'est donc pas un prix de marché.`, `Realised vol: √252 × standard deviation of the last ${m.vol_returns} daily returns ln(Sₜ/Sₜ₋₁), from ${day(m.vol_from)} to ${day(m.spot_date)}. It is past vol, not the options' implied vol: the price is therefore not a market price.`)} {docLink("vol", tr("Formule →", "Formula →"))}</> }
      : { label: tr("Volatilité", "Volatility"), value: pct(i.vol, 2), source: "typed", detail: m.vol != null ? tr(`Vol réalisée sur 1 an : ${pct(m.vol, 2)}.`, `1-year realised vol: ${pct(m.vol, 2)}.`) : "" },
    close(i.dividend_yield, m.dividend_yield, 1e-9) || (m.dividend_yield === undefined && i.dividend_yield === 0)
      ? { label: tr("Dividende", "Dividend"), value: pct(i.dividend_yield, 3), source: "market", detail: tr(`Rendement du dividende sur 12 mois glissants (Yahoo Finance), mis à jour le ${day(m.dividend_updated)}. Traité comme un taux continu q versé tout au long de l'année.`, `Trailing 12-month dividend yield (Yahoo Finance), updated ${day(m.dividend_updated)}. Treated as a continuous rate q paid throughout the year.`) }
      : { label: tr("Dividende", "Dividend"), value: pct(i.dividend_yield, 3), source: "typed", detail: m.dividend_yield != null ? tr(`Valeur en base : ${pct(m.dividend_yield, 3)}.`, `Stored value: ${pct(m.dividend_yield, 3)}.`) : "" },
    r.mode === "curve"
      ? { label: tr("Taux sans risque", "Risk-free rate"), value: pct(r.zero, 3), source: "market", detail: <>{tr(
          `Courbe ${r.currency} ${r.source} du ${day(r.asof)}${r.quote_type === "par" ? ", taux au pair bootstrappés" : ", taux zéro"}. Taux zéro continu lu à ${days} jours : r = −ln P(0,T)/T, avec P(0,T) = ${num(r.discount, 6)}.${r.pillars && i.T < r.pillars[0] ? " L'échéance est avant le premier pilier : le taux est prolongé à plat." : ""}`,
          `${r.currency} ${r.source} curve of ${day(r.asof)}${r.quote_type === "par" ? ", par yields bootstrapped" : ", zero rates"}. Continuous zero rate read at ${days} days: r = −ln P(0,T)/T, with P(0,T) = ${num(r.discount, 6)}.${r.pillars && i.T < r.pillars[0] ? " The expiry is before the first pillar: the rate is extended flat." : ""}`)} {docLink("curves", tr("Courbes →", "Curves →"))}</> }
      : { label: tr("Taux sans risque", "Risk-free rate"), value: pct(r.zero, 3), source: "typed", detail: tr("Taux constant, composition continue.", "Constant rate, continuously compounded.") },
    { label: "Strike", value: `${num(i.strike, 2)} ${ccy}`, source: "contract", detail: tr(`${num((i.strike / i.spot) * 100, 1)} % du spot.`, `${num((i.strike / i.spot) * 100, 1)}% of spot.`) },
    { label: tr("Maturité", "Maturity"), value: tr(`${days} j`, `${days} d`), source: "contract", detail: tr(`T = ${days}/365 = ${num(i.T, 4)} an (ACT/365F : jours calendaires, sans calendrier de jours fériés).`, `T = ${days}/365 = ${num(i.T, 4)} y (ACT/365F: calendar days, no holiday calendar).`) },
  ];
  return (
    <>
      <div className="table-wrap">
        <table className="data provenance">
          <thead><tr><th>{tr("Paramètre", "Input")}</th><th>{tr("Valeur", "Value")}</th><th>{tr("Origine", "Source")}</th><th className="note">{tr("D'où il vient", "Where it comes from")}</th></tr></thead>
          <tbody>{rows.map((x) => <tr key={x.label}><td className="strong">{x.label}</td><td className="strong">{x.value}</td><td><Badge s={x.source} /></td><td className="note">{x.detail}</td></tr>)}</tbody>
        </table>
      </div>
      <p className="muted chart-note provenance-foot">{tr(
        "Marché : lu tel quel dans la base. Estimé : calculé à partir de données de marché. Saisi : modifié à la main dans le formulaire. Contrat : terme de l'option. Les valeurs par défaut sont celles du sous-jacent choisi en haut de page.",
        "Market: read as is from the database. Estimated: computed from market data. Typed: changed by hand in the form. Contract: term of the option. Defaults are those of the underlying selected at the top of the page.")}</p>
    </>
  );
}

// ----------------------------------------------------------------------------- calculation

const STEP_LABELS: [string, string][] = [
  ["Taux zéro à l'échéance", "Zero rate at expiry"], ["Forward", "Forward"], ["d₁", "d₁"], ["d₂", "d₂"], ["N(d₁)", "N(d₁)"], ["N(d₂)", "N(d₂)"],
  ["Terme sous-jacent", "Underlying term"], ["Terme strike", "Strike term"], ["Prix", "Price"],
];

function Calculation({ d }: { d: VanillaProvenance }) {
  const b = d.black_scholes, i = d.inputs, g = b.greeks;
  const call = i.option_type === "call";
  const phi = call ? "" : "−";
  const greeks: [string, string, string, number, number][] = [
    ["Delta", call ? "e^{−qT}·N(d₁)" : "−e^{−qT}·N(−d₁)", tr("variation du prix pour +1 sur le spot", "price change for +1 on the spot"), g.delta, 4],
    ["Gamma", "e^{−qT}·n(d₁) / (S·σ·√T)", tr("variation du delta pour +1 sur le spot", "delta change for +1 on the spot"), g.gamma, 5],
    [tr("Vega (1 %)", "Vega (1%)"), "S·e^{−qT}·n(d₁)·√T / 100", tr(`pour +1 point de vol ; n(d₁) = ${num(b.n_d1, 4)}`, `for +1 vol point; n(d₁) = ${num(b.n_d1, 4)}`), g.vega, 4],
    [tr("Theta (1 jour)", "Theta (1 day)"), "Θ / 365", tr("un jour de moins, marché inchangé ; Θ en section 5.3", "one day less, market unchanged; Θ in section 5.3"), g.theta, 4],
    [tr("Rho (1 %)", "Rho (1%)"), `${phi}K·T·e^{−rT}·N(${phi}d₂) / 100`, tr("pour +1 point de taux", "for +1 rate point"), g.rho, 4],
  ];
  return (
    <>
      <div className="card-body provenance-lead">
        {b.european_only
          ? tr("Une option américaine n'a pas de formule fermée : le prix affiché en tête vient de l'arbre. Le calcul ci-dessous est celui de l'option européenne de mêmes termes, qui en est une borne inférieure (voir Contrôles).",
            "An American option has no closed form: the headline price comes from the tree. The calculation below is that of the European option with the same terms, a lower bound for it (see Checks).")
          : tr("Le prix en tête vient de la formule de Black-Scholes, refaite ici avec les nombres du moment. Les deux autres méthodes du tableau la recalculent par une autre voie.",
            "The headline price comes from the Black-Scholes formula, redone here with today's numbers. The two other methods of the table recompute it another way.")}{" "}
        {docLink("bs", tr("Section 5 de la méthodologie →", "Methodology section 5 →"))}
      </div>
      <div className="table-wrap">
        <table className="data steps-table">
          <thead><tr><th>{tr("Étape", "Step")}</th><th style={{ textAlign: "left" }}>{tr("Formule", "Formula")}</th><th>{tr("Valeur", "Value")}</th></tr></thead>
          <tbody>
            {b.steps.map((s, k) => (
              <tr key={k} className={k === b.steps.length - 1 ? "result" : ""}>
                <td><span className="step-index">{k + 1}</span>{STEP_LABELS[k] ? tr(...STEP_LABELS[k]) : s.label}</td>
                <td className="formula"><Formula text={s.formula} /></td>
                <td className="strong">{num(s.value, Math.abs(s.value) >= 1000 ? 0 : 4)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="table-wrap">
        <table className="data steps-table">
          <thead><tr><th>{tr("Grecque", "Greek")}</th><th style={{ textAlign: "left" }}>{tr("Formule", "Formula")}</th><th>{tr("Valeur", "Value")}</th><th style={{ textAlign: "left" }}>{tr("Lecture", "Meaning")}</th></tr></thead>
          <tbody>{greeks.map(([l, f, n, v, dg]) => (
            <tr key={l}><td className="strong">{l}</td><td className="formula"><Formula text={f} /></td><td className="strong">{num(v, dg)}</td><td className="note">{n}</td></tr>
          ))}</tbody>
        </table>
      </div>
      <p className="muted chart-note provenance-foot">{tr(
        "Hypothèses : le sous-jacent suit un mouvement brownien géométrique, la vol et le taux sont connus et fixes jusqu'à l'échéance, le dividende est versé en continu, sans coût de transaction. Le marché réel a un smile de volatilité : ce prix est celui d'un modèle, pas une cotation.",
        "Assumptions: the underlying follows a geometric Brownian motion, vol and rate are known and fixed until expiry, the dividend is paid continuously, no transaction costs. The real market has a volatility smile: this is a model price, not a quote.")}</p>
    </>
  );
}

// ----------------------------------------------------------------------------- methods

function Methods({ d }: { d: VanillaProvenance }) {
  const t = d.tree, mc = d.monte_carlo, bp = d.bumps, american = d.inputs.exercise === "american";
  const bumps = tr(`Différences finies : spot ±${num(bp.spot_rel * 100, 0)} %, vol ±${num(bp.vol_abs * 100, 0)} point, taux ±${num(bp.rate_abs * 1e4, 0)} bp, ${bp.days} jour.`,
    `Finite differences: spot ±${num(bp.spot_rel * 100, 0)}%, vol ±${num(bp.vol_abs * 100, 0)} point, rate ±${num(bp.rate_abs * 1e4, 0)} bp, ${bp.days} day.`);
  const rows: { name: string; price: number; how: ReactNode; settings: ReactNode; greeks: ReactNode; why: ReactNode; link: ReactNode }[] = [];
  if (!american) rows.push({
    name: "Black-Scholes", price: d.black_scholes.price,
    how: tr("Formule fermée (onglet Calcul).", "Closed form (Calculation tab)."), settings: "—",
    greeks: tr("Formules exactes.", "Exact formulas."),
    why: tr("Exacte dans le modèle et instantanée : c'est la référence. Ne sait pas traiter l'exercice anticipé.", "Exact within the model and instant: it is the reference. Cannot handle early exercise."),
    link: docLink("bs", "§5"),
  });
  rows.push({
    name: tr("Arbre binomial (CRR)", "Binomial tree (CRR)"), price: t.price,
    how: tr("Le temps est coupé en N pas ; à chaque pas le cours monte (×u) ou baisse (×d). On part des payoffs à l'échéance et on remonte en actualisant l'espérance risque-neutre" + (american ? ", en exerçant dès que c'est plus rentable." : "."),
      "Time is cut into N steps; at each step the price goes up (×u) or down (×d). Starting from the payoffs at expiry, the risk-neutral expectation is discounted back" + (american ? ", exercising whenever it pays more." : ".")),
    settings: <>N = {t.steps}, Δt = {num(t.dt * 365, 2)} {tr("j", "d")}<br />u = e^σ√Δt = {num(t.u, 5)}, d = 1/u<br />p = {num(t.p, 4)} {tr("(1er pas)", "(1st step)")}</>,
    greeks: bumps,
    why: american ? tr("Méthode de référence ici : elle gère l'exercice anticipé exactement à chaque nœud. Erreur d'ordre 1/N.", "Reference method here: it handles early exercise exactly at each node. Error of order 1/N.")
      : tr("Converge vers Black-Scholes en 1/N ; utile surtout pour l'américaine.", "Converges to Black-Scholes in 1/N; mostly useful for the American."),
    link: docLink("tree", "§6"),
  });
  rows.push({
    name: american ? "Monte Carlo (Longstaff-Schwartz)" : "Monte Carlo", price: mc.price,
    how: american ? tr("Trajectoires simulées ; à chaque date, une régression sur les trajectoires dans la monnaie estime la valeur de continuer, et on exerce si le payoff la dépasse.", "Simulated paths; at each date, a regression on in-the-money paths estimates the value of continuing, and exercise happens if the payoff exceeds it.")
      : tr("On simule S_T exactement, on moyenne les payoffs actualisés.", "S_T is simulated exactly and the discounted payoffs are averaged."),
    settings: <>{num(mc.paths, 0)} {tr("trajectoires antithétiques (Z, −Z), graine", "antithetic paths (Z, −Z), seed")} {mc.seed}{mc.lsm_steps ? <><br />{tr(`${mc.lsm_steps} dates d'exercice, polynôme de degré ${mc.lsm_degree}`, `${mc.lsm_steps} exercise dates, degree-${mc.lsm_degree} polynomial`)}</> : null}<br />{tr("Erreur type", "Standard error")} ± {num(mc.std_error, 4)}</>,
    greeks: <>{bumps} {tr("Mêmes nombres aléatoires à chaque calcul, sinon le bruit dominerait.", "Same random numbers on every repricing, otherwise noise would dominate.")}</>,
    why: tr("Généralise à tout payoff ; ici, elle sert de contrôle indépendant. Erreur en 1/√M : 4 fois plus de trajectoires pour diviser l'erreur par 2.", "Works for any payoff; here it serves as an independent check. Error in 1/√M: 4 times more paths to halve the error."),
    link: docLink("mc", "§7"),
  });
  return (
    <div className="provenance-methods">
      {rows.map((x) => (
        <section key={x.name}>
          <header><span className="strong">{x.name}</span><span className="strong num">{num(x.price, 4)}</span></header>
          <dl>
            <dt>{tr("Comment", "How")}</dt><dd>{x.how}</dd>
            <dt>{tr("Réglages", "Settings")}</dt><dd className="mono">{x.settings}</dd>
            <dt>{tr("Grecques", "Greeks")}</dt><dd>{x.greeks}</dd>
            <dt>{tr("Pourquoi, et limites", "Why, and limits")}</dt><dd>{x.why} {x.link}</dd>
          </dl>
        </section>
      ))}
    </div>
  );
}

// ----------------------------------------------------------------------------- checks

function Checks({ d }: { d: VanillaProvenance }) {
  const p = d.checks.parity, bs = d.black_scholes.price, t = d.tree, mc = d.monte_carlo;
  const american = d.inputs.exercise === "american";
  const z = (mc.price - bs) / (mc.std_error || 1);
  const rows: { what: string; formula: ReactNode; values: string; ok: boolean; note: string }[] = [
    { what: tr("Parité call-put", "Put-call parity"), formula: <Formula text="C − P = S·e^{−qT} − K·e^{−rT}" />,
      values: `${num(p.call - p.put, 4)} = ${num(p.forward_value, 4)}`, ok: Math.abs(p.call - p.put - p.forward_value) < 1e-8,
      note: tr("Vraie sans aucun modèle : vérifie les entrées (taux, dividende, actualisation).", "Holds without any model: checks the inputs (rate, dividend, discounting).") },
  ];
  if (!american) {
    rows.push({ what: tr("Arbre contre formule", "Tree against formula"), formula: tr(`écart avec ${t.steps} pas`, `gap with ${t.steps} steps`), values: `${num(t.price - bs, 4)} (${num(((t.price - bs) / bs) * 100, 3)} %)`,
      ok: Math.abs(t.price - bs) < 0.005 * Math.max(bs, 1e-9) + 1e-4, note: tr("Doit tendre vers 0 quand N augmente (erreur en 1/N, oscillante).", "Must go to 0 as N grows (error in 1/N, oscillating).") });
    rows.push({ what: tr("Monte Carlo contre formule", "Monte Carlo against formula"), formula: tr("écart / erreur type", "gap / standard error"), values: `${num(mc.price - bs, 4)} = ${num(z, 2)} × ${num(mc.std_error, 4)}`,
      ok: Math.abs(z) < 3, note: tr("Un écart de moins de 2 à 3 erreurs types est du bruit statistique.", "A gap below 2 to 3 standard errors is statistical noise.") });
  } else {
    rows.push({ what: tr("Américaine ≥ européenne", "American ≥ European"), formula: tr("prix de l'arbre − Black-Scholes", "tree price − Black-Scholes"), values: num(t.price - bs, 4),
      ok: t.price >= bs - 1e-6, note: tr("C'est la prime d'exercice anticipé. Elle est nulle pour un call sans dividende.", "This is the early-exercise premium. It is zero for a call without dividends.") });
    rows.push({ what: tr("Américaine ≥ valeur intrinsèque", "American ≥ intrinsic value"), formula: tr("on peut exercer tout de suite", "one can exercise at once"), values: `${num(t.price, 4)} ≥ ${num(d.checks.intrinsic, 4)}`,
      ok: t.price >= d.checks.intrinsic - 1e-6, note: "" });
    rows.push({ what: tr("Longstaff-Schwartz contre arbre", "Longstaff-Schwartz against tree"), formula: tr("écart / erreur type", "gap / standard error"), values: `${num(mc.price - t.price, 4)} = ${num((mc.price - t.price) / (mc.std_error || 1), 2)} × ${num(mc.std_error, 4)}`,
      ok: Math.abs(mc.price - t.price) < 3 * mc.std_error + 0.01 * t.price, note: tr("La régression sur 50 dates sous-estime un peu la valeur : biais bas attendu.", "The regression on 50 dates slightly underestimates the value: a low bias is expected.") });
  }
  return (
    <div className="table-wrap">
      <table className="data provenance">
        <thead><tr><th>{tr("Contrôle", "Check")}</th><th className="note">{tr("Formule", "Formula")}</th><th>{tr("Valeurs", "Values")}</th><th>{tr("Résultat", "Result")}</th><th className="note">{tr("Ce que ça vérifie", "What it checks")}</th></tr></thead>
        <tbody>{rows.map((x) => (
          <tr key={x.what}><td className="strong">{x.what}</td><td className="note mono">{x.formula}</td><td>{x.values}</td>
            <td><span className={`badge ${x.ok ? "check-ok" : "check-ko"}`}>{x.ok ? "OK" : tr("À vérifier", "Look into it")}</span></td><td className="note">{x.note}</td></tr>
        ))}</tbody>
      </table>
    </div>
  );
}

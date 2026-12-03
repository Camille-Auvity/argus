import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { learnApi, type LearnContract, type OnePeriodRequest } from "../api/client";
import { EChart } from "../components/EChart";
import { Tex } from "../components/Tex";
import { Card, ErrorBox, NumberField, Segmented, Skeleton, Stat } from "../components/ui";
import { num, pct, signed } from "../lib/format";
import { useDebounced } from "../lib/hooks";
import { locale, tr } from "../lib/i18n";
import type { ChartPalette } from "../lib/theme";

/** Course page: options step by step, for a reader who starts from zero. Every number comes from the engine, on one
 *  real listed contract (an at-the-money SPY call about three months out) that the four lessons follow. */

type Pair = [string, string];
const t = (p: Pair) => tr(p[0], p[1]);

export const LEARN_PAGES: { path: string; label: Pair; short: Pair }[] = [
  { path: "option", label: ["1. Une option, c'est quoi ?", "1. What is an option?"], short: ["Une option, c'est quoi ?", "What is an option?"] },
  { path: "arbre", label: ["2. Le prix sans arbitrage", "2. The no-arbitrage price"], short: ["Le prix sans arbitrage", "The no-arbitrage price"] },
  { path: "black-scholes", label: ["3. De l'arbre à Black-Scholes", "3. From the tree to Black-Scholes"], short: ["De l'arbre à Black-Scholes", "From the tree to Black-Scholes"] },
  { path: "volatilite-implicite", label: ["4. La volatilité implicite", "4. Implied volatility"], short: ["La volatilité implicite", "Implied volatility"] },
];

export default function Learn() {
  const nav = useRef<HTMLElement>(null);
  const { pathname } = useLocation();
  useEffect(() => {
    const bar = nav.current, link = bar?.querySelector<HTMLElement>("a.on");
    if (bar && link) bar.scrollLeft = Math.max(0, link.offsetLeft - bar.offsetLeft - (bar.clientWidth - link.offsetWidth) / 2);
  }, [pathname]);
  return (
    <div className="learn">
      <div className="page-head">
        <div>
          <h1 className="page-title">{tr("Cours : les options pas à pas", "Course: options step by step")}</h1>
          <div className="page-sub">
            {tr("Quatre leçons pour qui part de zéro. Chaque calcul est fait sous vos yeux, sur un vrai contrat coté aujourd'hui, et chaque chiffre vient du moteur d'Argus.",
              "Four lessons for readers starting from zero. Every calculation is done in front of you, on a real contract quoted today, and every number comes from the Argus engine.")}
          </div>
        </div>
      </div>
      <nav ref={nav} className="tabs subnav" aria-label={tr("Leçons", "Lessons")}>
        {LEARN_PAGES.map((m) => (
          <NavLink key={m.path} to={`/learn/${m.path}`} className={({ isActive }) => (isActive ? "on" : "")}>{t(m.label)}</NavLink>
        ))}
      </nav>
      <Outlet />
    </div>
  );
}

// ----------------------------------------------------------------------------- shared pieces

function Section({ title, children }: { title: ReactNode; children: ReactNode }) {
  return (
    <section className="lesson-section">
      <h2>{title}</h2>
      {children}
    </section>
  );
}

function P({ children }: { children: ReactNode }) {
  return <p className="lesson-prose">{children}</p>;
}

const fmtDate = (iso: string) => new Date(`${iso}T12:00:00Z`).toLocaleDateString(locale(), { day: "numeric", month: "long", year: "numeric" });
/** A number inside a KaTeX formula: braces around the French decimal comma keep it from being spaced as punctuation. */
const tx = (x: number | null | undefined, d = 4) => (x == null ? "" : num(x, d).replace(/,/g, "{,}").replace(/\u202f|\u00a0/g, "\\,"));
const usd = (x: number | null | undefined, d = 2) => (x == null ? "—" : tr(`${num(x, d)} $`, `$${num(x, d)}`));

/** The real contract the lessons follow, said in words. */
function ContractNote({ c }: { c: LearnContract }) {
  return (
    <div className="lesson-contract">
      <div className="lesson-contract-label">{tr("Le contrat suivi dans les quatre leçons", "The contract followed through the four lessons")}</div>
      <p>
        {tr(`Un call sur le ${c.ticker} (un fonds qui réplique le S&P 500), de strike ${usd(c.strike, 0)}, qui expire le ${fmtDate(c.expiry)}, dans ${c.days} jours. `,
          `A call on the ${c.ticker} (a fund tracking the S&P 500), struck at ${usd(c.strike, 0)}, expiring on ${fmtDate(c.expiry)}, in ${c.days} days. `)}
        {tr(`Le ${c.ticker} cote ${usd(c.spot)} ; le call se traite entre ${usd(c.call.bid)} et ${usd(c.call.ask)}, soit ${usd(c.call.mid)} au milieu.`,
          `The ${c.ticker} trades at ${usd(c.spot)}; the call trades between ${usd(c.call.bid)} and ${usd(c.call.ask)}, ${usd(c.call.mid)} in the middle.`)}
      </p>
      <p className="muted lesson-asof">
        {tr("Chaîne d'options Yahoo Finance du ", "Yahoo Finance option chain of ")}
        {new Date(c.asof).toLocaleString(locale(), { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" })}
      </p>
    </div>
  );
}

function LessonFooter({ index, further }: { index: number; further: { to: string; label: Pair }[] }) {
  const prev = LEARN_PAGES[index - 1], next = LEARN_PAGES[index + 1];
  return (
    <footer className="lesson-footer">
      <div className="lesson-further">
        <span className="muted">{tr("Pour aller plus loin : ", "To go further: ")}</span>
        {further.map((f, i) => <span key={f.to}>{i > 0 && " · "}<Link to={f.to}>{t(f.label)}</Link></span>)}
      </div>
      <div className="lesson-pager">
        {prev ? <Link className="btn" to={`/learn/${prev.path}`}>← {t(prev.short)}</Link> : <span />}
        {next ? <Link className="btn primary" to={`/learn/${next.path}`}>{tr("Leçon suivante : ", "Next lesson: ")}{t(next.short)} →</Link>
          : <Link className="btn primary" to="/options">{tr("Passer au pricer d'options →", "On to the option pricer →")}</Link>}
      </div>
    </footer>
  );
}

/** A calculation laid out as numbered steps: what we compute, the formula, the number. */
function Steps({ rows }: { rows: { what: ReactNode; formula?: string; value: ReactNode; strong?: boolean }[] }) {
  return (
    <ol className="lesson-steps">
      {rows.map((r, i) => (
        <li key={i} className={r.strong ? "strong" : ""}>
          <span className="lesson-step-what">{r.what}</span>
          <span className="lesson-step-formula">{r.formula ? <Tex>{r.formula}</Tex> : null}</span>
          <span className="lesson-step-value num">{r.value}</span>
        </li>
      ))}
    </ol>
  );
}

// ----------------------------------------------------------------------------- lesson 1: payoff and premium

export function OptionLesson() {
  const { data, error } = useQuery({ queryKey: ["learn", "payoff"], queryFn: () => learnApi.payoff() });
  const [side, setSide] = useState<"call" | "put">("call");
  const c = data?.contract;

  const option = useCallback((p: ChartPalette) => {
    if (!data) return {};
    const payoff = side === "call" ? data.call_payoff : data.put_payoff ?? [];
    const profit = side === "call" ? data.call_profit : data.put_profit ?? [];
    const be = side === "call" ? data.call_breakeven : data.put_breakeven;
    return {
      legend: { top: 0 },
      grid: { top: 36, left: 56, right: 16, bottom: 44 },
      tooltip: { trigger: "axis", valueFormatter: (v: number) => num(v, 2) },
      xAxis: { type: "value", name: tr(`cours du ${data.contract.ticker} à l'échéance`, `${data.contract.ticker} price at expiry`), nameLocation: "middle", nameGap: 28,
        min: "dataMin", max: "dataMax", axisLabel: { formatter: (v: number) => num(v, 0) } },
      yAxis: { type: "value", name: "$" },
      series: [
        { type: "line", name: tr("Ce que l'option paie (payoff)", "What the option pays (payoff)"), showSymbol: false, color: p.series[0], lineStyle: { width: 2.5 },
          data: data.spots.map((s, i) => [s, payoff[i]]),
          markLine: { symbol: "none", silent: true, lineStyle: { color: p.muted, type: "dashed" }, label: { color: p.muted, formatter: "{b}" },
            data: [{ name: "K", xAxis: data.contract.strike, label: { position: "insideEndTop" } },
              ...(be != null ? [{ name: tr("point mort", "break-even"), xAxis: be, label: { position: "insideEndBottom" } }] : [])] } },
        { type: "line", name: tr("Gain net de la prime", "Profit after the premium"), showSymbol: false, color: p.series[1], lineStyle: { width: 2, type: "dashed" },
          data: data.spots.map((s, i) => [s, profit[i]]),
          markLine: { symbol: "none", silent: true, lineStyle: { color: p.grid }, label: { show: false }, data: [{ yAxis: 0 }] } },
      ],
    };
  }, [data, side]);

  return (
    <article className="lesson">
      <ErrorBox error={error} />
      {c ? <ContractNote c={c} /> : <Skeleton height={90} />}

      <Section title={tr("L'idée", "The idea")}>
        <P>{tr(
          "Une option d'achat (un call) donne le droit, sans l'obligation, d'acheter un actif à un prix fixé d'avance, le strike K, à une date fixée, l'échéance. Si à l'échéance le cours S est au-dessus de K, on exerce : on achète à K ce qui vaut S, et on gagne S − K. Sinon on n'exerce pas, et l'option ne paie rien. Une option de vente (un put) est le miroir : elle paie K − S quand le cours finit sous le strike.",
          "A call option gives the right, but not the obligation, to buy an asset at a price fixed in advance, the strike K, on a fixed date, the expiry. If at expiry the price S is above K, we exercise: we buy at K what is worth S, and gain S − K. Otherwise we do not exercise, and the option pays nothing. A put is the mirror image: it pays K − S when the price ends below the strike.")}</P>
        <Tex block>{String.raw`C_T = \max(S_T - K,\ 0) \qquad\qquad P_T = \max(K - S_T,\ 0)`}</Tex>
        <P>{tr(
          "Ce droit a une valeur : l'acheteur paie aujourd'hui une prime au vendeur. C'est toute l'asymétrie de l'option : l'acheteur ne peut pas perdre plus que la prime, alors que son gain grandit avec le cours. Toute la suite du cours cherche à répondre à une question : combien vaut cette prime ?",
          "This right has a value: the buyer pays a premium to the seller today. That is the whole asymmetry of the option: the buyer cannot lose more than the premium, while the gain grows with the price. The rest of the course answers one question: how much is that premium worth?")}</P>
      </Section>

      <Section title={tr("Le calcul, sur le vrai contrat", "The calculation, on the real contract")}>
        <P>{c && tr(
          `On achète le call au prix du milieu, ${usd(c.call.mid)}. Voici ce qu'il rapporte à l'échéance si le ${c.ticker} baisse de 10 %, ne bouge pas, ou monte de 10 % :`,
          `We buy the call at the mid price, ${usd(c.call.mid)}. Here is what it returns at expiry if the ${c.ticker} falls 10%, stays put, or rises 10%:`)}</P>
        {data ? (
          <div className="table-wrap">
            <table className="data">
              <thead><tr><th>{tr("Scénario", "Scenario")}</th><th>{tr("Cours à l'échéance", "Price at expiry")}</th><th>{tr("Payoff", "Payoff")}</th><th>{tr("Gain net de la prime", "Profit after premium")}</th></tr></thead>
              <tbody>
                {data.scenarios.map((s) => (
                  <tr key={s.move}>
                    <td>{s.move === 0 ? tr("inchangé", "unchanged") : signed(s.move, 0, true)}</td>
                    <td>{usd(s.spot)}</td>
                    <td><Tex>{String.raw`\max(${tx(s.spot, 2)} - ${tx(data.contract.strike, 0)},\ 0)`}</Tex> = {num(s.call_payoff, 2)}</td>
                    <td className="strong">{signed(s.call_profit, 2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <Skeleton height={120} />}
        {c && data && <P>{tr(
          `Le point mort est à K + prime = ${num(c.strike, 0)} + ${num(c.call.mid, 2)} = ${usd(data.call_breakeven)} : il faut que le ${c.ticker} monte de ${pct(data.call_breakeven / c.spot - 1, 1)} pour que l'achat du call soit gagnant. S'il ne bouge pas, on perd toute la prime.`,
          `The break-even is at K + premium = ${num(c.strike, 0)} + ${num(c.call.mid, 2)} = ${usd(data.call_breakeven)}: the ${c.ticker} has to rise ${pct(data.call_breakeven / c.spot - 1, 1)} for buying the call to pay off. If it does not move, the whole premium is lost.`)}</P>}
      </Section>

      <Section title={tr("À vous", "Your turn")}>
        <P>{tr("Survolez la courbe pour lire le payoff et le gain à chaque cours final. Passez au put : il protège contre la baisse, ce qui en fait une assurance.",
          "Hover over the curve to read the payoff and the profit at each final price. Switch to the put: it protects against a fall, which makes it an insurance.")}</P>
        <div className="lesson-controls">
          <Segmented value={side} onChange={setSide} options={[{ value: "call", label: "Call" }, { value: "put", label: "Put" }]} />
          {data && side === "put" && c?.put && <span className="muted">{tr(`Put de même strike : ${usd(c.put.mid)}, point mort à ${usd(data.put_breakeven)}`, `Put with the same strike: ${usd(c.put.mid)}, break-even at ${usd(data.put_breakeven)}`)}</span>}
        </div>
        <Card>{data ? <EChart option={option} height={320} ariaLabel={tr("Payoff et gain de l'option à l'échéance", "Option payoff and profit at expiry")} /> : <Skeleton height={320} />}</Card>
      </Section>

      <LessonFooter index={0} further={[{ to: "/options", label: ["Le pricer d'options vanille", "The vanilla option pricer"] }]} />
    </article>
  );
}

// ----------------------------------------------------------------------------- lesson 2: one-period tree

export function TreeLesson() {
  const [req, setReq] = useState<OnePeriodRequest>({ S0: 100, u: 1.2, d: 0.8, R: 1.05, K: 100, option_type: "call", p: 0.5 });
  const set = (patch: Partial<OnePeriodRequest>) => setReq((r) => ({ ...r, ...patch }));
  const debounced = useDebounced(req, 200);
  const { data, error, isFetching } = useQuery({ queryKey: ["learn", "one-period", debounced], queryFn: () => learnApi.onePeriod(debounced), placeholderData: keepPreviousData });

  const option = useCallback((p: ChartPalette) => {
    if (!data) return {};
    return {
      legend: { top: 0 },
      grid: { top: 36, left: 52, right: 16, bottom: 44 },
      tooltip: { trigger: "axis", valueFormatter: (v: number) => num(v, 3) },
      xAxis: { type: "value", min: 0, max: 1, name: tr("probabilité réelle de hausse p", "real probability of a rise p"), nameLocation: "middle", nameGap: 28 },
      yAxis: { type: "value", scale: true },
      series: [
        { type: "line", name: tr("Espérance actualisée sous p", "Discounted expectation under p"), showSymbol: false, color: p.series[1], lineStyle: { width: 2, type: "dashed" },
          data: data.naive_curve.map((x) => [x.p, x.value]) },
        { type: "line", name: tr("Prix de réplication", "Replication price"), showSymbol: false, color: p.series[0], lineStyle: { width: 2.5 },
          data: [[0, data.price], [1, data.price]],
          markLine: { symbol: "none", silent: true, lineStyle: { color: p.muted, type: "dotted" }, label: { color: p.muted, formatter: "π" }, data: [{ xAxis: data.pi }] } },
      ],
    };
  }, [data]);

  const call = req.option_type === "call";
  return (
    <article className="lesson">
      <ErrorBox error={error} />
      <Section title={tr("L'idée", "The idea")}>
        <P>{tr(
          "Réflexe naturel : le prix d'une option serait son gain moyen. Mais une moyenne demande des probabilités, et personne ne s'accorde sur la probabilité que l'action monte. Le résultat central de la finance des dérivés contourne la question : on peut fabriquer l'option avec des actions et de l'argent placé à la banque. Si ce portefeuille paie exactement la même chose que l'option dans tous les cas, l'option vaut ce qu'il coûte. Sinon, on pourrait gagner de l'argent sans risque : c'est un arbitrage.",
          "A natural reflex: an option's price would be its average gain. But an average needs probabilities, and nobody agrees on the probability that the stock rises. The central result of derivatives pricing sidesteps the question: the option can be built from shares and money in the bank. If that portfolio pays exactly what the option pays in every case, the option is worth what it costs. Otherwise one could make money without risk: an arbitrage.")}</P>
        <P>{tr(
          "Le plus petit modèle qui le montre : une seule période, deux états. L'action vaut S₀ aujourd'hui, puis u × S₀ si elle monte ou d × S₀ si elle baisse. L'argent placé à la banque est multiplié par R.",
          "The smallest model that shows it: one period, two states. The stock is worth S₀ today, then u × S₀ if it rises or d × S₀ if it falls. Money in the bank is multiplied by R.")}</P>
      </Section>

      <Section title={tr("Le calcul, pas à pas", "The calculation, step by step")}>
        {data ? (
          <Steps rows={[
            { what: tr("Les deux cours possibles", "The two possible prices"), formula: String.raw`S_u = u\,S_0,\quad S_d = d\,S_0`, value: `${num(data.Su, 2)} / ${num(data.Sd, 2)}` },
            { what: tr("Ce que l'option paie dans chaque cas", "What the option pays in each case"), formula: call ? String.raw`V = \max(S - K, 0)` : String.raw`V = \max(K - S, 0)`, value: `${num(data.Vu, 2)} / ${num(data.Vd, 2)}` },
            { what: tr("Nombre d'actions à détenir", "Number of shares to hold"), formula: String.raw`\Delta = \dfrac{V_u - V_d}{S_u - S_d}`, value: num(data.delta, 4) },
            { what: tr("Argent à placer (négatif : emprunté)", "Cash to invest (negative: borrowed)"), formula: String.raw`B = \dfrac{V_u - \Delta\,S_u}{R}`, value: num(data.bond, 3) },
            { what: tr("Vérification : le portefeuille paie comme l'option", "Check: the portfolio pays like the option"), formula: String.raw`\Delta S_u + B R,\ \ \Delta S_d + B R`, value: `${num(data.check_up, 2)} / ${num(data.check_down, 2)}` },
            { what: tr("Prix de l'option = coût du portefeuille", "Option price = cost of the portfolio"), formula: String.raw`V_0 = \Delta\,S_0 + B`, value: num(data.price, 3), strong: true },
          ]} />
        ) : <Skeleton height={220} />}
        <P>{tr(
          "Aucune probabilité n'est intervenue. On peut pourtant réécrire le prix comme une moyenne actualisée, à condition de prendre une probabilité particulière, π, dite risque-neutre : celle sous laquelle l'action rapporte en moyenne exactement le taux de la banque.",
          "No probability came in. Yet the price can be rewritten as a discounted average, provided we use one particular probability, π, called risk-neutral: the one under which the stock earns on average exactly the bank rate.")}</P>
        <Tex block>{String.raw`V_0 = \frac{\pi\,V_u + (1-\pi)\,V_d}{R}, \qquad \pi = \frac{R - d}{u - d}${data ? ` = ${tx(data.pi, 4)}` : ""}`}</Tex>
      </Section>

      <Section title={tr("À vous", "Your turn")}>
        <P>{tr(
          "Faites varier la probabilité réelle p de hausse. La moyenne « naïve » des gains change avec elle ; le prix de réplication, lui, ne bouge pas. Les deux ne se croisent qu'en p = π. Changez ensuite u, d, R ou le strike : le prix suit, et si R sort de l'intervalle [d, u], un arbitrage apparaît et le modèle refuse de calculer.",
          "Vary the real probability p of a rise. The 'naive' average gain moves with it; the replication price does not. The two only meet at p = π. Then change u, d, R or the strike: the price follows, and if R leaves the interval [d, u], an arbitrage appears and the model refuses to compute.")}</P>
        <div className="lesson-form">
          <NumberField label="S₀" value={req.S0} onChange={(S0) => set({ S0 })} min={1} />
          <NumberField label="u" value={req.u} onChange={(u) => set({ u })} step={0.05} min={1.01} />
          <NumberField label="d" value={req.d} onChange={(d) => set({ d })} step={0.05} min={0.05} max={0.99} />
          <NumberField label="R" value={req.R} onChange={(R) => set({ R })} step={0.01} min={0.5} />
          <NumberField label={tr("Strike K", "Strike K")} value={req.K} onChange={(K) => set({ K })} min={1} />
          <Segmented label={tr("Option", "Option")} value={req.option_type} onChange={(option_type) => set({ option_type })} options={[{ value: "call", label: "Call" }, { value: "put", label: "Put" }]} />
        </div>
        <label className="lesson-slider">
          <span>{tr("Probabilité réelle de hausse p", "Real probability of a rise p")} = <b className="num">{num(req.p, 2)}</b></span>
          <input type="range" min={0} max={1} step={0.01} value={req.p} onChange={(e) => set({ p: Number(e.target.value) })} />
        </label>
        <div className="grid cols-3">
          <Stat label={tr("Moyenne naïve sous p", "Naive average under p")} value={num(data?.naive, 3)} busy={isFetching} />
          <Stat label={tr("Prix de réplication", "Replication price")} value={num(data?.price, 3)} foot={tr("ne dépend pas de p", "does not depend on p")} busy={isFetching} />
          <Stat label={tr("Probabilité risque-neutre π", "Risk-neutral probability π")} value={num(data?.pi, 4)} busy={isFetching} />
        </div>
        <Card>{data ? <EChart option={option} height={280} ariaLabel={tr("Moyenne naïve et prix de réplication selon la probabilité réelle", "Naive average and replication price by real probability")} /> : <Skeleton height={280} />}</Card>
      </Section>

      <LessonFooter index={1} further={[{ to: "/theory/replication", label: ["L'arbre à plusieurs périodes et la couverture du market maker", "The multi-period tree and the market maker's hedge"] }]} />
    </article>
  );
}

// ----------------------------------------------------------------------------- lesson 3: Black-Scholes step by step

export function BlackScholesLesson() {
  const [vol, setVol] = useState<number | null>(null);
  const debounced = useDebounced(vol, 250);
  const { data, error, isFetching } = useQuery({ queryKey: ["learn", "bs", debounced], queryFn: () => learnApi.blackScholes(debounced ?? undefined), placeholderData: keepPreviousData });
  const b = data?.breakdown, c = data?.contract;
  const f = tx;

  const option = useCallback((p: ChartPalette) => {
    if (!data) return {};
    return {
      legend: { top: 0 },
      grid: { top: 36, left: 56, right: 16, bottom: 44 },
      tooltip: { trigger: "axis", valueFormatter: (v: number) => num(v, 3) },
      xAxis: { type: "log", name: tr("nombre de périodes de l'arbre", "number of tree periods"), nameLocation: "middle", nameGap: 28, min: 1 },
      yAxis: { type: "value", scale: true, name: "$" },
      series: [
        { type: "line", name: tr("Arbre binomial (Cox-Ross-Rubinstein)", "Binomial tree (Cox-Ross-Rubinstein)"), symbolSize: 7, color: p.series[0], lineStyle: { width: 2 },
          data: data.tree.map((x) => [x.steps, x.price]) },
        { type: "line", name: "Black-Scholes", showSymbol: false, color: p.series[1], lineStyle: { width: 2, type: "dashed" },
          data: [[1, data.breakdown.price], [data.tree[data.tree.length - 1].steps, data.breakdown.price]] },
      ],
    };
  }, [data]);

  return (
    <article className="lesson">
      <ErrorBox error={error} />
      <Section title={tr("L'idée", "The idea")}>
        <P>{tr(
          "Un arbre à une période est trop grossier pour un vrai marché. On découpe donc les trois mois en de nombreuses petites périodes, en choisissant u et d pour que la dispersion des cours corresponde à la volatilité σ de l'action. À chaque nœud, on refait la réplication de la leçon 2, en remontant de l'échéance jusqu'à aujourd'hui. Plus l'arbre est fin, plus le prix se stabilise : sa limite est la formule de Black et Scholes (1973).",
          "A one-period tree is too coarse for a real market. So we split the three months into many small periods, choosing u and d so that the spread of prices matches the stock's volatility σ. At every node we redo the replication of lesson 2, working back from expiry to today. The finer the tree, the more the price settles: its limit is the Black and Scholes (1973) formula.")}</P>
        <Card title={tr("Le prix de l'arbre converge vers Black-Scholes", "The tree price converges to Black-Scholes")}>
          {data ? <EChart option={option} height={260} ariaLabel={tr("Convergence de l'arbre binomial vers Black-Scholes", "Convergence of the binomial tree to Black-Scholes")} /> : <Skeleton height={260} />}
        </Card>
        {data && <P>{tr(
          `Avec 1 période l'arbre donne ${usd(data.tree[0].price)}, avec ${data.tree[data.tree.length - 1].steps} périodes ${usd(data.tree[data.tree.length - 1].price)}, et la formule ${usd(data.breakdown.price)}.`,
          `With 1 period the tree gives ${usd(data.tree[0].price)}, with ${data.tree[data.tree.length - 1].steps} periods ${usd(data.tree[data.tree.length - 1].price)}, and the formula ${usd(data.breakdown.price)}.`)}</P>}
      </Section>

      <Section title={tr("La formule, pas à pas, sur le vrai contrat", "The formula, step by step, on the real contract")}>
        {c && <ContractNote c={c} />}
        <Tex block>{String.raw`C = S\,e^{-qT}\,N(d_1) - K\,e^{-rT}\,N(d_2), \qquad d_1 = \frac{\ln(S/K) + (r - q + \sigma^2/2)\,T}{\sigma\sqrt{T}}, \qquad d_2 = d_1 - \sigma\sqrt{T}`}</Tex>
        <P>{tr(
          "N est la fonction de répartition de la loi normale : N(x) est la probabilité qu'une variable normale standard soit inférieure à x. Les six ingrédients viennent du marché :",
          "N is the cumulative normal distribution: N(x) is the probability that a standard normal variable is below x. The six ingredients come from the market:")}</P>
        {b && c ? (
          <>
            <div className="table-wrap">
              <table className="data lesson-inputs">
                <tbody>
                  <tr><th>S</th><td className="num">{num(b.spot, 2)}</td><td>{tr(`cours du ${c.ticker}`, `${c.ticker} price`)}</td></tr>
                  <tr><th>K</th><td className="num">{num(b.strike, 0)}</td><td>{tr("strike du contrat", "contract strike")}</td></tr>
                  <tr><th>T</th><td className="num">{num(b.t, 4)}</td><td>{tr(`${c.days} jours / 365`, `${c.days} days / 365`)}</td></tr>
                  <tr><th>r</th><td className="num">{pct(b.r, 3)}</td><td>{tr("taux sans risque à cette échéance, lu sur la courbe du Trésor américain (composition continue)", "risk-free rate to that expiry, read off the US Treasury curve (continuous compounding)")}</td></tr>
                  <tr><th>q</th><td className="num">{pct(b.q, 3)}</td><td>{tr("rendement du dividende sur 12 mois", "12-month dividend yield")}</td></tr>
                  <tr><th>σ</th><td className="num">{pct(b.vol, 2)}</td><td>{data?.vol_source === "réalisée" || data?.vol_source === "realised"
                    ? tr("volatilité réalisée : l'écart-type annualisé des rendements quotidiens de l'année passée", "realised volatility: the annualised standard deviation of last year's daily returns")
                    : tr("volatilité choisie ci-dessous", "volatility chosen below")}</td></tr>
                </tbody>
              </table>
            </div>
            <Steps rows={[
              { what: tr("Distance au strike, en log", "Distance to the strike, in logs"), formula: String.raw`\ln(S/K)`, value: num(b.log_moneyness, 5) },
              { what: tr("Dérive sur la période", "Drift over the period"), formula: String.raw`(r - q + \sigma^2/2)\,T`, value: num(b.drift_term, 5) },
              { what: tr("Volatilité sur la période", "Volatility over the period"), formula: String.raw`\sigma\sqrt{T}`, value: num(b.vol_sqrt_t, 5) },
              { what: "d₁", formula: String.raw`\dfrac{${f(b.log_moneyness, 5)} + ${f(b.drift_term, 5)}}{${f(b.vol_sqrt_t, 5)}}`, value: num(b.d1, 4) },
              { what: "d₂", formula: String.raw`d_1 - \sigma\sqrt{T}`, value: num(b.d2, 4) },
              { what: "N(d₁), N(d₂)", formula: String.raw`N(${f(b.d1)}),\ N(${f(b.d2)})`, value: `${num(b.n_d1, 4)} / ${num(b.n_d2, 4)}` },
              { what: tr("Jambe action", "Share leg"), formula: String.raw`S\,e^{-qT}\,N(d_1) = ${f(b.spot, 2)} \times ${f(b.disc_q, 5)} \times ${f(b.n_d1)}`, value: num(b.share_leg, 2) },
              { what: tr("Jambe cash", "Cash leg"), formula: String.raw`K\,e^{-rT}\,N(d_2) = ${f(b.strike, 0)} \times ${f(b.disc_r, 5)} \times ${f(b.n_d2)}`, value: num(b.cash_leg, 2) },
              { what: tr("Prix du call", "Call price"), formula: String.raw`${f(b.share_leg, 2)} - ${f(b.cash_leg, 2)}`, value: usd(b.price), strong: true },
            ]} />
            <P>{tr(
              `Les deux jambes se lisent comme dans la leçon 2 : la couverture détient e^(−qT) N(d₁) = ${num(b.delta, 3)} action par call (c'est le delta), financée en partie par un emprunt. Et N(d₂) = ${pct(b.n_d2, 1)} est la probabilité risque-neutre que le call finisse dans la monnaie.`,
              `The two legs read as in lesson 2: the hedge holds e^(−qT) N(d₁) = ${num(b.delta, 3)} share per call (that is the delta), partly financed by borrowing. And N(d₂) = ${pct(b.n_d2, 1)} is the risk-neutral probability that the call ends in the money.`)}</P>
          </>
        ) : <Skeleton height={300} />}
      </Section>

      <Section title={tr("À vous", "Your turn")}>
        <P>{tr(
          "Tous les ingrédients s'observent sur le marché, sauf un : la volatilité future. Ci-dessus, on a pris la volatilité passée. Changez-la et regardez le prix réagir : plus l'action peut bouger, plus l'option vaut cher, car l'acheteur profite des grands mouvements sans subir les mauvais.",
          "Every ingredient can be observed in the market but one: future volatility. Above, we used past volatility. Change it and watch the price react: the more the stock can move, the more the option is worth, since the buyer gains from large moves without suffering the bad ones.")}</P>
        <div className="lesson-controls">
          {data && <NumberField label={tr("Volatilité σ", "Volatility σ")} value={vol ?? data.contract.vol_realized} onChange={(v) => setVol(v)} scale={100} digits={2} suffix="%" step={1} min={0.02} max={1.5} />}
          {vol != null && <button className="btn ghost" onClick={() => setVol(null)}>{tr("Revenir à la volatilité réalisée", "Back to realised volatility")}</button>}
        </div>
        {data && c && (
          <div className="grid cols-3">
            <Stat label={tr("Prix Black-Scholes", "Black-Scholes price")} value={usd(data.breakdown.price)} foot={tr(`σ = ${pct(data.vol, 2)}`, `σ = ${pct(data.vol, 2)}`)} busy={isFetching} />
            <Stat label={tr("Prix coté (milieu)", "Quoted price (mid)")} value={usd(c.call.mid)} foot={`${usd(c.call.bid)} – ${usd(c.call.ask)}`} />
            <Stat label={tr("Écart modèle − marché", "Model − market gap")} value={signed(data.breakdown.price - c.call.mid, 2)} busy={isFetching} />
          </div>
        )}
        <P>{tr(
          "Avec la volatilité réalisée, le prix du modèle ne tombe pas exactement sur le prix coté. Pourquoi ? Parce que le marché ne prend pas la volatilité passée : il en anticipe une autre. Trouver laquelle, c'est la leçon suivante.",
          "With realised volatility, the model price does not land exactly on the quoted price. Why? Because the market does not use past volatility: it anticipates another one. Finding which one is the next lesson.")}</P>
      </Section>

      <LessonFooter index={2} further={[{ to: "/methods/black-scholes", label: ["Black-Scholes et ses grecques", "Black-Scholes and its Greeks"] },
        { to: "/methods/arbre-binomial", label: ["L'arbre binomial", "The binomial tree"] }, { to: "/theory/couverture", label: ["La couverture en delta", "Delta hedging"] }]} />
    </article>
  );
}

// ----------------------------------------------------------------------------- lesson 4: implied volatility

export function ImpliedVolLesson() {
  const { data, error } = useQuery({ queryKey: ["learn", "implied"], queryFn: () => learnApi.implied() });
  const c = data?.contract;

  const priceOption = useCallback((p: ChartPalette) => {
    if (!data) return {};
    return {
      legend: { top: 0 },
      grid: { top: 36, left: 56, right: 16, bottom: 44 },
      tooltip: { trigger: "axis", valueFormatter: (v: number) => num(v, 2) },
      xAxis: { type: "value", name: tr("volatilité σ", "volatility σ"), nameLocation: "middle", nameGap: 28, min: "dataMin", max: "dataMax",
        axisLabel: { formatter: (v: number) => pct(v, 0) } },
      yAxis: { type: "value", name: "$" },
      series: [
        { type: "line", name: tr("Prix Black-Scholes du call", "Black-Scholes call price"), showSymbol: false, color: p.series[0], lineStyle: { width: 2.5 },
          data: data.price_vs_vol.map((x) => [x.vol, x.price]),
          markLine: { symbol: "none", silent: true, label: { color: p.muted, formatter: "{b}" },
            data: [{ name: tr("prix coté", "quoted price"), yAxis: data.market_price, lineStyle: { color: p.series[1], type: "dashed" }, label: { position: "insideEndTop" } },
              { name: tr("vol implicite", "implied vol"), xAxis: data.implied, lineStyle: { color: p.series[1], type: "dotted" } }] } },
        { type: "scatter", name: tr("Étapes de la dichotomie", "Bisection steps"), symbolSize: 7, color: p.series[2] ?? p.series[1],
          data: data.steps.slice(0, 8).map((s) => [s.mid, s.price_mid]) },
      ],
    };
  }, [data]);

  const smileOption = useCallback((p: ChartPalette) => {
    if (!data) return {};
    return {
      legend: { top: 0 },
      grid: { top: 36, left: 56, right: 16, bottom: 44 },
      tooltip: { trigger: "item", formatter: (x: { value: [number, number] }) => `K = ${num(x.value[0], 0)} · σ = ${pct(x.value[1], 2)}` },
      xAxis: { type: "value", name: "strike K", nameLocation: "middle", nameGap: 28, min: "dataMin", max: "dataMax", axisLabel: { formatter: (v: number) => num(v, 0) } },
      yAxis: { type: "value", scale: true, axisLabel: { formatter: (v: number) => pct(v, 0) } },
      series: [
        { type: "scatter", name: tr("Puts (strikes sous le cours)", "Puts (strikes below spot)"), symbolSize: 6, color: p.series[1],
          data: data.smile.filter((x) => x.option_type === "put").map((x) => [x.strike, x.iv]) },
        { type: "scatter", name: tr("Calls (strikes au-dessus)", "Calls (strikes above)"), symbolSize: 6, color: p.series[0],
          data: data.smile.filter((x) => x.option_type === "call").map((x) => [x.strike, x.iv]),
          markLine: { symbol: "none", silent: true, lineStyle: { color: p.muted, type: "dashed" }, label: { color: p.muted, formatter: "{b}" },
            data: [{ name: tr("cours", "spot"), xAxis: data.contract.spot }, { name: tr("vol réalisée", "realised vol"), yAxis: data.vol_realized, label: { position: "insideEndTop" } }] } },
      ],
    };
  }, [data]);

  return (
    <article className="lesson">
      <ErrorBox error={error} />
      <Section title={tr("L'idée", "The idea")}>
        <P>{tr(
          "Dans la formule de Black-Scholes, un seul ingrédient ne s'observe pas : la volatilité future. Mais le prix de l'option, lui, s'observe. On renverse donc la question : quelle volatilité faut-il mettre dans la formule pour retrouver le prix coté ? C'est la volatilité implicite, celle que le marché « met » dans le prix. Les traders cotent d'ailleurs les options en volatilité plutôt qu'en dollars.",
          "In the Black-Scholes formula, only one ingredient cannot be observed: future volatility. But the option's price can. So we turn the question around: what volatility must go into the formula to give back the quoted price? That is the implied volatility, the one the market 'puts' into the price. Traders in fact quote options in volatility rather than in dollars.")}</P>
        <P>{tr(
          "Il n'existe pas de formule fermée pour l'obtenir, mais le prix d'un call augmente toujours avec la volatilité. On peut donc l'encadrer et resserrer l'encadrement, par dichotomie : on essaie le milieu, on regarde si le prix est trop haut ou trop bas, et on garde la bonne moitié.",
          "There is no closed formula for it, but a call's price always rises with volatility. So we can bracket it and tighten the bracket, by bisection: try the middle, see whether the price is too high or too low, and keep the right half.")}</P>
      </Section>

      <Section title={tr("Le calcul, pas à pas", "The calculation, step by step")}>
        {c && data && <P>{tr(
          `Cible : le prix coté du call, ${usd(data.market_price)}. On cherche σ entre 1 % et 100 %.`,
          `Target: the call's quoted price, ${usd(data.market_price)}. We look for σ between 1% and 100%.`)}</P>}
        {data ? (
          <div className="table-wrap" style={{ maxHeight: 360, overflowY: "auto" }}>
            <table className="data">
              <thead><tr><th>#</th><th>{tr("Bas", "Low")}</th><th>{tr("Haut", "High")}</th><th>{tr("Essai (milieu)", "Try (middle)")}</th><th>{tr("Prix à cet essai", "Price at this try")}</th><th>{tr("Donc", "So")}</th></tr></thead>
              <tbody>
                {data.steps.map((s, i) => (
                  <tr key={i}>
                    <td>{i + 1}</td><td>{pct(s.lo, 3)}</td><td>{pct(s.hi, 3)}</td><td className="strong">{pct(s.mid, 3)}</td><td>{num(s.price_mid, 3)}</td>
                    <td className="muted">{s.price_mid > s.target ? tr("trop cher : σ plus bas", "too dear: lower σ") : tr("pas assez : σ plus haut", "too cheap: higher σ")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <Skeleton height={240} />}
        {data && <P>{tr(
          `Après ${data.steps.length} essais, l'encadrement fait moins de 0,01 point : la volatilité implicite est ${pct(data.implied, 2)}. Chaque essai divise l'intervalle par deux, d'où la rapidité.`,
          `After ${data.steps.length} tries the bracket is narrower than 0.01 point: the implied volatility is ${pct(data.implied, 2)}. Each try halves the interval, hence the speed.`)}</P>}
        <Card title={tr("Le prix monte avec la volatilité : une seule σ redonne le prix coté", "The price rises with volatility: a single σ gives back the quoted price")}>
          {data ? <EChart option={priceOption} height={280} ariaLabel={tr("Prix du call selon la volatilité", "Call price by volatility")} /> : <Skeleton height={280} />}
        </Card>
      </Section>

      <Section title={tr("Ce que la volatilité implicite raconte", "What implied volatility tells")}>
        {data && (
          <div className="grid cols-3">
            <Stat label={tr("Volatilité réalisée (passé)", "Realised volatility (past)")} value={pct(data.vol_realized, 2)} foot={tr("1 an de rendements quotidiens", "1 year of daily returns")} />
            <Stat label={tr("Volatilité implicite (marché)", "Implied volatility (market)")} value={pct(data.implied, 2)} foot={tr("du call de la leçon", "of the lesson's call")} />
            <Stat label={tr("Écart", "Gap")} value={signed(data.implied - data.vol_realized, 2, true)} foot={data.implied > data.vol_realized
              ? tr("le marché paie la volatilité plus cher que celle observée", "the market pays more for volatility than what was observed")
              : tr("le marché paie la volatilité moins cher que celle observée", "the market pays less for volatility than what was observed")} />
          </div>
        )}
        <P>{tr(
          "Si Black-Scholes décrivait parfaitement le marché, toutes les options d'une même échéance donneraient la même volatilité implicite. Le graphique ci-dessous fait le calcul pour chaque strike de l'échéance du contrat : la courbe n'est pas plate. Sur les indices actions, les strikes bas ont en général une volatilité plus élevée, parce que les puts qui protègent contre un krach sont très demandés. C'est le smile, ou ici plutôt le skew : il montre ce que Black-Scholes ignore, et c'est le point de départ des modèles de volatilité.",
          "If Black-Scholes described the market perfectly, every option of a given expiry would give the same implied volatility. The chart below does the calculation for every strike of the contract's expiry: the curve is not flat. On equity indices, low strikes usually carry a higher volatility, because puts that protect against a crash are in high demand. That is the smile, or here rather the skew: it shows what Black-Scholes ignores, and it is the starting point of volatility models.")}</P>
        <Card title={c ? tr(`Volatilité implicite par strike, échéance du ${fmtDate(c.expiry)}`, `Implied volatility by strike, expiry ${fmtDate(c.expiry)}`) : ""}>
          {data ? <EChart option={smileOption} height={300} ariaLabel={tr("Smile de volatilité implicite", "Implied volatility smile")} /> : <Skeleton height={300} />}
        </Card>
      </Section>

      <LessonFooter index={3} further={[{ to: "/volatility", label: ["Le smile sur toutes les échéances", "The smile across expiries"] },
        { to: "/models/heston", label: ["Heston, un modèle qui produit un skew", "Heston, a model that produces a skew"] },
        { to: "/variance/prime", label: ["La prime de risque de variance", "The variance risk premium"] }]} />
    </article>
  );
}

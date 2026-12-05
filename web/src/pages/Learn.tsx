import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Calculator, Check, CircleCheck, Lightbulb, SlidersHorizontal, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { learnApi, type LearnContract, type LearnGreeks, type OnePeriodRequest } from "../api/client";
import { EChart } from "../components/EChart";
import { Tex } from "../components/Tex";
import { Card, ErrorBox, NumberField, Segmented, Skeleton, Stat } from "../components/ui";
import { num, pct, signed } from "../lib/format";
import { useDebounced } from "../lib/hooks";
import { locale, tr } from "../lib/i18n";
import type { ChartPalette } from "../lib/theme";

/** Course page: options step by step, for a reader who starts from zero. Every number comes from the engine, on one
 *  real listed contract (an at-the-money SPY call about three months out) that the five option lessons follow; the
 *  sixth leaves options for rates, on the day's US Treasury curve. A vocabulary list closes every lesson. Each lesson
 *  has the same reading order: the question it answers and what the reader will know, the idea, the calculation on
 *  the real contract, a lab to play with, then what to remember and one question to check yourself. */

type Pair = [string, string];
const t = (p: Pair) => tr(p[0], p[1]);

export const LEARN_PAGES: { path: string; label: Pair; short: Pair }[] = [
  { path: "option", label: ["1. Une option, c'est quoi ?", "1. What is an option?"], short: ["Une option, c'est quoi ?", "What is an option?"] },
  { path: "arbre", label: ["2. Le prix sans arbitrage", "2. The no-arbitrage price"], short: ["Le prix sans arbitrage", "The no-arbitrage price"] },
  { path: "black-scholes", label: ["3. De l'arbre à Black-Scholes", "3. From the tree to Black-Scholes"], short: ["De l'arbre à Black-Scholes", "From the tree to Black-Scholes"] },
  { path: "volatilite-implicite", label: ["4. La volatilité implicite", "4. Implied volatility"], short: ["La volatilité implicite", "Implied volatility"] },
  { path: "grecques", label: ["5. Les grecques et la couverture", "5. The Greeks and hedging"], short: ["Les grecques et la couverture", "The Greeks and hedging"] },
  { path: "taux", label: ["6. Les taux et la duration", "6. Rates and duration"], short: ["Les taux et la duration", "Rates and duration"] },
];

const SEEN_KEY = "argus.learn.seen";
function readSeen(): string[] {
  try { return JSON.parse(localStorage.getItem(SEEN_KEY) ?? "[]") as string[]; } catch { return []; }
}
function markSeen(path: string) {
  try {
    const seen = readSeen();
    if (!seen.includes(path)) localStorage.setItem(SEEN_KEY, JSON.stringify([...seen, path]));
  } catch { /* private mode: progress is only a convenience */ }
}

export default function Learn() {
  const nav = useRef<HTMLElement>(null);
  const { pathname } = useLocation();
  const seen = readSeen();
  useEffect(() => {
    const bar = nav.current, link = bar?.querySelector<HTMLElement>("a.on");
    if (!bar || !link) return;
    const offset = link.getBoundingClientRect().left - bar.getBoundingClientRect().left;
    bar.scrollLeft = Math.max(0, bar.scrollLeft + offset - (bar.clientWidth - link.offsetWidth) / 2);
  }, [pathname]);
  return (
    <div className="learn">
      <div className="page-head">
        <div>
          <h1 className="page-title">{tr("Cours : les options pas à pas", "Course: options step by step")}</h1>
          <div className="page-sub">
            {tr("Six leçons pour qui part de zéro, à suivre dans l'ordre : cinq sur les options, une sur les taux. Chaque calcul est fait sous vos yeux, sur des prix cotés aujourd'hui, et chaque chiffre vient du moteur d'Argus.",
              "Six lessons for readers starting from zero, to follow in order: five on options, one on rates. Every calculation is done in front of you, on prices quoted today, and every number comes from the Argus engine.")}
          </div>
        </div>
      </div>
      <nav ref={nav} className="learn-stepper" aria-label={tr("Leçons", "Lessons")}>
        <ol>
          {LEARN_PAGES.map((m, i) => {
            const done = seen.includes(m.path) && !pathname.endsWith(`/${m.path}`);
            return (
              <li key={m.path}>
                <NavLink to={`/learn/${m.path}`} className={({ isActive }) => (isActive ? "on" : done ? "done" : "")}>
                  <span className="learn-step-num" aria-hidden>{done ? <Check size={14} strokeWidth={2.5} /> : i + 1}</span>
                  <span className="learn-step-label">{t(m.short)}</span>
                </NavLink>
              </li>
            );
          })}
        </ol>
      </nav>
      <Outlet />
      <Vocabulary />
    </div>
  );
}

/** The words the lessons use without stopping to define them, in the order a beginner meets them. */
const VOCABULARY: { term: Pair; def: Pair }[] = [
  { term: ["Sous-jacent", "Underlying"], def: ["L'actif sur lequel porte l'option : ici le SPY, un fonds qui réplique l'indice S&P 500.", "The asset the option is written on: here the SPY, a fund that tracks the S&P 500 index."] },
  { term: ["Bid, ask", "Bid, ask"], def: ["Le bid est le meilleur prix auquel quelqu'un achète, l'ask le meilleur prix auquel quelqu'un vend. L'ask est toujours au-dessus du bid.", "The bid is the best price at which someone buys, the ask the best price at which someone sells. The ask is always above the bid."] },
  { term: ["Prix du milieu (mid)", "Mid price"], def: ["La moyenne du bid et de l'ask : l'estimation usuelle du « juste » prix coté.", "The average of the bid and the ask: the usual estimate of the 'fair' quoted price."] },
  { term: ["Valeur intrinsèque", "Intrinsic value"], def: ["Ce que rapporterait l'exercice immédiat : max(S − K, 0) pour un call, max(K − S, 0) pour un put.", "What exercising right now would pay: max(S − K, 0) for a call, max(K − S, 0) for a put."] },
  { term: ["Valeur temps", "Time value"], def: ["Prix de l'option moins sa valeur intrinsèque : ce que vaut la possibilité que le cours bouge d'ici l'échéance. Elle s'écoule avec le temps (le theta).", "Option price minus intrinsic value: what the chance of a move before expiry is worth. It runs out with time (the theta)."] },
  { term: ["À la monnaie, dans la monnaie, hors de la monnaie", "At, in and out of the money"], def: ["Un call est à la monnaie quand le cours est proche du strike, dans la monnaie quand il est au-dessus (valeur intrinsèque positive), hors de la monnaie quand il est en dessous. C'est l'inverse pour un put.", "A call is at the money when the price is near the strike, in the money when it is above (positive intrinsic value), out of the money when it is below. The reverse for a put."] },
  { term: ["Taux sans risque", "Risk-free rate"], def: ["Le taux auquel on prête sans risque de défaut, lu sur la courbe des emprunts d'État américains à la maturité de l'option.", "The rate at which one lends with no default risk, read on the US Treasury curve at the option's maturity."] },
  { term: ["Composition continue", "Continuous compounding"], def: ["Convention où 1 $ placé au taux r vaut e^{rT} au bout de T années ; le facteur d'actualisation est e^{−rT}. C'est la convention de tout le moteur.", "Convention where $1 invested at rate r is worth e^{rT} after T years; the discount factor is e^{−rT}. The whole engine uses it."] },
  { term: ["Taux zéro", "Zero rate"], def: ["Le taux d'un placement sans coupon d'une maturité donnée : il donne directement le facteur d'actualisation de cette date.", "The rate of an investment with no coupon for a given maturity: it gives the discount factor of that date directly."] },
  { term: ["Nominal", "Notional"], def: ["Le montant sur lequel les flux sont calculés : une obligation de nominal 100 rembourse 100 et paie ses coupons en pourcentage de 100.", "The amount the cash flows are computed on: a bond with notional 100 repays 100 and pays its coupons as a percentage of 100."] },
  { term: ["Point de base (pb)", "Basis point (bp)"], def: ["Un centième de pour cent : 0,01 % = 0,0001.", "One hundredth of a percent: 0.01% = 0.0001."] },
  { term: ["P&L", "P&L"], def: ["Profit and loss : le gain ou la perte d'une position sur une période.", "Profit and loss: what a position makes or loses over a period."] },
];

function Vocabulary() {
  return (
    <details className="learn-glossary">
      <summary>{tr("Vocabulaire du cours", "Course vocabulary")}</summary>
      <dl>
        {VOCABULARY.map((v) => (
          <div key={v.term[1]}><dt>{t(v.term)}</dt><dd>{t(v.def)}</dd></div>
        ))}
      </dl>
    </details>
  );
}

// ----------------------------------------------------------------------------- shared pieces

type Kind = "idea" | "calc" | "lab";
const KIND_ICON = { idea: Lightbulb, calc: Calculator, lab: SlidersHorizontal };

/** One part of a lesson; the icon tells the reader what kind of part it is: an idea, a calculation, a lab. */
function Section({ title, kind, children }: { title: ReactNode; kind: Kind; children: ReactNode }) {
  const Icon = KIND_ICON[kind];
  return (
    <section className={`lesson-section is-${kind}`}>
      <h3><Icon size={18} strokeWidth={2} aria-hidden className="lesson-section-icon" />{title}</h3>
      {children}
    </section>
  );
}

/** The lesson's title, the question it answers and what the reader will know at the end. */
function LessonHead({ index, question, goals }: { index: number; question: Pair; goals: Pair[] }) {
  const page = LEARN_PAGES[index];
  useEffect(() => markSeen(page.path), [page.path]);
  return (
    <header className="lesson-head">
      <span className="lesson-head-num" aria-hidden>{index + 1}</span>
      <div className="lesson-head-body">
        <h2>{t(page.short)}</h2>
        <p className="lesson-head-question">{t(question)}</p>
        <p className="lesson-goals-lead">{tr("À la fin de la leçon, vous saurez :", "By the end of the lesson, you will know how to:")}</p>
        <ul className="lesson-goals">{goals.map((g, i) => <li key={i}>{t(g)}</li>)}</ul>
      </div>
    </header>
  );
}

/** What to remember, then one question to check yourself: the answer comes with its explanation. */
function Recap({ points, quiz }: { points: Pair[]; quiz: { question: Pair; options: Pair[]; answer: number; explain: Pair } }) {
  const [pick, setPick] = useState<number | null>(null);
  const shown = pick != null;
  return (
    <div className="lesson-recap">
      <section className="lesson-takeaways">
        <h3>{tr("À retenir", "Key points")}</h3>
        <ul>{points.map((p, i) => <li key={i}>{t(p)}</li>)}</ul>
      </section>
      <section className="lesson-quiz">
        <h3>{tr("Testez-vous", "Check yourself")}</h3>
        <p className="lesson-quiz-q">{t(quiz.question)}</p>
        <div className="lesson-quiz-options" role="group" aria-label={t(quiz.question)}>
          {quiz.options.map((o, i) => {
            const state = shown && i === quiz.answer ? " right" : pick === i ? " wrong" : "";
            return (
              <button key={i} type="button" className={`lesson-quiz-option${state}`} aria-pressed={pick === i} onClick={() => setPick(i)}>
                <span className="lesson-quiz-mark" aria-hidden>{shown && i === quiz.answer ? <CircleCheck size={16} /> : pick === i ? <X size={16} /> : String.fromCharCode(65 + i)}</span>
                {t(o)}
              </button>
            );
          })}
        </div>
        {shown && (
          <p className="lesson-quiz-explain" role="status">
            <b>{pick === quiz.answer ? tr("Exact. ", "Correct. ") : tr("Pas tout à fait. ", "Not quite. ")}</b>{t(quiz.explain)}
          </p>
        )}
      </section>
    </div>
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
    <aside className="lesson-contract" aria-label={tr("Le contrat suivi", "The contract followed")}>
      <p className="lesson-contract-title">
        {tr(`Le contrat suivi dans les leçons sur les options : un call sur le ${c.ticker}`, `The contract followed through the option lessons: a call on the ${c.ticker}`)}
        {c.ticker === "SPY" && <span className="muted">{tr(", un fonds qui réplique le S&P 500", ", a fund tracking the S&P 500")}</span>}
      </p>
      <dl className="lesson-facts">
        <div><dt>{tr(`Cours du ${c.ticker}`, `${c.ticker} price`)}</dt><dd className="num">{usd(c.spot)}</dd></div>
        <div><dt>{tr("Strike K", "Strike K")}</dt><dd className="num">{usd(c.strike, 0)}</dd></div>
        <div><dt>{tr("Échéance", "Expiry")}</dt><dd>{fmtDate(c.expiry)} <span className="muted">· {tr(`${c.days} jours`, `${c.days} days`)}</span></dd></div>
        <div><dt>{tr("Prix du call", "Call price")}</dt><dd className="num">{usd(c.call.mid)} <span className="muted">· {usd(c.call.bid)} – {usd(c.call.ask)}</span></dd></div>
      </dl>
      <p className="lesson-asof">
        {tr("Chaîne d'options Yahoo Finance du ", "Yahoo Finance option chain of ")}
        {new Date(c.asof).toLocaleString(locale(), { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" })}
      </p>
    </aside>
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
      <LessonHead index={0} question={["Que donne une option à son acheteur, et combien la paie-t-il ?", "What does an option give its buyer, and what does the buyer pay for it?"]}
        goals={[["lire ce que paie un call ou un put à l'échéance", "read what a call or a put pays at expiry"],
          ["calculer le point mort d'un achat d'option", "work out the break-even of an option purchase"],
          ["expliquer pourquoi l'acheteur ne perd jamais plus que la prime", "explain why the buyer never loses more than the premium"]]} />
      <ErrorBox error={error} />
      {c ? <ContractNote c={c} /> : <Skeleton height={110} />}

      <Section kind="idea" title={tr("L'idée", "The idea")}>
        <P>{tr(
          "Une option d'achat (un call) donne le droit, sans l'obligation, d'acheter un actif à un prix fixé d'avance, le strike K, à une date fixée, l'échéance. Si à l'échéance le cours S est au-dessus de K, on exerce : on achète à K ce qui vaut S, et on gagne S − K. Sinon on n'exerce pas, et l'option ne paie rien. Une option de vente (un put) est le miroir : elle paie K − S quand le cours finit sous le strike.",
          "A call option gives the right, but not the obligation, to buy an asset at a price fixed in advance, the strike K, on a fixed date, the expiry. If at expiry the price S is above K, we exercise: we buy at K what is worth S, and gain S − K. Otherwise we do not exercise, and the option pays nothing. A put is the mirror image: it pays K − S when the price ends below the strike.")}</P>
        <Tex block>{String.raw`C_T = \max(S_T - K,\ 0) \qquad\qquad P_T = \max(K - S_T,\ 0)`}</Tex>
        <P>{tr(
          "Ce droit a une valeur : l'acheteur paie aujourd'hui une prime au vendeur. C'est toute l'asymétrie de l'option : l'acheteur ne peut pas perdre plus que la prime, alors que son gain grandit avec le cours. Toute la suite du cours cherche à répondre à une question : combien vaut cette prime ?",
          "This right has a value: the buyer pays a premium to the seller today. That is the whole asymmetry of the option: the buyer cannot lose more than the premium, while the gain grows with the price. The rest of the course answers one question: how much is that premium worth?")}</P>
      </Section>

      <Section kind="calc" title={tr("Le calcul, sur le vrai contrat", "The calculation, on the real contract")}>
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

      <Section kind="lab" title={tr("À vous", "Your turn")}>
        <P>{tr("Survolez la courbe pour lire le payoff et le gain à chaque cours final. Passez au put : il protège contre la baisse, ce qui en fait une assurance.",
          "Hover over the curve to read the payoff and the profit at each final price. Switch to the put: it protects against a fall, which makes it an insurance.")}</P>
        <div className="lesson-controls">
          <Segmented value={side} onChange={setSide} options={[{ value: "call", label: "Call" }, { value: "put", label: "Put" }]} />
          {data && side === "put" && c?.put && <span className="muted">{tr(`Put de même strike : ${usd(c.put.mid)}, point mort à ${usd(data.put_breakeven)}`, `Put with the same strike: ${usd(c.put.mid)}, break-even at ${usd(data.put_breakeven)}`)}</span>}
        </div>
        <Card>{data ? <EChart option={option} height={320} ariaLabel={tr("Payoff et gain de l'option à l'échéance", "Option payoff and profit at expiry")} /> : <Skeleton height={320} />}</Card>
      </Section>

      <Recap points={[["Un call paie max(S − K, 0) à l'échéance, un put max(K − S, 0).", "A call pays max(S − K, 0) at expiry, a put max(K − S, 0)."],
        ["L'acheteur paie une prime aujourd'hui : c'est sa perte maximale.", "The buyer pays a premium today: that is the most he can lose."],
        ["Le point mort d'un call acheté est K + prime, celui d'un put K − prime.", "The break-even of a bought call is K + premium, of a put K − premium."]]}
        quiz={{ question: ["À l'échéance, le SPY finit exactement au strike. Qu'a gagné l'acheteur du call ?", "At expiry the SPY ends exactly at the strike. What did the call buyer make?"],
          options: [["Rien : il récupère sa prime", "Nothing: he gets his premium back"], ["Il a perdu toute la prime", "He lost the whole premium"], ["Il gagne S − K", "He gains S − K"]],
          answer: 1, explain: ["Au strike, le payoff max(S − K, 0) vaut zéro : l'option ne paie rien, et la prime versée au départ est perdue.", "At the strike the payoff max(S − K, 0) is zero: the option pays nothing, and the premium paid at the start is lost."] }} />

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
      <LessonHead index={1} question={["Pourquoi le prix d'une option ne dépend-il pas de ce qu'on croit sur la hausse ?", "Why does an option's price not depend on what we believe about a rise?"]}
        goals={[["fabriquer une option avec des actions et de l'argent placé", "build an option from shares and cash"],
          ["en déduire son prix sans arbitrage", "derive its no-arbitrage price"],
          ["reconnaître la probabilité risque-neutre π", "recognise the risk-neutral probability π"]]} />
      <ErrorBox error={error} />
      <Section kind="idea" title={tr("L'idée", "The idea")}>
        <P>{tr(
          "Réflexe naturel : le prix d'une option serait son gain moyen. Mais une moyenne demande des probabilités, et personne ne s'accorde sur la probabilité que l'action monte. Le résultat central de la finance des dérivés contourne la question : on peut fabriquer l'option avec des actions et de l'argent placé à la banque. Si ce portefeuille paie exactement la même chose que l'option dans tous les cas, l'option vaut ce qu'il coûte. Sinon, on pourrait gagner de l'argent sans risque : c'est un arbitrage.",
          "A natural reflex: an option's price would be its average gain. But an average needs probabilities, and nobody agrees on the probability that the stock rises. The central result of derivatives pricing sidesteps the question: the option can be built from shares and money in the bank. If that portfolio pays exactly what the option pays in every case, the option is worth what it costs. Otherwise one could make money without risk: an arbitrage.")}</P>
        <P>{tr(
          "Le plus petit modèle qui le montre : une seule période, deux états. L'action vaut S₀ aujourd'hui, puis u × S₀ si elle monte ou d × S₀ si elle baisse. L'argent placé à la banque est multiplié par R.",
          "The smallest model that shows it: one period, two states. The stock is worth S₀ today, then u × S₀ if it rises or d × S₀ if it falls. Money in the bank is multiplied by R.")}</P>
      </Section>

      <Section kind="calc" title={tr("Le calcul, pas à pas", "The calculation, step by step")}>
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

      <Section kind="lab" title={tr("À vous", "Your turn")}>
        <P>{tr(
          "Faites varier la probabilité réelle p de hausse. La moyenne « naïve » des gains change avec elle ; le prix de réplication, lui, ne bouge pas. Les deux ne se croisent qu'en p = π. Changez ensuite u, d, R ou le strike : le prix suit, et si R n'est pas strictement entre d et u (d < R < u), un arbitrage apparaît et le modèle refuse de calculer.",
          "Vary the real probability p of a rise. The 'naive' average gain moves with it; the replication price does not. The two only meet at p = π. Then change u, d, R or the strike: the price follows, and if R is not strictly between d and u (d < R < u), an arbitrage appears and the model refuses to compute.")}</P>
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

      <Recap points={[["Une option se réplique avec Δ actions et un montant B placé ou emprunté.", "An option is replicated with Δ shares and an amount B invested or borrowed."],
        ["Son prix est le coût de ce portefeuille : aucune probabilité réelle n'intervient.", "Its price is the cost of that portfolio: no real probability comes in."],
        ["Ce prix s'écrit comme une espérance actualisée sous π = (R − d) / (u − d).", "That price reads as a discounted expectation under π = (R − d) / (u − d)."]]}
        quiz={{ question: ["Tout le monde pense désormais que l'action a 90 % de chances de monter. Le prix de réplication du call…", "Everyone now thinks the stock has a 90% chance of rising. The call's replication price…"],
          options: [["monte", "rises"], ["ne change pas", "does not change"], ["baisse", "falls"]],
          answer: 1, explain: ["Le portefeuille de réplication ne dépend que de S₀, u, d, R et K. La probabilité réelle p n'y entre pas, donc le prix ne bouge pas.", "The replicating portfolio depends only on S₀, u, d, R and K. The real probability p does not enter, so the price does not move."] }} />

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
      <LessonHead index={2} question={["D'où vient la formule de Black-Scholes, et que veut dire chacun de ses termes ?", "Where does the Black-Scholes formula come from, and what does each term mean?"]}
        goals={[["voir l'arbre converger vers la formule", "watch the tree converge to the formula"],
          ["calculer d₁, d₂ et les deux jambes à la main", "compute d₁, d₂ and the two legs by hand"],
          ["lire le delta et N(d₂) dans la formule", "read the delta and N(d₂) in the formula"]]} />
      <ErrorBox error={error} />
      <Section kind="idea" title={tr("L'idée", "The idea")}>
        <P>{tr(
          "Un arbre à une période est trop grossier pour un vrai marché. On découpe donc les trois mois en de nombreuses petites périodes, en choisissant u et d pour que la dispersion des cours corresponde à la volatilité σ de l'action. À chaque nœud, on refait la réplication de la leçon 2, en remontant de l'échéance jusqu'à aujourd'hui. Plus l'arbre est fin, plus le prix se rapproche d'une limite, en oscillant d'abord d'un nombre de périodes à l'autre (le strike tombe tantôt sur un nœud, tantôt entre deux) : cette limite est la formule de Black et Scholes (1973).",
          "A one-period tree is too coarse for a real market. So we split the three months into many small periods, choosing u and d so that the spread of prices matches the stock's volatility σ. At every node we redo the replication of lesson 2, working back from expiry to today. The finer the tree, the closer the price gets to a limit, first oscillating from one number of periods to the next (the strike falls now on a node, now between two): that limit is the Black and Scholes (1973) formula.")}</P>
        <Card title={tr("Le prix de l'arbre converge vers Black-Scholes", "The tree price converges to Black-Scholes")}>
          {data ? <EChart option={option} height={260} ariaLabel={tr("Convergence de l'arbre binomial vers Black-Scholes", "Convergence of the binomial tree to Black-Scholes")} /> : <Skeleton height={260} />}
        </Card>
        {data && <P>{tr(
          `Avec 1 période l'arbre donne ${usd(data.tree[0].price)}, avec ${data.tree[data.tree.length - 1].steps} périodes ${usd(data.tree[data.tree.length - 1].price)}, et la formule ${usd(data.breakdown.price)}.`,
          `With 1 period the tree gives ${usd(data.tree[0].price)}, with ${data.tree[data.tree.length - 1].steps} periods ${usd(data.tree[data.tree.length - 1].price)}, and the formula ${usd(data.breakdown.price)}.`)}</P>}
      </Section>

      <Section kind="calc" title={tr("La formule, pas à pas, sur le vrai contrat", "The formula, step by step, on the real contract")}>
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

      <Section kind="lab" title={tr("À vous", "Your turn")}>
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

      <Recap points={[["Black-Scholes est la limite de l'arbre quand les périodes deviennent infiniment petites.", "Black-Scholes is the limit of the tree as the periods become infinitely small."],
        ["Prix du call = jambe action S e^(−qT) N(d₁) − jambe cash K e^(−rT) N(d₂).", "Call price = share leg S e^(−qT) N(d₁) − cash leg K e^(−rT) N(d₂)."],
        ["Tous les ingrédients s'observent, sauf la volatilité future σ.", "Every ingredient can be observed, except future volatility σ."]]}
        quiz={{ question: ["La volatilité σ passe de 15 % à 30 %, tout le reste égal. Le prix du call…", "Volatility σ goes from 15% to 30%, all else equal. The call's price…"],
          options: [["baisse : l'action est plus risquée", "falls: the stock is riskier"], ["ne change pas", "does not change"], ["augmente", "rises"]],
          answer: 2, explain: ["L'acheteur profite des grands mouvements à la hausse et ne subit pas ceux à la baisse, au-delà de la prime : plus de volatilité, c'est plus de valeur pour lui.", "The buyer gains from large upward moves and does not suffer the downward ones beyond the premium: more volatility means more value to him."] }} />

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
      <LessonHead index={3} question={["Quelle volatilité le marché met-il dans le prix d'une option ?", "What volatility does the market put into an option's price?"]}
        goals={[["retrouver la volatilité implicite par dichotomie", "find the implied volatility by bisection"],
          ["la comparer à la volatilité réalisée", "compare it with realised volatility"],
          ["lire le skew d'une échéance", "read the skew of one expiry"]]} />
      <ErrorBox error={error} />
      <Section kind="idea" title={tr("L'idée", "The idea")}>
        <P>{tr(
          "Dans la formule de Black-Scholes, un seul ingrédient ne s'observe pas : la volatilité future. Mais le prix de l'option, lui, s'observe. On renverse donc la question : quelle volatilité faut-il mettre dans la formule pour retrouver le prix coté ? C'est la volatilité implicite, celle que le marché « met » dans le prix. Les traders cotent d'ailleurs les options en volatilité plutôt qu'en dollars.",
          "In the Black-Scholes formula, only one ingredient cannot be observed: future volatility. But the option's price can. So we turn the question around: what volatility must go into the formula to give back the quoted price? That is the implied volatility, the one the market 'puts' into the price. Traders in fact quote options in volatility rather than in dollars.")}</P>
        <P>{tr(
          "Il n'existe pas de formule fermée pour l'obtenir, mais le prix d'un call augmente toujours avec la volatilité. On peut donc l'encadrer et resserrer l'encadrement, par dichotomie : on essaie le milieu, on regarde si le prix est trop haut ou trop bas, et on garde la bonne moitié.",
          "There is no closed formula for it, but a call's price always rises with volatility. So we can bracket it and tighten the bracket, by bisection: try the middle, see whether the price is too high or too low, and keep the right half.")}</P>
      </Section>

      <Section kind="calc" title={tr("Le calcul, pas à pas", "The calculation, step by step")}>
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
          `Après ${data.steps.length} essais, l'intervalle restant, moitié de celui de la dernière ligne, fait ${pct((data.steps[data.steps.length - 1].hi - data.steps[data.steps.length - 1].lo) / 2, 4)}, moins de 0,01 point : la volatilité implicite est ${pct(data.implied, 2)}. Chaque essai divise l'intervalle par deux, d'où la rapidité.`,
          `After ${data.steps.length} tries the remaining interval, half the one on the last row, is ${pct((data.steps[data.steps.length - 1].hi - data.steps[data.steps.length - 1].lo) / 2, 4)} wide, under 0.01 point: the implied volatility is ${pct(data.implied, 2)}. Each try halves the interval, hence the speed.`)}</P>}
        <Card title={tr("Le prix monte avec la volatilité : une seule σ redonne le prix coté", "The price rises with volatility: a single σ gives back the quoted price")}>
          {data ? <EChart option={priceOption} height={280} ariaLabel={tr("Prix du call selon la volatilité", "Call price by volatility")} /> : <Skeleton height={280} />}
        </Card>
      </Section>

      <Section kind="lab" title={tr("Ce que la volatilité implicite raconte", "What implied volatility tells")}>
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

      <Recap points={[["La volatilité implicite est la σ qui redonne le prix coté dans Black-Scholes.", "Implied volatility is the σ that gives back the quoted price in Black-Scholes."],
        ["Elle se trouve numériquement, par exemple par dichotomie, car le prix croît avec σ.", "It is found numerically, for instance by bisection, since the price rises with σ."],
        ["Elle change avec le strike : c'est le smile, un skew sur les indices actions.", "It changes with the strike: that is the smile, a skew on equity indices."]]}
        quiz={{ question: ["Sur le S&P 500, pourquoi les strikes bas ont-ils en général une volatilité implicite plus élevée ?", "On the S&P 500, why do low strikes usually carry a higher implied volatility?"],
          options: [["Une erreur d'arrondi dans la formule", "A rounding error in the formula"], ["La forte demande de puts qui protègent contre un krach", "Strong demand for puts that protect against a crash"], ["Les dividendes versés par l'indice", "The dividends paid by the index"]],
          answer: 1, explain: ["Les investisseurs paient cher la protection contre les fortes baisses : les puts de strike bas se négocient au-dessus de leur prix Black-Scholes à vol plate, ce qui relève leur volatilité implicite.", "Investors pay up for protection against large falls: low-strike puts trade above their flat-vol Black-Scholes price, which lifts their implied volatility."] }} />

      <LessonFooter index={3} further={[{ to: "/volatility", label: ["Le smile sur toutes les échéances", "The smile across expiries"] },
        { to: "/models/heston", label: ["Heston, un modèle qui produit un skew", "Heston, a model that produces a skew"] },
        { to: "/variance/prime", label: ["La prime de risque de variance", "The variance risk premium"] }]} />
    </article>
  );
}

// ----------------------------------------------------------------------------- lesson 5: the Greeks and the delta hedge

const GLOSSARY: { sym: string; name: string; def: string; says: Pair }[] = [
  { sym: "Δ", name: "delta", def: String.raw`\dfrac{\partial V}{\partial S}`, says: ["ce que gagne le call quand le sous-jacent monte de 1 $ ; c'est aussi le nombre d'actions de la couverture", "what the call gains when the underlying rises $1; it is also the number of shares in the hedge"] },
  { sym: "Γ", name: "gamma", def: String.raw`\dfrac{\partial^2 V}{\partial S^2}`, says: ["de combien le delta lui-même change quand le sous-jacent monte de 1 $", "how much the delta itself changes when the underlying rises $1"] },
  { sym: "ν", name: "vega", def: String.raw`\dfrac{\partial V}{\partial \sigma}`, says: ["ce que gagne le call si la volatilité monte d'un point", "what the call gains if volatility rises one point"] },
  { sym: "Θ", name: "theta", def: String.raw`\dfrac{\partial V}{\partial t}`, says: ["ce que le call perd en un jour si rien ne bouge", "what the call loses in one day if nothing moves"] },
  { sym: "ρ", name: "rho", def: String.raw`\dfrac{\partial V}{\partial r}`, says: ["ce que gagne le call si les taux montent d'un point", "what the call gains if rates rise one point"] },
];

function GreekChecks({ d }: { d: LearnGreeks }) {
  const g = d.greeks, c = d.contract;
  const by = (k: string) => d.checks.find((x) => x.greek === k)!;
  const rows: { sym: string; value: string; what: string; check: { predicted: number; actual: number } }[] = [
    { sym: "Δ", value: num(g.delta, 4), check: by("delta"),
      what: tr(`Le ${c.ticker} monte de 1 $ : prévision Δ + ½Γ`, `The ${c.ticker} rises $1: forecast Δ + ½Γ`) },
    { sym: "ν", value: num(g.vega, 4), check: by("vega"),
      what: tr(`La volatilité passe de ${pct(d.vol, 2)} à ${pct(d.vol + 0.01, 2)}`, `Volatility goes from ${pct(d.vol, 2)} to ${pct(d.vol + 0.01, 2)}`) },
    { sym: "Θ", value: num(g.theta, 4), check: by("theta"),
      what: tr("Un jour passe, rien d'autre ne bouge", "One day passes, nothing else moves") },
    { sym: "ρ", value: num(g.rho, 4), check: by("rho"),
      what: tr(`Le taux passe de ${pct(c.r, 2)} à ${pct(c.r + 0.01, 2)}`, `The rate goes from ${pct(c.r, 2)} to ${pct(c.r + 0.01, 2)}`) },
  ];
  return (
    <div className="table-wrap">
      <table className="data lesson-checks">
        <thead><tr>
          <th>{tr("Grecque", "Greek")}</th><th>{tr("Valeur", "Value")}</th><th>{tr("Scénario", "Scenario")}</th>
          <th>{tr("Prévision par la grecque", "Greek's forecast")}</th><th>{tr("Prix recalculé − prix", "Repriced − price")}</th>
        </tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.sym}>
              <th scope="row">{r.sym}</th><td>{r.value}</td><td className="lesson-checks-what">{r.what}</td>
              <td>{signed(r.check.predicted, 4)}</td><td className="strong">{signed(r.check.actual, 4)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function GreeksLesson() {
  const { data, error } = useQuery({ queryKey: ["learn", "greeks"], queryFn: () => learnApi.greeks() });
  const [view, setView] = useState<"delta" | "gamma">("delta");
  const [move, setMove] = useState(0.01);
  const c = data?.contract, g = data?.greeks, h = data?.hedge;
  const i = h ? Math.max(0, Math.min(h.moves.length - 1, Math.round((move - h.moves[0]) / (h.moves[1] - h.moves[0])))) : 0;

  const profileOption = useCallback((p: ChartPalette) => {
    if (!data) return {};
    return {
      legend: { top: 0 },
      grid: { top: 36, left: 56, right: 16, bottom: 44 },
      tooltip: { trigger: "axis", valueFormatter: (v: number) => num(v, view === "delta" ? 3 : 4) },
      xAxis: { type: "value", name: tr(`cours du ${data.contract.ticker}`, `${data.contract.ticker} price`), nameLocation: "middle", nameGap: 28,
        min: "dataMin", max: "dataMax", axisLabel: { formatter: (v: number) => num(v, 0) } },
      yAxis: { type: "value", name: view === "delta" ? "Δ" : "Γ" },
      series: data.profiles.map((pr, k) => ({
        type: "line", name: tr(`${pr.days} jours avant l'échéance`, `${pr.days} days to expiry`), showSymbol: false, color: p.series[k], lineStyle: { width: k === 0 ? 2.5 : 2 },
        data: data.spots.map((s, j) => [s, view === "delta" ? pr.delta[j] : pr.gamma[j]]),
        ...(k === 0 ? { markLine: { symbol: "none", silent: true, lineStyle: { color: p.muted, type: "dashed" }, label: { color: p.muted, formatter: "{b}", position: "insideEndTop" },
          data: [{ name: "K", xAxis: data.contract.strike }] } } : {}),
      })),
    };
  }, [data, view]);

  const hedgeOption = useCallback((p: ChartPalette) => {
    if (!h) return {};
    const be = h.breakeven_move;
    return {
      legend: { top: 0 },
      grid: { top: 36, left: 56, right: 16, bottom: 44 },
      tooltip: { trigger: "axis", valueFormatter: (v: number) => num(v, 3) },
      xAxis: { type: "value", name: tr("mouvement du sous-jacent sur la journée", "underlying move over the day"), nameLocation: "middle", nameGap: 28,
        min: "dataMin", max: "dataMax", axisLabel: { formatter: (v: number) => pct(v, 1) } },
      yAxis: { type: "value", name: "$" },
      series: [
        { type: "line", name: tr("Vendeur couvert, réévaluation complète", "Hedged seller, full revaluation"), showSymbol: false, color: p.series[0], lineStyle: { width: 2.5 },
          data: h.moves.map((m, j) => [m, h.hedged[j]]),
          markLine: { symbol: "none", silent: true, lineStyle: { color: p.muted, type: "dashed" }, label: { color: p.muted, formatter: "{b}", position: "insideEndTop" },
            data: [{ name: "−σ√dt", xAxis: -be }, { name: "+σ√dt", xAxis: be }, { yAxis: 0, name: "", lineStyle: { color: p.grid, type: "solid" }, label: { show: false } }] } },
        { type: "line", name: "½ΓS²(σ²dt − m²)", showSymbol: false, color: p.series[1], lineStyle: { width: 2, type: "dashed" },
          data: h.moves.map((m, j) => [m, h.approx[j]]) },
        { type: "scatter", name: tr("Votre mouvement", "Your move"), symbolSize: 11, color: p.series[0], z: 5, data: [[h.moves[i], h.hedged[i]]] },
      ],
    };
  }, [h, i]);

  return (
    <article className="lesson">
      <LessonHead index={4} question={["Comment le prix de l'option réagit-il au marché, et comment le vendeur se protège-t-il ?", "How does the option's price react to the market, and how does the seller protect himself?"]}
        goals={[["lire les grecques du call et les vérifier par un nouveau calcul de prix", "read the call's Greeks and check them by repricing"],
          ["construire une couverture en delta", "build a delta hedge"],
          ["expliquer l'échange entre gamma et theta", "explain the trade-off between gamma and theta"]]} />
      <ErrorBox error={error} />
      {c ? <ContractNote c={c} /> : <Skeleton height={110} />}

      <Section kind="idea" title={tr("L'idée", "The idea")}>
        <P>{tr(
          "Une banque qui vend ce call à un client ne veut pas parier sur le marché. Elle doit savoir de combien la valeur de l'option bouge quand chaque ingrédient bouge : le cours, la volatilité, le temps, le taux. Ces sensibilités sont les dérivées partielles du prix, et on les nomme par des lettres grecques.",
          "A bank that sells this call to a client does not want to bet on the market. It needs to know how much the option's value moves when each ingredient moves: the price, volatility, time, the rate. These sensitivities are the partial derivatives of the price, and they are named by Greek letters.")}</P>
        <dl className="lesson-glossary">
          {GLOSSARY.map((x) => (
            <div key={x.name}>
              <dt><span className="lesson-glossary-sym">{x.sym}</span> {x.name}</dt>
              <dd><Tex>{x.def}</Tex><span>{t(x.says)}</span></dd>
            </div>
          ))}
        </dl>
        <P>{tr(
          "La plus utile est le delta. Si le vendeur achète Δ actions pour chaque call vendu, un petit mouvement du cours fait gagner aux actions ce que perd l'option : sa position ne dépend plus de la direction du marché. C'est la couverture en delta, la réplication de la leçon 2 refaite en continu.",
          "The most useful is the delta. If the seller buys Δ shares for every call sold, a small move in the price makes the shares gain what the option loses: the position no longer depends on the market's direction. That is the delta hedge, the replication of lesson 2 redone continuously.")}</P>
      </Section>

      <Section kind="calc" title={tr("Les grecques du vrai contrat, vérifiées", "The real contract's Greeks, checked")}>
        {data && g && c ? (
          <>
            <P>{tr(
              `Au prix Black-Scholes de ${usd(data.price)} (volatilité réalisée ${pct(data.vol, 2)}), le call a un delta de ${num(g.delta, 3)} et un gamma de ${num(g.gamma, 4)}. Une grecque est une prévision : on la vérifie en recalculant le prix complet après chaque scénario.`,
              `At the Black-Scholes price of ${usd(data.price)} (realised volatility ${pct(data.vol, 2)}), the call has a delta of ${num(g.delta, 3)} and a gamma of ${num(g.gamma, 4)}. A Greek is a forecast: we check it by recomputing the full price after each scenario.`)}</P>
            <GreekChecks d={data} />
            <P>{tr(
              `Pour le cours, la prévision au premier ordre serait Δ = ${num(g.delta, 4)} ; le gamma ajoute ½Γ = ${num(g.gamma / 2, 4)}, car le delta grandit pendant que le cours monte. Le theta est négatif : à marché inchangé, l'option perd ${usd(-g.theta, 3)} par jour. C'est la valeur temps qui s'écoule.`,
              `For the price, the first-order forecast would be Δ = ${num(g.delta, 4)}; gamma adds ½Γ = ${num(g.gamma / 2, 4)}, because the delta grows while the price rises. Theta is negative: with the market unchanged, the option loses ${usd(-g.theta, 3)} a day. That is time value running out.`)}</P>
          </>
        ) : <Skeleton height={260} />}
      </Section>

      <Section kind="lab" title={tr("À vous : le delta bouge", "Your turn: the delta moves")}>
        <P>{tr(
          "Le delta n'est pas fixe. Loin sous le strike, le call ne réagit presque pas (Δ proche de 0) ; loin au-dessus, il bouge comme l'action (Δ proche de 1). La transition se fait autour du strike, d'autant plus brutalement que l'échéance approche : c'est là que le gamma est le plus fort, et que la couverture doit être ajustée le plus souvent.",
          "The delta is not fixed. Far below the strike, the call barely reacts (Δ near 0); far above, it moves like the stock (Δ near 1). The switch happens around the strike, more abruptly as expiry nears: that is where gamma is largest, and where the hedge must be adjusted most often.")}</P>
        <div className="lesson-controls">
          <Segmented value={view} onChange={setView} options={[{ value: "delta", label: "Delta" }, { value: "gamma", label: "Gamma" }]} />
        </div>
        <Card>{data ? <EChart option={profileOption} height={300} ariaLabel={tr("Delta et gamma du call selon le cours", "Call delta and gamma by price")} /> : <Skeleton height={300} />}</Card>
      </Section>

      <Section kind="lab" title={tr("À vous : une journée du vendeur couvert", "Your turn: one day for the hedged seller")}>
        <P>{tr(
          "Le vendeur a vendu le call et acheté Δ actions. Choisissez le mouvement du sous-jacent sur la journée : on recalcule l'option un jour plus tard et on compte ce que gagne ou perd chaque position.",
          "The seller has sold the call and bought Δ shares. Pick the underlying's move over the day: the option is repriced one day later and we count what each position makes or loses.")}</P>
        <label className="lesson-slider">
          <span>{tr("Mouvement sur la journée", "Move over the day")} m = <b className="num">{signed(move, 1, true)}</b>{c && <span className="muted"> ({signed(move * c.spot, 2)} $)</span>}</span>
          <input type="range" min={-0.03} max={0.03} step={0.001} value={move} onChange={(e) => setMove(Number(e.target.value))} />
        </label>
        {h && (
          <div className="grid cols-3">
            <Stat label={tr("Vendeur non couvert", "Naked seller")} value={signed(h.naked[i], 3)} foot={tr("$ par call vendu", "$ per call sold")} />
            <Stat label={tr("Vendeur couvert en delta", "Delta-hedged seller")} value={signed(h.hedged[i], 3)} foot={tr("réévaluation complète", "full revaluation")} />
            <Stat label={tr("Approximation gamma-theta", "Gamma-theta approximation")} value={signed(h.approx[i], 3)} foot="½ΓS²(σ²dt − m²)" />
          </div>
        )}
        <Card>{h ? <EChart option={hedgeOption} height={300} ariaLabel={tr("P&L d'une journée du vendeur couvert selon le mouvement", "One-day P&L of the hedged seller by move")} /> : <Skeleton height={300} />}</Card>
        <P>{tr(
          "La couverture enlève l'essentiel du risque : non couvert, le vendeur perd ou gagne des dollars à chaque mouvement ; couvert, il risque beaucoup moins (ce que montre le graphique, d'un bout à l'autre du curseur). Ce qui reste a une forme précise. Sur un pas de temps dt, si le cours bouge de m, le vendeur couvert gagne à peu près",
          "The hedge removes most of the risk: naked, the seller loses or makes dollars on every move; hedged, much less is at stake (as the chart shows across the slider). What remains has a precise shape. Over a time step dt, if the price moves by m, the hedged seller makes roughly")}</P>
        <Tex block>{String.raw`\text{P\&L} \approx \tfrac12\,\Gamma\,S^2\left(\sigma^2\,dt - m^2\right), \qquad |m| = \sigma\sqrt{dt}${h && c ? ` = ${tx(h.breakeven_move * 100, 2)}\\,\\%` : ""}\ \text{${tr("au point mort", "at break-even")}}`}</Tex>
        {h && c && <P>{tr(
          `Si le ${c.ticker} bouge de moins de ${pct(h.breakeven_move, 2)} (soit ${usd(h.breakeven_move * c.spot)}), le vendeur gagne de l'argent ; au-delà, dans un sens comme dans l'autre, le gamma lui coûte plus que le temps ne lui rapporte. Sans mouvement, il gagne ${usd(h.hedged[(h.moves.length - 1) / 2], 3)} : le theta de l'option (${usd(h.theta_income, 3)}) moins le portage de sa couverture (${usd(-h.carry, 3)}), c'est-à-dire l'intérêt sur l'argent emprunté pour acheter les Δ actions, net de leur dividende et de la prime placée. Vendre une option couverte, c'est parier que la volatilité réalisée sera plus faible que celle du prix : c'est le pont avec la volatilité implicite de la leçon 4.`,
          `If the ${c.ticker} moves less than ${pct(h.breakeven_move, 2)} (${usd(h.breakeven_move * c.spot)}), the seller makes money; beyond that, either way, gamma costs him more than time brings. With no move he makes ${usd(h.hedged[(h.moves.length - 1) / 2], 3)}: the option's theta (${usd(h.theta_income, 3)}) minus the carry of his hedge (${usd(-h.carry, 3)}), that is the interest on the money borrowed to buy the Δ shares, net of their dividend and of the invested premium. Selling a hedged option is a bet that realised volatility will be lower than the one in the price: that is the bridge with lesson 4's implied volatility.`)}</P>}
      </Section>

      <Recap points={[["Le delta est la sensibilité au cours et le nombre d'actions de la couverture.", "Delta is the sensitivity to the price and the number of shares in the hedge."],
        ["Le gamma mesure la vitesse du delta : il culmine à la monnaie, près de l'échéance.", "Gamma measures how fast the delta moves: it peaks at the money, near expiry."],
        ["Couvert en delta, le vendeur gagne si |m| < σ√dt et perd au-delà : P&L ≈ ½ΓS²(σ²dt − m²), soit le theta moins le portage de la couverture quand m = 0.", "Delta-hedged, the seller makes money if |m| < σ√dt and loses beyond: P&L ≈ ½ΓS²(σ²dt − m²), which is the theta minus the carry of the hedge when m = 0."]]}
        quiz={{ question: ["Un vendeur de call couvert en delta voit le SPY ne pas bouger de la journée. Il…", "A delta-hedged call seller sees the SPY not move all day. He…"],
          options: [["perd de l'argent", "loses money"], ["gagne de l'argent", "makes money"], ["ne gagne ni ne perd", "neither makes nor loses"]],
          answer: 1, explain: ["Avec m = 0, le P&L vaut ½ΓS²σ²dt > 0 : l'option qu'il a vendue a perdu de la valeur temps (le theta). Le financement de sa couverture lui en reprend une partie, et aucun mouvement n'est venu reprendre le reste.", "With m = 0 the P&L is ½ΓS²σ²dt > 0: the option he sold lost time value (the theta). Financing his hedge takes back part of it, and no move came to take back the rest."] }} />

      <LessonFooter index={4} further={[{ to: "/methods/grecques", label: ["Les grecques de tous les pricers", "The Greeks of every pricer"] },
        { to: "/theory/couverture", label: ["La couverture en delta sur des trajectoires simulées", "Delta hedging on simulated paths"] },
        { to: "/options", label: ["Le pricer d'options vanille", "The vanilla option pricer"] }]} />
    </article>
  );
}


// ----------------------------------------------------------------------------- lesson 6: rates

const MATURITIES = [2, 10, 30] as const;
const bp = (x: number) => tr(`${signed(x * 1e4, 0)} pb`, `${signed(x * 1e4, 0)} bp`);
const tenorLabel = (t: number) => (t < 1 ? tr(`${Math.round(t * 12)} mois`, `${Math.round(t * 12)}M`) : tr(`${num(t, 0)} an${t >= 2 ? "s" : ""}`, `${num(t, 0)}Y`));

/** The curve the lesson follows, said in facts, like the option contract. */
function CurveNote({ d }: { d: { asof: string; source: string; pillars: { tenor: number; par: number }[] } }) {
  const at = (t: number) => d.pillars.find((p) => Math.abs(p.tenor - t) < 1e-6)?.par;
  return (
    <aside className="lesson-contract" aria-label={tr("La courbe suivie", "The curve followed")}>
      <p className="lesson-contract-title">
        {tr("La courbe suivie : les rendements au pair du Trésor américain", "The curve followed: US Treasury par yields")}
        <span className="muted">{tr(`, publiés le ${fmtDate(d.asof)}`, `, published on ${fmtDate(d.asof)}`)}</span>
      </p>
      <dl className="lesson-facts">
        {[0.25, 2, 10, 30].map((t) => (
          <div key={t}><dt>{tenorLabel(t)}</dt><dd className="num">{pct(at(t), 2)}</dd></div>
        ))}
      </dl>
      <p className="lesson-asof">{tr("Source : ", "Source: ")}{d.source === "Treasury" ? "U.S. Department of the Treasury, Daily Treasury Par Yield Curve Rates" : d.source}</p>
    </aside>
  );
}

export function RatesLesson() {
  const [maturity, setMaturity] = useState<number>(10);
  const [shift, setShift] = useState(0.01);
  const { data, error, isFetching } = useQuery({ queryKey: ["learn", "rates", maturity], queryFn: () => learnApi.rates(maturity), placeholderData: keepPreviousData });
  const b = data?.bond, boot = data?.bootstrap;
  const i = data ? Math.max(0, Math.min(data.shifts.length - 1, Math.round((shift - data.shifts[0]) / (data.shifts[1] - data.shifts[0])))) : 0;

  const curveOption = useCallback((p: ChartPalette) => {
    if (!data) return {};
    return {
      legend: { top: 0 },
      grid: { top: 36, left: 52, right: 16, bottom: 44 },
      tooltip: { trigger: "axis", valueFormatter: (v: number) => pct(v, 2) },
      xAxis: { type: "value", name: tr("maturité (années)", "maturity (years)"), nameLocation: "middle", nameGap: 28, min: 0, max: 30 },
      yAxis: { type: "value", scale: true, axisLabel: { formatter: (v: number) => pct(v, 1) } },
      series: [
        { type: "scatter", name: tr("Rendements au pair publiés", "Published par yields"), symbolSize: 8, color: p.series[1], data: data.pillars.map((x) => [x.tenor, x.par]) },
        { type: "line", name: tr("Taux zéro (bootstrap)", "Zero rates (bootstrap)"), showSymbol: false, color: p.series[0], lineStyle: { width: 2.5 }, data: data.grid.map((t, j) => [t, data.zero[j]]) },
        { type: "line", name: tr("Taux forward", "Forward rates"), showSymbol: false, color: p.series[2] ?? p.muted, lineStyle: { width: 1.5, type: "dashed" },
          data: data.grid.map((t, j) => [t, data.forward[j]]).filter((x) => x[1] != null) },
      ],
    };
  }, [data]);

  const priceOption = useCallback((p: ChartPalette) => {
    if (!data) return {};
    return {
      legend: { top: 0 },
      grid: { top: 36, left: 52, right: 16, bottom: 44 },
      tooltip: { trigger: "axis", valueFormatter: (v: number) => num(v, 2) },
      xAxis: { type: "value", name: tr("variation du rendement", "change in yield"), nameLocation: "middle", nameGap: 28, min: "dataMin", max: "dataMax",
        axisLabel: { formatter: (v: number) => bp(v) } },
      yAxis: { type: "value", scale: true, name: tr("prix", "price") },
      series: [
        { type: "line", name: tr("Prix recalculé", "Repriced"), showSymbol: false, color: p.series[0], lineStyle: { width: 2.5 }, data: data.shifts.map((s, j) => [s, data.full[j]]) },
        { type: "line", name: tr("Duration seule", "Duration only"), showSymbol: false, color: p.series[1], lineStyle: { width: 2, type: "dashed" }, data: data.shifts.map((s, j) => [s, data.duration_approx[j]]) },
        { type: "scatter", name: tr("Votre scénario", "Your scenario"), symbolSize: 11, color: p.series[0], z: 5, data: [[data.shifts[i], data.full[i]]] },
      ],
    };
  }, [data, i]);

  const flows = b?.cashflows ?? [];
  return (
    <article className="lesson">
      <LessonHead index={5} question={["Combien vaut aujourd'hui un dollar reçu dans dix ans, et que perd une obligation quand les taux montent ?", "What is a dollar received in ten years worth today, and what does a bond lose when rates rise?"]}
        goals={[["actualiser un flux futur avec un facteur d'actualisation", "discount a future cash flow with a discount factor"],
          ["construire la courbe des taux à partir des rendements publiés (le bootstrap)", "build the rate curve from published yields (bootstrapping)"],
          ["mesurer le risque d'une obligation avec sa duration", "measure a bond's risk with its duration"]]} />
      <ErrorBox error={error} />
      {data ? <CurveNote d={data} /> : <Skeleton height={110} />}

      <Section kind="idea" title={tr("L'idée", "The idea")}>
        <P>{tr(
          "Un dollar reçu dans dix ans vaut moins qu'un dollar aujourd'hui : placé sans risque, le dollar d'aujourd'hui aura rapporté des intérêts d'ici là. Ce qu'il vaut aujourd'hui est son facteur d'actualisation P(0, T), lié au taux zéro r(T) de cette maturité (en composition continue, la convention du moteur). Toutes les leçons précédentes l'utilisaient déjà : c'est le e^(−rT) de Black-Scholes.",
          "A dollar received in ten years is worth less than a dollar today: invested without risk, today's dollar will have earned interest by then. What it is worth today is its discount factor P(0, T), tied to the zero rate r(T) of that maturity (continuously compounded, the engine's convention). Every earlier lesson already used it: it is the e^(−rT) of Black-Scholes.")}</P>
        <Tex block>{String.raw`P(0,T) = e^{-r(T)\,T}, \qquad \text{${tr("prix d'une obligation", "bond price")}} = \sum_i \text{CF}_i \; P(0, t_i)`}</Tex>
        <P>{tr(
          "Le problème : le marché ne publie pas ces taux zéro. Le Trésor américain publie chaque jour des rendements au pair, c'est-à-dire, pour chaque maturité, le coupon c qu'il faudrait verser deux fois par an pour qu'une obligation vaille exactement 100. Il faut donc remonter des rendements au pair aux facteurs d'actualisation, une maturité après l'autre : c'est le bootstrap.",
          "The catch: the market does not publish those zero rates. Every day the US Treasury publishes par yields: for each maturity, the coupon c, paid twice a year, that would make a bond worth exactly 100. So we must work back from par yields to discount factors, one maturity after another: that is bootstrapping.")}</P>
        <Tex block>{String.raw`\frac{c}{2}\sum_{i} P(0, t_i) + P(0, T) = 1 \qquad (t_i = 0{,}5;\ 1;\ \dots;\ T)`}</Tex>
      </Section>

      <Section kind="calc" title={tr("Le calcul : les deux premiers barreaux du bootstrap", "The calculation: the first two rungs of the bootstrap")}>
        {boot ? (
          <>
            <Steps rows={[
              { what: tr("Bon à 6 mois : taux simple, un seul flux", "6-month bill: simple rate, a single flow"), formula: String.raw`P(0;\,0{,}5) = \dfrac{1}{1 + ${tx(boot.r6, 4)} \times 0{,}5}`, value: num(boot.df6, 6) },
              { what: tr("Obligation à 1 an au pair : deux coupons", "1-year par bond: two coupons"), formula: String.raw`\tfrac{c}{2}\,P(0;\,0{,}5) + \left(1 + \tfrac{c}{2}\right) P(0;\,1) = 1, \quad c = ${tx(boot.c1, 4)}`, value: "" },
              { what: tr("On isole le seul inconnu", "Isolate the only unknown"), formula: String.raw`P(0;\,1) = \dfrac{1 - ${tx(boot.c1 / 2, 4)} \times ${tx(boot.df6, 6)}}{1 + ${tx(boot.c1 / 2, 4)}}`, value: num(boot.df1, 6) },
              { what: tr("Taux zéro à 1 an", "1-year zero rate"), formula: String.raw`r(1) = -\ln P(0;\,1)`, value: pct(-Math.log(boot.df1), 3) },
              { what: tr("Le moteur trouve la même chose", "The engine finds the same"), formula: String.raw`P(0;\,1)\ \text{${tr("de la courbe", "from the curve")}}`, value: num(boot.df1_curve, 6), strong: true },
            ]} />
            <P>{tr(
              "À partir de 2 ans, certaines dates de coupon tombent entre deux maturités publiées : on y interpole les facteurs d'actualisation, et l'on résout numériquement l'équation au pair, pilier après pilier. Voici le résultat pour toute la courbe du jour :",
              "From 2 years on, some coupon dates fall between two published maturities: the discount factors are interpolated there, and the par equation is solved numerically, pillar after pillar. Here is the result for the whole curve of the day:")}</P>
          </>
        ) : data ? null : <Skeleton height={220} />}
        {data && (
          <div className="table-wrap">
            <table className="data">
              <thead><tr><th>{tr("Maturité", "Maturity")}</th><th>{tr("Rendement au pair publié", "Published par yield")}</th><th>P(0, T)</th><th>{tr("Taux zéro r(T)", "Zero rate r(T)")}</th></tr></thead>
              <tbody>
                {data.pillars.map((x) => (
                  <tr key={x.tenor}><td>{tenorLabel(x.tenor)}</td><td>{pct(x.par, 2)}</td><td>{num(x.df, 5)}</td><td className="strong">{pct(x.zero, 3)}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <Card title={tr("La courbe des taux du jour", "The day's rate curve")}>
          {data ? <EChart option={curveOption} height={280} ariaLabel={tr("Rendements au pair, taux zéro et forwards", "Par yields, zero and forward rates")} /> : <Skeleton height={280} />}
        </Card>
        <P>{tr(
          "Le taux forward est le taux d'un prêt entre deux dates futures, fixé aujourd'hui. Quand la courbe des taux zéro monte, les forwards sont au-dessus : ils portent la hausse attendue.",
          "The forward rate is the rate of a loan between two future dates, fixed today. When the zero curve rises, forwards sit above it: they carry the expected rise.")}</P>
      </Section>

      <Section kind="calc" title={tr("Une obligation au pair, flux par flux", "A par bond, flow by flow")}>
        <div className="lesson-controls">
          <Segmented value={maturity} onChange={setMaturity} options={MATURITIES.map((m) => ({ value: m, label: tr(`${m} ans`, `${m} years`) }))} />
        </div>
        {b ? (
          <>
            <P>{tr(
              `Une obligation du Trésor à ${b.maturity} ans qui verse le rendement au pair du jour, ${pct(b.coupon, 2)} par an, soit ${num(b.coupon * 50, 3)} tous les six mois pour 100 de nominal, et 100 à l'échéance. On actualise chaque flux sur la courbe :`,
              `A ${b.maturity}-year Treasury paying the day's par yield, ${pct(b.coupon, 2)} a year, i.e. ${num(b.coupon * 50, 3)} every six months per 100 of face value, and 100 at maturity. Each flow is discounted on the curve:`)}</P>
            <div className="table-wrap" style={{ maxHeight: 320, overflowY: "auto" }}>
              <table className="data">
                <thead><tr><th>{tr("Date (années)", "Date (years)")}</th><th>{tr("Flux", "Cash flow")}</th><th>P(0, t)</th><th>{tr("Valeur actuelle", "Present value")}</th></tr></thead>
                <tbody>
                  {flows.map((f) => <tr key={f.t}><td>{num(f.t, 1)}</td><td>{num(f.amount, 3)}</td><td>{num(f.df, 5)}</td><td className="strong">{num(f.pv, 3)}</td></tr>)}
                </tbody>
              </table>
            </div>
            <P>{tr(
              `La somme des ${flows.length} valeurs actuelles donne ${num(b.price, 4)} : l'obligation vaut bien 100, puisque le coupon est le rendement au pair que la courbe a été construite pour respecter.`,
              `The sum of the ${flows.length} present values is ${num(b.price, 4)}: the bond is indeed worth 100, since its coupon is the par yield the curve was built to match.`)}</P>
          </>
        ) : <Skeleton height={260} />}
      </Section>

      <Section kind="lab" title={tr("À vous : les taux bougent", "Your turn: rates move")}>
        <P>{tr(
          "Quand les rendements montent, les flux futurs valent moins et le prix baisse. La duration modifiée dit de combien, au premier ordre : une duration de 8 signifie environ −8 % de prix pour +1 point de rendement. Déplacez le rendement et comparez la prévision au prix recalculé.",
          "When yields rise, future flows are worth less and the price falls. Modified duration says by how much, to first order: a duration of 8 means about −8% of price for +1 point of yield. Move the yield and compare the forecast with the repriced bond.")}</P>
        <Tex block>{String.raw`\frac{\Delta P}{P} \approx -D_{\text{mod}}\,\Delta y + \tfrac12\,C\,(\Delta y)^2${b ? `, \\qquad D_{\\text{mod}} = ${tx(b.modified_duration, 2)},\\ C = ${tx(b.convexity, 1)}` : ""}`}</Tex>
        <label className="lesson-slider">
          <span>{tr("Variation du rendement", "Change in yield")} Δy = <b className="num">{bp(shift)}</b></span>
          <input type="range" min={-0.03} max={0.03} step={0.001} value={shift} onChange={(e) => setShift(Number(e.target.value))} />
        </label>
        {data && (
          <div className="grid cols-3">
            <Stat label={tr("Prix recalculé", "Repriced")} value={num(data.full[i], 3)} foot={signed(data.full[i] - (b?.price ?? 100), 3)} busy={isFetching} />
            <Stat label={tr("Prévision par la duration", "Duration forecast")} value={num(data.duration_approx[i], 3)} foot={tr("toujours sous le vrai prix", "always below the true price")} busy={isFetching} />
            <Stat label={tr("Duration et convexité", "Duration and convexity")} value={num(data.convexity_approx[i], 3)} foot={tr("presque exact", "almost exact")} busy={isFetching} />
          </div>
        )}
        <Card>{data ? <EChart option={priceOption} height={300} ariaLabel={tr("Prix de l'obligation selon le rendement", "Bond price by yield")} /> : <Skeleton height={300} />}</Card>
        <P>{tr(
          "La courbe du prix est bombée : c'est la convexité. La droite de la duration reste toujours en dessous, si bien que le détenteur perd moins que prévu quand les taux montent et gagne plus que prévu quand ils baissent. Changez la maturité ci-dessus : plus l'obligation est longue, plus elle est sensible.",
          "The price curve is bowed: that is convexity. The duration line always stays below it, so the holder loses less than forecast when rates rise and gains more than forecast when they fall. Change the maturity above: the longer the bond, the more sensitive it is.")}</P>
        {data && data.compare.length > 0 && (
          <div className="table-wrap">
            <table className="data">
              <thead><tr><th>{tr("Obligation au pair", "Par bond")}</th><th>{tr("Coupon", "Coupon")}</th><th>{tr("Duration modifiée", "Modified duration")}</th><th>{tr("Variation du prix si +100 pb", "Price change at +100 bp")}</th></tr></thead>
              <tbody>
                {data.compare.map((x) => (
                  <tr key={x.maturity}><td>{tr(`${x.maturity} ans`, `${x.maturity} years`)}</td><td>{pct(x.coupon, 2)}</td><td>{num(x.modified_duration, 2)}</td><td className="strong">{signed(x.change_100bp, 2)}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>

      <Recap points={[["Un flux reçu en T vaut aujourd'hui CF × P(0, T), avec P(0, T) = e^(−r(T) T).", "A flow received at T is worth CF × P(0, T) today, with P(0, T) = e^(−r(T) T)."],
        ["Le marché publie des rendements au pair ; le bootstrap en tire les facteurs d'actualisation, une maturité après l'autre.", "The market publishes par yields; bootstrapping turns them into discount factors, one maturity after another."],
        ["Le prix baisse d'environ D_mod × Δy quand les taux montent ; la convexité corrige ce chiffre en faveur du détenteur.", "The price falls by about D_mod × Δy when rates rise; convexity corrects that figure in the holder's favour."]]}
        quiz={{ question: ["Les rendements montent tous d'un point. Quelle obligation au pair perd le plus ?", "All yields rise one point. Which par bond loses the most?"],
          options: [["Celle à 2 ans", "The 2-year"], ["Celle à 10 ans", "The 10-year"], ["Celle à 30 ans", "The 30-year"]],
          answer: 2, explain: ["Sa duration est la plus longue : ses flux sont les plus lointains, donc les plus touchés par l'actualisation. Le tableau ci-dessus donne la perte pour chacune.", "Its duration is the longest: its flows are the furthest away, so the most affected by discounting. The table above gives the loss for each."] }} />

      <LessonFooter index={5} further={[{ to: "/rates", label: ["Les courbes de taux et les obligations", "Rate curves and bonds"] },
        { to: "/rates/rfr", label: ["€STR, SOFR et la courbe OIS", "€STR, SOFR and the OIS curve"] },
        { to: "/rates-fx/callable", label: ["Les obligations callables", "Callable bonds"] }]} />
    </article>
  );
}

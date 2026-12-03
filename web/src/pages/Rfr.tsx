import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { rfrApi, type OISRequest, type RfrFutureRow, type RfrFuturesRequest, type RfrIndex } from "../api/client";
import { EChart } from "../components/EChart";
import { ProvenancePanel } from "../components/ProvenancePanel";
import { RatesNav } from "../components/RatesNav";
import { Card, Check, ErrorBox, InfoBox, NumberField, Segmented, Skeleton, Stat } from "../components/ui";
import { money, num, pct, signedMoney } from "../lib/format";
import { useDebounced } from "../lib/hooks";
import { locale, tr } from "../lib/i18n";
import type { ChartPalette } from "../lib/theme";

/** Overnight rates after LIBOR: €STR and SOFR fixings, compounded averages recomputed, OIS, overnight futures, fallbacks. */

const GRID = { left: 8, right: 18, top: 56, bottom: 26, containLabel: true };
const INDICES = [{ value: "ESTR" as RfrIndex, label: "€STR" }, { value: "SOFR" as RfrIndex, label: "SOFR" }];
const NAME: Record<RfrIndex, string> = { ESTR: "€STR", SOFR: "SOFR" };
const CCY: Record<RfrIndex, string> = { ESTR: "EUR", SOFR: "USD" };
const at = (iso: string) => new Date(`${iso}T12:00:00Z`);
const day = (iso: string) => at(iso).toLocaleDateString(locale(), { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const nbp = (x: number | null | undefined, d = 2) => (x == null ? "—" : `${num(x * 1e4, d)} bp`);
const WRAP = { textAlign: "left" as const, whiteSpace: "normal" as const, minWidth: 240 };
// the published average shown on the chart: 3 months (ECB) or 90 days (New York Fed)
const MAIN: Record<RfrIndex, string> = { ESTR: "3M", SOFR: "90D" };
const KIND_LABEL: Record<string, [string, string]> = {
  "1M": ["1 mois", "1 month"], "3M": ["3 mois", "3 months"], "6M": ["6 mois", "6 months"],
  "30D": ["30 jours", "30 days"], "90D": ["90 jours", "90 days"], "180D": ["180 jours", "180 days"],
};
const kindLabel = (k: string) => (KIND_LABEL[k] ? tr(...KIND_LABEL[k]) : k);

function Head() {
  return (
    <>
      <div className="page-head"><div>
        <h1 className="page-title">{tr("€STR, SOFR et OIS", "€STR, SOFR and OIS")}</h1>
        <div className="page-sub">{tr(
          "Les taux au jour le jour qui ont remplacé le LIBOR : fixings publiés, moyennes composées recalculées et comparées aux valeurs officielles, swaps OIS, futures 1M et 3M avec leur ajustement de convexité, spreads de fallback ISDA.",
          "The overnight rates that replaced LIBOR: published fixings, compounded averages recomputed and checked against the official values, OIS swaps, 1M and 3M futures with their convexity adjustment, ISDA fallback spreads.")}</div>
      </div></div>
      <RatesNav />
    </>
  );
}

export default function RfrPage() {
  const [index, setIndex] = useState<RfrIndex>("ESTR");
  return (
    <>
      <Head />
      <div className="grid">
        <p className="explainer" style={{ margin: 0 }}>
          {tr(<>
            Un taux variable post-LIBOR n'est connu qu'à la <b>fin</b> de sa période : on compose chaque jour le taux au jour le jour publié,
            1 + δ·r = Π(1 + δ<sub>d</sub>·r<sub>d</sub>). Le fixing du vendredi court jusqu'au lundi, soit trois jours. La BCE (€STR) et la Fed de
            New York (SOFR) publient chaque jour ces moyennes composées et un index cumulé : la page les recalcule à partir des fixings et
            affiche l'écart.
          </>, <>
            A post-LIBOR floating rate is only known at the <b>end</b> of its period: the published overnight rate is compounded day by day,
            1 + δ·r = Π(1 + δ<sub>d</sub>·r<sub>d</sub>). Friday's fixing runs to Monday, three days. The ECB (€STR) and the New York Fed (SOFR)
            publish these compounded averages and a cumulative index every day: the page recomputes them from the fixings and shows the gap.
          </>)}
        </p>
        <div style={{ maxWidth: 260 }}><Segmented label={tr("Taux au jour le jour", "Overnight rate")} value={index} onChange={setIndex} options={INDICES} /></div>
        <Fixings index={index} />
        <OISBlock index={index} />
        <Futures index={index} />
        <Conventions />
      </div>
    </>
  );
}

// ----------------------------------------------------------------------------- fixings

function Fixings({ index }: { index: RfrIndex }) {
  const { data, error, isFetching } = useQuery({ queryKey: ["rfr-fixings", index], queryFn: () => rfrApi.fixings(index), retry: false });
  const main = MAIN[index];
  const avg = data?.averages[main];
  const kinds = data ? Object.keys(data.averages) : [];
  const worst = data ? Math.max(0, ...Object.values(data.worst)) : undefined;

  const option = useCallback((p: ChartPalette) => {
    const cutoff = avg?.dates[0] ?? "";
    const fx = data ? data.dates.map((d, i) => [d, data.rates[i]] as [string, number]).filter(([d]) => d >= cutoff) : [];
    return {
      legend: {}, grid: GRID, tooltip: { trigger: "axis", valueFormatter: (v: number) => pct(v, 4) },
      xAxis: { type: "time" },
      yAxis: { type: "value", scale: true, axisLabel: { formatter: (v: number) => pct(v, 2) } },
      series: data && avg ? [
        { type: "line", step: "end", name: tr(`${NAME[index]} quotidien`, `Daily ${NAME[index]}`), color: p.muted, symbol: "none", lineStyle: { width: 1.2 }, data: fx },
        { type: "line", name: tr(`Moyenne ${kindLabel(main)} publiée`, `Published ${kindLabel(main)} average`), color: p.series[0], symbol: "none", lineStyle: { width: 4, opacity: 0.35 }, data: avg.dates.map((d, i) => [d, avg.published[i]]) },
        { type: "line", name: tr(`Moyenne ${kindLabel(main)} recalculée`, `Recomputed ${kindLabel(main)} average`), color: p.series[1], symbol: "none", lineStyle: { width: 1.4, type: "dashed" }, data: avg.dates.map((d, i) => [d, avg.recomputed[i]]) },
      ] : [],
    };
  }, [data, avg, index, main]);

  return (
    <>
      <h2 className="section-title">{tr("Fixings et moyennes composées", "Fixings and compounded averages")}</h2>
      <ErrorBox error={error} />
      <div className="grid cols-4">
        <Stat label={tr(`Dernier ${NAME[index]}`, `Last ${NAME[index]}`)} value={pct(data?.last.rate, 3)} foot={data ? tr(`Pour le ${day(data.last.date)}`, `For ${day(data.last.date)}`) : undefined} busy={isFetching} />
        <Stat label={tr("Historique", "History")} value={data ? num(data.count, 0) : "—"} foot={data ? tr(`Fixings depuis le ${day(data.dates[0])}`, `Fixings since ${day(data.dates[0])}`) : undefined} busy={isFetching} />
        <Stat label={tr("Écart maximal publié / recalculé", "Largest published / recomputed gap")} value={nbp(worst, 4)} foot={tr("Valeurs publiées arrondies à 5 décimales (en %)", "Published values rounded to 5 decimals (in %)")} busy={isFetching} />
        <Stat label={tr("Index sur un an", "Index over a year")} value={data?.index_ratio ? num(data.index_ratio.recomputed, 8) : "—"}
          foot={data?.index_ratio ? tr(`Publié : ${num(data.index_ratio.published, 8)}`, `Published: ${num(data.index_ratio.published, 8)}`) : undefined} busy={isFetching} />
      </div>
      <Card title={tr(`${NAME[index]} et sa moyenne composée sur ${kindLabel(main)}, deux ans`, `${NAME[index]} and its ${kindLabel(main)} compounded average, two years`)}>
        {data ? <EChart option={option} height={320} ariaLabel={tr("Fixings quotidiens et moyenne composée publiée et recalculée", "Daily fixings and the published and recomputed compounded average")} /> : <Skeleton height={300} />}
      </Card>
      <Card title={tr("Dix dernières publications", "Last ten publications")} flush>
        {data ? (
          <div className="table-wrap"><table className="data">
            <thead><tr><th>{tr("Date", "Date")}</th>{kinds.map((k) => <th key={k}>{kindLabel(k)} {tr("(départ, publié, recalculé)", "(start, published, recomputed)")}</th>)}</tr></thead>
            <tbody>{data.recent.map((r) => (
              <tr key={r.date}><td className="strong">{day(r.date)}</td>
                {kinds.map((k) => {
                  const v = r[k];
                  return <td key={k}>{v && typeof v !== "string" ? <>{day(v.start)} · {pct(v.published, 5)} · <span className="muted">{pct(v.recomputed, 5)}</span></> : "—"}</td>;
                })}
              </tr>
            ))}</tbody>
          </table></div>
        ) : <div className="card-body"><Skeleton height={160} /></div>}
      </Card>
      <ProvenancePanel p={data?.provenance} busy={isFetching} />
    </>
  );
}

// ----------------------------------------------------------------------------- OIS

function OISBlock({ index }: { index: RfrIndex }) {
  const [req, setReq] = useState<Omit<OISRequest, "index">>({ months: 60, fixed_rate: null, notional: 10_000_000, start: null });
  const [seasoned, setSeasoned] = useState(false);
  const set = (patch: Partial<OISRequest>) => setReq((r) => ({ ...r, ...patch }));
  const body: OISRequest = { ...req, index, start: seasoned ? (req.start ?? "2026-03-10") : null };
  const debounced = useDebounced(body, 400);
  const { data, error, isFetching } = useQuery({ queryKey: ["rfr-ois", debounced], queryFn: () => rfrApi.ois(debounced), placeholderData: keepPreviousData, retry: false });
  const ccy = CCY[index];

  const curveOption = useCallback((p: ChartPalette) => ({
    legend: {}, grid: GRID, tooltip: { trigger: "axis", valueFormatter: (v: number) => pct(v, 3) },
    xAxis: { type: "value", name: tr("maturité (années)", "maturity (years)"), nameLocation: "middle", nameGap: 26 },
    yAxis: { type: "value", scale: true, axisLabel: { formatter: (v: number) => pct(v, 1) } },
    series: data ? [
      { type: "line", name: tr("Taux OIS au pair", "Par OIS rate"), color: p.series[0], lineStyle: { width: 2.4 }, symbolSize: 5, data: data.par_curve.tenor.map((t, i) => [t, data.par_curve.par[i]]) },
      { type: "line", name: tr("Taux zéro continu", "Continuous zero rate"), color: p.muted, lineStyle: { width: 1.5, type: "dashed" }, symbol: "none", data: data.par_curve.tenor.map((t, i) => [t, data.par_curve.zero[i]]) },
    ] : [],
  }), [data]);

  return (
    <>
      <h2 className="section-title">{tr("Swap OIS", "OIS swap")}</h2>
      <div className="split">
        <div className="sticky">
          <Card title={tr(`OIS ${NAME[index]}`, `${NAME[index]} OIS`)}>
            <div className="form">
              <NumberField label={tr("Durée", "Length")} value={req.months} suffix={tr("mois", "months")} min={1} max={360} digits={0} step={12} onChange={(v) => set({ months: Math.round(v) })} />
              <NumberField label={tr("Taux fixe", "Fixed rate")} value={req.fixed_rate ?? data?.par_rate ?? 0.02} suffix="%" scale={100} min={-5} max={30} digits={3} step={0.05} onChange={(fixed_rate) => set({ fixed_rate })}
                hint={req.fixed_rate == null ? tr("Au pair : valeur nulle", "At par: zero value") : undefined} />
              <NumberField label={tr("Nominal", "Notional")} value={req.notional} min={1} digits={0} step={1_000_000} onChange={(notional) => set({ notional })} />
              <Check label={tr("Swap déjà en vie (fixings passés)", "Seasoned swap (past fixings)")} checked={seasoned} onChange={setSeasoned} />
              {seasoned && (
                <label className="field"><span className="field-label">{tr("Date de départ", "Start date")}</span>
                  <span className="input-wrap"><input type="date" value={req.start ?? "2026-03-10"} onChange={(e) => set({ start: e.target.value || null })} /></span></label>
              )}
            </div>
          </Card>
        </div>
        <div className="grid">
          <ErrorBox error={error} />
          <div className="grid cols-4">
            <Stat label={tr("Taux pair", "Par rate")} value={pct(data?.par_rate, 4)} foot={data ? tr(`Du ${day(data.start)} au ${day(data.end)}`, `From ${day(data.start)} to ${day(data.end)}`) : undefined} busy={isFetching} />
            <Stat label={tr("Valeur (payeur du fixe)", "Value (fixed payer)")} value={data ? signedMoney(data.value, ccy) : "—"} foot={data ? tr(`Fixe ${pct(data.fixed_rate, 3)}`, `Fixed ${pct(data.fixed_rate, 3)}`) : undefined} busy={isFetching} />
            <Stat label="DV01" value={data ? signedMoney(data.dv01, ccy) : "—"} foot={tr("Courbe −1 bp", "Curve −1 bp")} busy={isFetching} />
            <Stat label={tr("Annuité", "Annuity")} value={data ? num(data.annuity, 4) : "—"} foot={data?.seasoned ? tr(`Fixings jusqu'au ${day(data.last_fixing!)}`, `Fixings to ${day(data.last_fixing!)}`) : tr("Σ δᵢ P(t, pᵢ)", "Σ δᵢ P(t, pᵢ)")} busy={isFetching} />
          </div>
          <Card title={tr("Périodes", "Periods")} flush>
            {data ? (
              <div className="table-wrap"><table className="data">
                <thead><tr><th>{tr("Période", "Period")}</th><th>{tr("Paiement", "Payment")}</th><th>{tr("Déjà fixé", "Already fixed")}</th><th>{tr("Taux composé attendu", "Expected compounded rate")}</th>
                  <th>{tr("Flux variable", "Floating flow")}</th><th>{tr("Flux fixe", "Fixed flow")}</th><th>P(t, p)</th></tr></thead>
                <tbody>{data.periods.map((r) => (
                  <tr key={r.start}><td className="strong">{day(r.start)} → {day(r.end)}</td><td>{day(r.pay)}</td><td>{r.known > 0 ? pct(r.known, 0) : "—"}</td>
                    <td>{pct(r.float_rate, 4)}</td><td>{money(r.float_cf, ccy)}</td><td>{money(r.fixed_cf, ccy)}</td><td>{num(r.discount, 5)}</td></tr>
                ))}</tbody>
              </table></div>
            ) : <div className="card-body"><Skeleton height={140} /></div>}
          </Card>
          <Card title={tr("Courbe OIS au pair", "Par OIS curve")}>
            {data ? <EChart option={curveOption} height={260} ariaLabel={tr("Taux OIS au pair selon la maturité", "Par OIS rate by maturity")} /> : <Skeleton height={240} />}
          </Card>
          <ProvenancePanel p={data?.provenance} busy={isFetching} />
        </div>
      </div>
    </>
  );
}

// ----------------------------------------------------------------------------- futures

function FuturesTable({ rows }: { rows: RfrFutureRow[] }) {
  return (
    <div className="table-wrap"><table className="data">
      <thead><tr><th>{tr("Contrat", "Contract")}</th><th>{tr("Période", "Period")}</th><th>{tr("Déjà fixé", "Already fixed")}</th><th>Forward</th><th>Futures</th><th>{tr("Convexité", "Convexity")}</th><th>{tr("Prix", "Price")}</th></tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={r.label}><td className="strong">{r.label}</td><td>{day(r.start)} → {day(r.end)}</td><td>{r.known > 0 ? pct(r.known, 0) : "—"}</td>
          <td>{pct(r.forward, 4)}</td><td>{pct(r.futures, 4)}</td><td>{nbp(r.convexity, 2)}</td><td>{num(r.price, 4)}</td></tr>
      ))}</tbody>
    </table></div>
  );
}

function Futures({ index }: { index: RfrIndex }) {
  const [req, setReq] = useState<Omit<RfrFuturesRequest, "index">>({ a: 0.03, sigma: 0.009, quarterly: 12, monthly: 6 });
  const set = (patch: Partial<RfrFuturesRequest>) => setReq((r) => ({ ...r, ...patch }));
  const debounced = useDebounced({ ...req, index }, 400);
  const { data, error, isFetching } = useQuery({ queryKey: ["rfr-futures", debounced], queryFn: () => rfrApi.futures(debounced), placeholderData: keepPreviousData, retry: false });

  const option = useCallback((p: ChartPalette) => ({
    legend: {}, grid: GRID, tooltip: { trigger: "axis", valueFormatter: (v: number) => nbp(v, 2) },
    xAxis: { type: "category", data: data?.rows.quarterly.map((r) => r.label) ?? [] },
    yAxis: { type: "value", axisLabel: { formatter: (v: number) => `${num(v * 1e4, 1)} bp` } },
    series: data ? [
      { type: "bar", name: tr("Convexité Hull-White", "Hull-White convexity"), color: p.series[0], barMaxWidth: 22, data: data.rows.quarterly.map((r) => r.convexity) },
      { type: "line", name: tr("Ho-Lee ½σ²·Tₛ·Tₑ", "Ho-Lee ½σ²·Tₛ·Tₑ"), color: p.muted, symbol: "none", lineStyle: { width: 1.5, type: "dashed" },
        data: data.rows.quarterly.map((r) => 0.5 * data.sigma ** 2 * r.t_start * r.t_end * 365 / 360) },
    ] : [],
  }), [data]);

  return (
    <>
      <h2 className="section-title">{tr("Futures sur taux au jour le jour", "Overnight futures")}</h2>
      <div className="split">
        <div className="sticky">
          <Card title={tr("Convexité", "Convexity")}>
            <div className="form">
              <NumberField label={tr("Vol du taux court σ", "Short-rate vol σ")} value={req.sigma} suffix="bp" scale={1e4} min={0} max={500} digits={0} step={10} onChange={(sigma) => set({ sigma })}
                hint={tr("0 : futures = forward", "0: futures = forward")} />
              <NumberField label={tr("Retour à la moyenne a", "Mean reversion a")} value={req.a} min={0.001} max={1} step={0.01} digits={3} onChange={(a) => set({ a })} />
            </div>
          </Card>
        </div>
        <div className="grid">
          <ErrorBox error={error} />
          <Card title={tr("Ajustement de convexité des contrats 3M", "Convexity adjustment of the 3M contracts")}>
            {data ? <EChart option={option} height={270} ariaLabel={tr("Convexité des futures 3M selon l'échéance", "3M futures convexity by expiry")} /> : <Skeleton height={250} />}
          </Card>
          <Card title={tr("Contrats 3M (composés, d'une date IMM à la suivante)", "3M contracts (compounded, IMM date to IMM date)")} flush>
            {data ? <FuturesTable rows={data.rows.quarterly} /> : <div className="card-body"><Skeleton height={200} /></div>}
          </Card>
          <Card title={tr("Contrats 1M (moyenne arithmétique du mois)", "1M contracts (arithmetic average over the month)")} flush>
            {data ? <FuturesTable rows={data.rows.monthly} /> : <div className="card-body"><Skeleton height={140} /></div>}
          </Card>
          <InfoBox>{tr(
            "Un future est margé chaque jour : il vaut l'espérance du taux réalisé sous la probabilité risque-neutre, alors que le forward est l'espérance sous la probabilité forward. Quand les taux montent, le vendeur du future encaisse ses marges au moment où l'argent rapporte le plus : le taux du future dépasse le forward. L'écart croît à peu près comme σ²·T² et reste minime pour les premiers contrats ; un contrat en cours n'a plus de convexité sur sa partie déjà fixée.",
            "A future is margined daily: it is worth the expected realised rate under the risk-neutral measure, while the forward is the expectation under the forward measure. When rates rise, the futures seller collects margin just when money earns the most: the futures rate exceeds the forward. The gap grows roughly like σ²·T² and stays tiny for the first contracts; a contract already accruing has no convexity on its fixed part.")}</InfoBox>
          <ProvenancePanel p={data?.provenance} busy={isFetching} />
        </div>
      </div>
    </>
  );
}

// ----------------------------------------------------------------------------- conventions and fallbacks

function Conventions() {
  const { data, error } = useQuery({ queryKey: ["rfr-conventions"], queryFn: rfrApi.conventions, retry: false });
  const [ccy, setCcy] = useState("USD");
  const currencies = data ? [...new Set(data.spreads.map((s) => s.currency))] : [];
  const lag = (n: number) => (n === 0 ? tr("le jour même", "same day") : tr(`J+${n}`, `T+${n}`));
  return (
    <>
      <h2 className="section-title">{tr("Conventions et fallbacks", "Conventions and fallbacks")}</h2>
      <ErrorBox error={error} />
      <Card title={tr("Taux au jour le jour et conventions OIS", "Overnight rates and OIS conventions")} flush>
        {data ? (
          <div className="table-wrap"><table className="data">
            <thead><tr><th>{tr("Taux", "Rate")}</th><th>{tr("Devise", "Currency")}</th><th>{tr("Base", "Day count")}</th><th>{tr("Calendrier", "Calendar")}</th><th>{tr("Publication", "Publication")}</th>
              <th>{tr("Garanti", "Secured")}</th><th>{tr("Départ OIS", "OIS spot lag")}</th><th>{tr("Paiement OIS", "OIS payment lag")}</th></tr></thead>
            <tbody>{data.indices.map((i) => (
              <tr key={i.name}><td className="strong">{i.name === "ESTR" ? "€STR" : i.name}</td><td>{i.currency}</td><td>{i.day_count}</td><td>{i.calendar}</td>
                <td>{i.publication_lag ? tr("le lendemain", "next day") : tr("le jour même", "same day")}</td><td>{i.secured ? tr("oui (repo)", "yes (repo)") : tr("non", "no")}</td>
                <td>{lag(i.spot_lag)}</td><td>{lag(i.pay_lag)}</td></tr>
            ))}</tbody>
          </table></div>
        ) : <div className="card-body"><Skeleton height={200} /></div>}
      </Card>
      {data && <div style={{ maxWidth: 520 }}><Segmented label={tr("Devise de l'ancien taux", "Currency of the former rate")} value={ccy} onChange={setCcy} options={currencies.map((c) => ({ value: c, label: c }))} /></div>}
      <div className="grid">
        <Card title={tr("Spreads de fallback ISDA", "ISDA fallback spreads")} flush>
          {data ? (
            <div className="table-wrap"><table className="data">
              <thead><tr><th>IBOR</th><th>{tr("Ténor", "Tenor")}</th><th>{tr("Remplacé par", "Replaced by")}</th><th>Spread</th><th>{tr("Fixé le", "Fixed on")}</th><th>{tr("Depuis", "Since")}</th></tr></thead>
              <tbody>{data.spreads.filter((s) => s.currency === ccy).map((s) => (
                <tr key={s.ibor + s.tenor}><td className="strong">{s.currency} {s.ibor}</td><td>{s.tenor}</td><td>{s.overnight === "ESTR" ? "€STR" : s.overnight}</td><td>{num(s.spread_bp, 3)} bp</td><td>{day(s.fixed)}</td><td>{day(s.from)}</td></tr>
              ))}</tbody>
            </table></div>
          ) : <div className="card-body"><Skeleton height={200} /></div>}
        </Card>
        <Card title={tr("Taux de fallback aujourd'hui", "Fallback rates today")} flush>
          {data ? (
            <div className="table-wrap"><table className="data">
              <thead><tr><th>{tr("Ancien taux", "Former rate")}</th><th>{tr("Période", "Period")}</th><th>{tr("Composé", "Compounded")}</th><th>Spread</th><th>{tr("Fallback", "Fallback")}</th></tr></thead>
              <tbody>{data.rates.map((r) => (
                <tr key={r.currency + r.tenor}><td className="strong">{r.currency} LIBOR {r.tenor}</td><td>{day(r.start)} → {day(r.end)}</td><td>{pct(r.compounded, 4)}</td><td>{num(r.spread_bp, 3)} bp</td><td className="strong">{pct(r.fallback, 4)}</td></tr>
              ))}</tbody>
            </table></div>
          ) : <div className="card-body"><Skeleton height={200} /></div>}
        </Card>
      </div>
      <InfoBox><span style={WRAP}>{tr(
        "Depuis la fin du LIBOR, un contrat qui y faisait référence paie le taux au jour le jour composé sur la période, plus un spread fixe égal à la médiane sur cinq ans de l'écart historique entre les deux taux. La définition ISDA décale en plus la fenêtre d'observation de deux jours ouvrés, pour que le taux soit connu avant la date de paiement ; ce décalage n'est pas appliqué ici. Source des tableaux : M. Henrard, guide des conventions de marché, édition post-LIBOR (2024).",
        "Since the end of LIBOR, a contract that referenced it pays the overnight rate compounded over the period, plus a fixed spread equal to the five-year median of the historical gap between the two rates. The ISDA definition also shifts the observation window two business days back, so that the rate is known before the payment date; this shift is not applied here. Source of the tables: M. Henrard, market conventions guide, post-LIBOR edition (2024).")}</span></InfoBox>
    </>
  );
}

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { ratesDeskApi, type Currency, type DateInfo, type DayCountRequest, type FRARequest, type RollRule, type ScheduleRequest, type StubKind, type Taus } from "../api/client";
import { EChart } from "../components/EChart";
import { RatesNav } from "../components/RatesNav";
import { Card, Check, ErrorBox, InfoBox, NumberField, Segmented, SelectField, Skeleton, Stat } from "../components/ui";
import { money, num, pct, signedMoney } from "../lib/format";
import { useDebounced } from "../lib/hooks";
import { locale, tr } from "../lib/i18n";
import type { ChartPalette } from "../lib/theme";
import { ProvenancePanel } from "../components/ProvenancePanel";

/** Dated rate instruments: FRA, holiday calendars and payment schedules. */

const GRID = { left: 8, right: 18, top: 56, bottom: 26, containLabel: true };
const CCY = [{ value: "USD" as Currency, label: "USD" }, { value: "EUR" as Currency, label: "EUR" }];
const at = (iso: string) => new Date(`${iso}T12:00:00Z`);
const day = (iso: string) => at(iso).toLocaleDateString(locale(), { weekday: "short", day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const shortDay = (iso: string) => at(iso).toLocaleDateString(locale(), { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });

const HOLIDAYS: Record<string, [string, string]> = {
  new_year: ["Jour de l'an", "New Year's Day"], good_friday: ["Vendredi saint", "Good Friday"], easter_monday: ["Lundi de Pâques", "Easter Monday"],
  labour_day: ["Fête du travail", "Labour Day"], christmas: ["Noël", "Christmas"], st_stephen: ["Saint-Étienne", "St Stephen's Day"],
  mlk: ["Martin Luther King", "Martin Luther King Day"], presidents_day: ["Presidents' Day", "Presidents' Day"], memorial_day: ["Memorial Day", "Memorial Day"],
  juneteenth: ["Juneteenth", "Juneteenth"], independence_day: ["Fête nationale américaine", "Independence Day"], us_labor_day: ["Labor Day", "Labor Day"],
  columbus_day: ["Columbus Day", "Columbus Day"], veterans_day: ["Veterans Day", "Veterans Day"], thanksgiving: ["Thanksgiving", "Thanksgiving"],
  special: ["Fermeture exceptionnelle", "Exceptional closure"], weekend: ["week-end", "weekend"], month_end: ["fin de mois", "month end"],
};
const holiday = (k: string) => (HOLIDAYS[k] ? tr(...HOLIDAYS[k]) : k);
const why = (d: DateInfo) => (d.reason ? tr(`décalé du ${shortDay(d.unadjusted)} (${holiday(d.reason)})`, `moved from ${shortDay(d.unadjusted)} (${holiday(d.reason)})`) : "");

function Head({ title, sub }: { title: string; sub: string }) {
  return (
    <>
      <div className="page-head"><div><h1 className="page-title">{title}</h1><div className="page-sub">{sub}</div></div></div>
      <RatesNav />
    </>
  );
}

// ----------------------------------------------------------------------------- FRA

/** The fixing index covers start + its own tenor, rolled on its own: it can end a few days after the FRA period. */
function depositNote(end: string, deposit: string, months: number): string {
  const gap = Math.round((at(deposit).getTime() - at(end).getTime()) / 86_400_000);
  if (gap === 0) return tr(`début + ${months} mois : même date que la fin de période`, `start + ${months} months: same date as the period end`);
  return tr(`début + ${months} mois : ${Math.abs(gap)} jour${Math.abs(gap) > 1 ? "s" : ""} ${gap > 0 ? "après" : "avant"} la fin de période`,
    `start + ${months} months: ${Math.abs(gap)} day${Math.abs(gap) > 1 ? "s" : ""} ${gap > 0 ? "after" : "before"} the period end`);
}

export function FRAPage() {
  const [req, setReq] = useState<FRARequest>({ currency: "EUR", start_months: 3, end_months: 6, strike: null, notional: 10_000_000, side: "payer" });
  const set = (patch: Partial<FRARequest>) => setReq((r) => ({ ...r, ...patch }));
  const debounced = useDebounced(req);
  const { data, error, isFetching } = useQuery({ queryKey: ["fra", debounced], queryFn: () => ratesDeskApi.fra(debounced), placeholderData: keepPreviousData, retry: false });
  const ccy = req.currency;
  const m = (x: number | undefined) => (x === undefined ? "—" : signedMoney(x, ccy));

  const settleOption = useCallback((p: ChartPalette) => ({
    legend: {}, grid: GRID,
    tooltip: { trigger: "axis", valueFormatter: (v: number) => money(v, ccy) },
    xAxis: { type: "value", min: "dataMin", max: "dataMax", name: tr("taux au fixing", "rate at fixing"), nameLocation: "middle", nameGap: 26, axisLabel: { formatter: (v: number) => pct(v, 1), showMinLabel: false, showMaxLabel: false } },
    yAxis: [{ type: "value", axisLabel: { formatter: (v: number) => `${num(v / 1000, 0)}k` } },
      { type: "value", splitLine: { show: false }, axisLabel: { formatter: (v: number) => num(v, 0) } }],
    series: [
      { type: "line", name: tr("Payé au début (actualisé)", "Paid at start (discounted)"), showSymbol: false, color: p.series[0], lineStyle: { width: 2.5 }, data: data?.settlement.fixing.map((x, i) => [x, data.settlement.paid[i]]) ?? [] },
      { type: "line", name: tr("Effet de l'actualisation (droite)", "Discounting effect (right)"), yAxisIndex: 1, showSymbol: false, color: p.series[1], lineStyle: { width: 2, type: "dashed" }, data: data?.settlement.fixing.map((x, i) => [x, data.settlement.paid[i] - data.settlement.undiscounted[i]]) ?? [] },
    ],
  }), [data, ccy]);

  const stripOption = useCallback((p: ChartPalette) => ({
    grid: { ...GRID, top: 16, bottom: 8 },
    tooltip: { trigger: "axis", valueFormatter: (v: number) => pct(v, 3) },
    xAxis: { type: "category", data: data?.strip.map((s) => s.label) ?? [], axisLabel: { interval: 0, rotate: 40 } },
    yAxis: { type: "value", scale: true, axisLabel: { formatter: (v: number) => pct(v, 2) } },
    series: [{ type: "bar", name: "Forward", data: data?.strip.map((s) => ({ value: s.forward, itemStyle: { color: s.end_months - s.start_months === 3 ? p.series[0] : s.end_months - s.start_months === 6 ? p.series[1] : p.series[2] } })) ?? [] }],
  }), [data]);

  const dates: [string, string, string][] = data ? [
    [tr("Négociation", "Trade"), day(data.trade.date), why(data.trade)],
    [tr("Spot", "Spot"), day(data.spot), tr("2 jours ouvrés après", "2 business days later")],
    ["Fixing", day(data.fixing), tr("2 jours ouvrés avant le début", "2 business days before the start")],
    [tr("Début et règlement", "Start and settlement"), day(data.start.date), why(data.start)],
    [tr("Fin de période", "Period end"), day(data.end.date), why(data.end)],
    [tr("Fin du dépôt de l'index", "End of the index deposit"), day(data.deposit_end), depositNote(data.end.date, data.deposit_end, req.end_months - req.start_months)],
  ] : [];
  return (
    <>
      <Head title={tr("FRA (Forward Rate Agreement)", "FRA (Forward Rate Agreement)")}
        sub={tr("Figer aujourd'hui un taux pour une période future, avec les vraies dates de marché.", "Locking in today a rate for a future period, with actual market dates.")} />
      <div className="split">
        <div className="sticky">
          <Card title={tr("Contrat", "Contract")}>
            <div className="form">
              <Segmented label={tr("Devise", "Currency")} value={ccy} onChange={(currency) => set({ currency })} options={CCY} />
              <Segmented value={req.side} onChange={(side) => set({ side })} options={[{ value: "payer", label: tr("Payeur", "Payer") }, { value: "receiver", label: tr("Receveur", "Receiver") }]} />
              <div className="form-row">
                <NumberField label={tr("Début", "Start")} value={req.start_months} suffix={tr("mois", "months")} min={1} max={120} digits={0} onChange={(v) => set({ start_months: Math.round(v) })} />
                <NumberField label={tr("Fin", "End")} value={req.end_months} suffix={tr("mois", "months")} min={2} max={132} digits={0} onChange={(v) => set({ end_months: Math.round(v) })} />
              </div>
              <Check label={tr("Strike au taux forward", "Strike at the forward rate")} checked={req.strike === null} onChange={(v) => set({ strike: v ? null : Number((data?.forward ?? 0.03).toFixed(5)) })} />
              {req.strike !== null && <NumberField label="Strike" value={req.strike} suffix="%" scale={100} min={-0.05} max={0.5} digits={3} step={0.25} onChange={(strike) => set({ strike })} />}
              <NumberField label={tr("Nominal", "Notional")} value={req.notional} suffix={ccy === "EUR" ? "€" : "$"} min={1} digits={0} onChange={(notional) => set({ notional })} />
            </div>
          </Card>
        </div>
        <div className="grid">
          <ErrorBox error={error} />
          <p className="explainer" style={{ margin: 0 }}>
            {tr(<>
              Un FRA <b>3x6</b> fixe aujourd'hui le taux d'un emprunt de 3 mois qui commence dans 3 mois. Au début de la période, on
              compare le taux constaté L au strike K, et seule la différence est réglée, actualisée : <b>N τ (L − K) / (1 + L τ)</b>. Le
              payeur gagne si les taux montent.
            </>, <>
              A <b>3x6</b> FRA fixes today the rate of a 3-month loan starting in 3 months. At the start of the period the observed
              rate L is compared with the strike K, and only the difference is settled, discounted: <b>N τ (L − K) / (1 + L τ)</b>. The
              payer gains if rates rise.
            </>)}
          </p>
          <div className="grid cols-4">
            <Stat label={tr("Taux forward", "Forward rate")} value={pct(data?.forward, 3)} foot={data ? tr(`Strike ${pct(data.strike, 3)}`, `Strike ${pct(data.strike, 3)}`) : undefined} busy={isFetching} />
            <Stat label={tr("Valeur", "Value")} value={m(data?.value)} foot={tr("Nulle au taux forward", "Zero at the forward rate")} busy={isFetching} />
            <Stat label="DV01 (−1 bp)" value={m(data?.dv01)} foot={data ? tr(`Forward seul +1 bp : ${m(data.forward01)}`, `Forward only +1 bp: ${m(data.forward01)}`) : undefined} busy={isFetching} />
            <Stat label={tr("Effet des vraies dates", "Effect of actual dates")} value={data ? `${data.forward >= data.naive_forward ? "+" : ""}${num((data.forward - data.naive_forward) * 1e4, 2)} bp` : "—"} foot={data ? tr(`Mois égaux : ${pct(data.naive_forward, 3)}`, `Equal months: ${pct(data.naive_forward, 3)}`) : undefined} busy={isFetching} />
          </div>
          <Card title={data ? tr(`Dates du contrat (calendrier ${data.calendar})`, `Contract dates (${data.calendar} calendar)`) : tr("Dates du contrat", "Contract dates")} flush>
            {data ? (
              <div className={`table-wrap${isFetching ? " busy" : ""}`}>
                <table className="data"><tbody>
                  {dates.map(([l, d, n]) => <tr key={l}><td className="strong">{l}</td><td>{d}</td><td className="muted">{n}</td></tr>)}
                  <tr><td className="strong">{tr("Durée", "Length")}</td><td>{data.days} {tr("jours", "days")}</td><td className="muted">τ = {data.days}/360 = {num(data.tau, 5)}</td></tr>
                </tbody></table>
              </div>
            ) : <div className="card-body"><Skeleton height={160} /></div>}
          </Card>
          <ProvenancePanel p={data?.provenance} busy={isFetching} />
          <div className="grid cols-2">
            <Card title={tr("Règlement selon le fixing", "Settlement against the fixing")}>
              {data ? <EChart option={settleOption} height={320} ariaLabel={tr("Règlement du FRA selon le taux constaté", "FRA settlement against the observed rate")} /> : <Skeleton height={300} />}
            </Card>
            <Card title={tr("FRA cotés par la courbe", "FRA rates from the curve")}>
              {data ? <EChart option={stripOption} height={320} ariaLabel={tr("Taux FRA pour plusieurs périodes", "FRA rates for several periods")} /> : <Skeleton height={300} />}
            </Card>
          </div>
          {data && (
            <InfoBox>
              {tr(<>
                Réplication : ce FRA équivaut à {data.replication.n1 >= 0 ? "acheter" : "vendre"} {money(Math.abs(data.replication.n1), ccy)} de zéro-coupon
                au début de période (P = {num(data.replication.p1, 5)}) et à {data.replication.n2 >= 0 ? "acheter" : "vendre"} {money(Math.abs(data.replication.n2), ccy)} de
                zéro-coupon à la fin (P = {num(data.replication.p2, 5)}). La courbe utilisée est celle des emprunts d'État : le forward
                affiché n'est pas un FRA Euribor ou Term SOFR coté, qui contient en plus une prime de crédit et de liquidité.
              </>, <>
                Replication: this FRA amounts to {data.replication.n1 >= 0 ? "buying" : "selling"} {money(Math.abs(data.replication.n1), ccy)} of zero-coupon bond
                at the period start (P = {num(data.replication.p1, 5)}) and {data.replication.n2 >= 0 ? "buying" : "selling"} {money(Math.abs(data.replication.n2), ccy)} of
                zero-coupon bond at the end (P = {num(data.replication.p2, 5)}). The curve is the government curve: the forward shown is
                not a quoted Euribor or Term SOFR FRA, which also carries a credit and liquidity premium.
              </>)}
            </InfoBox>
          )}
        </div>
      </div>
    </>
  );
}

// ----------------------------------------------------------------------------- calendars and schedules

const SCOPE: Record<string, [string, string]> = {
  TARGET: ["Paiements en euros", "Euro payments"], FED: ["Paiements en dollars", "Dollar payments"],
  EURONEXT: ["Bourse de Paris", "Paris stock exchange"], NYSE: ["Bourse de New York", "New York Stock Exchange"],
};
const YEARS = Array.from({ length: 12 }, (_, i) => new Date().getFullYear() - 3 + i);

export function CalendarsPage() {
  const [year, setYear] = useState(new Date().getFullYear());
  const cal = useQuery({ queryKey: ["calendars", year], queryFn: () => ratesDeskApi.calendars(year), placeholderData: keepPreviousData });
  const [req, setReq] = useState<ScheduleRequest>({ currency: "EUR", trade: "2025-09-26", years: 5, extra_months: 0, frequency: 2, roll: "modified_following", stub: "short_start", end_of_month: false, rate: 0.0325, notional: 10_000_000 });
  const set = (patch: Partial<ScheduleRequest>) => setReq((r) => ({ ...r, ...patch }));
  const debounced = useDebounced(req);
  const s = useQuery({ queryKey: ["schedule", debounced], queryFn: () => ratesDeskApi.schedule(debounced), placeholderData: keepPreviousData, retry: false, enabled: !!debounced.trade });
  const d = s.data;
  const ref = d?.interest.thirty360;
  const bases: [string, Taus][] = [["30/360", "thirty360"], ["30E/360", "thirtye360"], ["30E/360 ISDA", "thirtye360isda"], ["ACT/360", "act360"], ["ACT/365F", "act365"],
    ["ACT/ACT ISDA", "actact"], ["ACT/ACT ICMA", "icma"], ["BUS/252", "bus252"]];
  return (
    <>
      <Head title={tr("Calendriers & échéanciers", "Calendars & schedules")}
        sub={tr("Jours fériés par devise et par bourse, règles de report et bases de calcul.", "Holidays by currency and exchange, rolling rules and day counts.")} />
      <div className="split">
        <div className="sticky">
          <Card title={tr("Échéancier", "Schedule")}>
            <div className="form">
              <Segmented label={tr("Devise", "Currency")} value={req.currency} onChange={(currency) => set({ currency })} options={CCY} />
              <label className="field">
                <span className="field-label">{tr("Date de négociation", "Trade date")}</span>
                <span className="input-wrap"><input type="date" value={req.trade} onChange={(e) => set({ trade: e.target.value })} /></span>
              </label>
              <div className="form-row">
                <NumberField label={tr("Durée", "Length")} value={req.years} suffix={tr("ans", "years")} min={1} max={30} digits={0} onChange={(v) => set({ years: Math.round(v) })} />
                <NumberField label={tr("Plus", "Plus")} value={req.extra_months} suffix={tr("mois", "months")} min={0} max={11} digits={0} onChange={(v) => set({ extra_months: Math.round(v) })} />
              </div>
              <div className="form-row">
                <SelectField label={tr("Fréquence", "Frequency")} value={req.frequency} onChange={(f) => set({ frequency: Number(f) })} options={[
                  { value: 1, label: tr("Annuelle", "Annual") }, { value: 2, label: tr("Semestrielle", "Semi-annual") }, { value: 4, label: tr("Trimestrielle", "Quarterly") }]} />
                <SelectField label={tr("Période irrégulière", "Stub")} value={req.stub} onChange={(stub: StubKind) => set({ stub })} options={STUBS.map(([value, fr, en]) => ({ value, label: tr(fr, en) }))} />
              </div>
              <SelectField label={tr("Report des jours non ouvrés", "Business-day rolling")} value={req.roll} onChange={(roll: RollRule) => set({ roll })} options={[
                { value: "modified_following", label: "Modified following" }, { value: "modified_following_bimonthly", label: tr("Modified following bimensuel", "Modified following bimonthly") }, { value: "following", label: "Following" },
                { value: "preceding", label: "Preceding" }, { value: "unadjusted", label: tr("Sans report", "Unadjusted") }]} />
              <Check label={tr("Règle de fin de mois", "End-of-month rule")} checked={req.end_of_month} onChange={(end_of_month) => set({ end_of_month })} />
              <div className="form-row">
                <NumberField label={tr("Taux fixe", "Fixed rate")} value={req.rate} suffix="%" scale={100} min={-0.05} max={0.5} digits={3} onChange={(rate) => set({ rate })} />
                <NumberField label={tr("Nominal", "Notional")} value={req.notional} suffix={req.currency === "EUR" ? "€" : "$"} min={1} digits={0} onChange={(notional) => set({ notional })} />
              </div>
            </div>
          </Card>
        </div>
        <div className="grid">
          <ErrorBox error={s.error ?? cal.error} />
          <p className="explainer" style={{ margin: 0 }}>
            {tr(<>
              Un flux tombe toujours un jour ouvré. <b>Following</b> le reporte au jour ouvré suivant ; <b>modified following</b> aussi, sauf si
              cela change de mois : on recule alors. La <b>règle de fin de mois</b> garde tous les paiements au dernier jour ouvré quand le départ en est un. La <b>base</b> dit combien d'intérêts courent entre deux dates. Quand la durée
              n'est pas un multiple de la période, une <b>période irrégulière</b> (stub) apparaît, d'ordinaire au début : toutes les dates
              sont calculées sans report à partir de l'échéance, puis reportées. L'exemple par défaut est un swap EUR 5 ans négocié un vendredi.
            </>, <>
              A cash flow always falls on a business day. <b>Following</b> moves it to the next business day; <b>modified following</b> does
              too, unless that changes month: it then moves back. The <b>end-of-month rule</b> keeps every payment on the last business day when the start is one. The <b>day count</b> says how much interest accrues between two
              dates. When the length is not a multiple of the period, a <b>stub</b> appears, usually at the start: every date is computed
              unadjusted from the maturity, then rolled. The default example is a 5-year EUR swap traded on a Friday.
            </>)}
          </p>
          <div className="grid cols-4">
            <Stat label={tr("Date d'effet", "Effective date")} value={d ? shortDay(d.effective) : "—"} foot={d ? tr(`Négocié le ${day(d.trade)}`, `Traded ${day(d.trade)}`) : undefined} busy={s.isFetching} />
            <Stat label={tr("Échéance", "Maturity")} value={d ? shortDay(d.maturity) : "—"} foot={d ? d.maturity.slice(0, 4) : undefined} busy={s.isFetching} />
            <Stat label={tr("Dates décalées", "Dates moved")} value={d ? `${d.moved} / ${d.rows.length}` : "—"} foot={d ? (d.stubs ? tr(`Calendrier ${d.calendar}, ${d.stubs} période irrégulière`, `${d.calendar} calendar, ${d.stubs} stub`) : tr(`Calendrier ${d.calendar}`, `${d.calendar} calendar`)) : undefined} busy={s.isFetching} />
            <Stat label={tr("Intérêts 30/360", "30/360 interest")} value={money(ref, req.currency)} foot={tr("Somme, non actualisée", "Sum, undiscounted")} busy={s.isFetching} />
          </div>
          <Card title={tr("Échéances", "Payment dates")} flush>
            {d ? (
              <div className={`table-wrap${s.isFetching ? " busy" : ""}`} style={{ maxHeight: 460, overflowY: "auto" }}>
                <table className="data">
                  <thead><tr><th>{tr("Paiement", "Payment")}</th><th>{tr("Report", "Roll")}</th><th>Fixing</th><th>{tr("Jours", "Days")}</th><th>30/360</th><th>ACT/360</th><th>ACT/ACT ICMA</th></tr></thead>
                  <tbody>{d.rows.map((r) => (
                    <tr key={r.date}><td className="strong">{day(r.date)}</td><td className="muted">{why(r) || "—"}</td><td>{shortDay(r.fixing)}</td><td>{r.days}{r.stub !== "none" && <span className="muted"> · {stubLabel(r.stub)}</span>}</td>
                      <td>{num(r.tau_thirty360, 5)}</td><td>{num(r.tau_act360, 5)}</td><td>{num(r.tau_icma, 5)}</td></tr>
                  ))}</tbody>
                </table>
              </div>
            ) : <div className="card-body"><Skeleton height={200} /></div>}
          </Card>
          <Card title={tr("Ce que la base change aux intérêts", "What the day count changes to the interest")} flush>
            {d && ref !== undefined ? (
              <div className="table-wrap"><table className="data">
                <thead><tr><th>Base</th><th>{tr("Intérêts totaux", "Total interest")}</th><th>{tr("Écart avec 30/360", "Gap to 30/360")}</th></tr></thead>
                <tbody>{bases.map(([l, k]) => <tr key={k}><td className="strong">{l}</td><td>{num(d.interest[k], 0)} {req.currency === "EUR" ? "€" : "$"}</td><td>{k === "thirty360" ? "—" : signedMoney(d.interest[k] - ref, req.currency)}</td></tr>)}</tbody>
              </table></div>
            ) : <div className="card-body"><Skeleton height={120} /></div>}
          </Card>
          <DayCounts />
          <h2 className="section-title">{tr("Jours fériés", "Holidays")}</h2>
          <div style={{ maxWidth: 160 }}><SelectField label={tr("Année", "Year")} value={year} onChange={(y) => setYear(Number(y))} options={YEARS.map((y) => ({ value: y, label: String(y) }))} /></div>
          <div className="grid cols-2">
            {cal.data?.calendars.map((c) => (
              <Card key={c.name} title={`${c.name} · ${tr(...SCOPE[c.name])}`} actions={<span className="muted">{c.business_days} {tr("jours ouvrés", "business days")}</span>} flush>
                <div className="table-wrap"><table className="data"><tbody>
                  {c.holidays.map((h) => <tr key={h.date}><td className="strong">{shortDay(h.date)}</td><td>{holiday(h.key)}</td></tr>)}
                </tbody></table></div>
              </Card>
            ))}
          </div>
          <InfoBox>{tr("Seuls les fériés qui tombent en semaine sont listés. Les calendriers sont calculés par règle (Pâques, « 3e lundi »…), sans source externe : une fermeture exceptionnelle future n'y figure pas, ni les demi-séances. Ils servent aux FRA, aux caps et obligations du portefeuille, et aux heures d'ouverture des marchés.",
            "Only weekday holidays are listed. Calendars are computed by rule (Easter, \"3rd Monday\"…), with no external source: a future exceptional closure is not included, nor are half-days. They drive FRAs, portfolio caps and bonds, and market opening hours.")}</InfoBox>
        </div>
      </div>
    </>
  );
}

// ----------------------------------------------------------------------------- day counts

const STUBS: [StubKind, string, string][] = [
  ["short_start", "Courte au début", "Short at start"], ["long_start", "Longue au début", "Long at start"],
  ["short_end", "Courte à la fin", "Short at end"], ["long_end", "Longue à la fin", "Long at end"],
];
const stubLabel = (k: string) => { const x = STUBS.find(([v]) => v === k); return x ? tr(x[1], x[2]).toLowerCase() : k; };

/** Rule of each day count, as in Henrard's guide (ch. 4). */
const RULES: Record<string, [string, string]> = {
  "1/1": ["Toujours 1 (ISDA 4.16(a)).", "Always 1 (ISDA 4.16(a))."],
  "30/360": ["Mois de 30 jours. D1 = 31 → 30 ; D2 = 31 → 30 si D1 = 30. Aussi appelée 30/360 US ou bond basis.", "30-day months. D1 = 31 → 30; D2 = 31 → 30 if D1 = 30. Also called 30/360 US or bond basis."],
  "30E/360": ["Tout 31 devient 30 (Eurobond basis).", "Every 31 becomes 30 (Eurobond basis)."],
  "30E/360 ISDA": ["Un dernier jour de mois compte 30 ; une fin de février aussi, sauf à l'échéance.", "A last day of the month counts as 30; an end of February too, except at maturity."],
  "30E+/360": ["D2 = 31 devient le 1er du mois suivant.", "D2 = 31 becomes the 1st of the next month."],
  "ACT/360": ["Jours réels sur 360 : marché monétaire, €STR, SOFR.", "Actual days over 360: money market, €STR, SOFR."],
  "ACT/365F": ["Jours réels sur 365, même en année bissextile : l'axe du temps du moteur.", "Actual days over 365, even in a leap year: the engine's time axis."],
  "ACT/365L": ["Coupons : 366 si l'année de fin du coupon est bissextile (annuel : si un 29 février tombe dans le coupon).", "Coupons: 366 if the coupon end year is a leap year (annual: if a 29 February falls in the coupon)."],
  "ACT/365A": ["366 si un 29 février tombe dans la période, sinon 365.", "366 if a 29 February falls in the period, else 365."],
  "NL/365": ["Jours réels sans les 29 février, sur 365.", "Actual days without 29 Februarys, over 365."],
  "ACT/ACT": ["ISDA : chaque jour compte 1/365 ou 1/366 selon son année.", "ISDA: each day counts 1/365 or 1/366 depending on its year."],
  "ACT/ACT ICMA": ["Coupon régulier = 1/fréquence ; une période irrégulière est mesurée contre les périodes standard.", "Regular coupon = 1/frequency; a stub is measured against the standard periods."],
  "BUS/252": ["Jours ouvrés du calendrier sur 252 (Brésil).", "Business days of the calendar over 252 (Brazil)."],
};

const numDay = (iso: string) => at(iso).toLocaleDateString(locale(), { day: "2-digit", month: "2-digit", year: "numeric", timeZone: "UTC" });
const WRAP = { textAlign: "left" as const, whiteSpace: "normal" as const, minWidth: 260 };

/** Market usage, from the guide's tables 6.1, 21.1 and 23.1 and section 4.14. */
const USES: [string, string, string][] = [
  ["ACT/360", "Taux overnight €STR, SOFR, SARON et jambes des OIS en EUR, USD et CHF ; jambes Euribor.", "€STR, SOFR and SARON overnight rates and EUR, USD and CHF OIS legs; Euribor legs."],
  ["ACT/365F", "SONIA et OIS en GBP, JPY, AUD, CAD ; l'axe du temps du moteur.", "SONIA and GBP, JPY, AUD, CAD OIS; the engine's time axis."],
  ["30/360", "Jambes fixes des swaps Euribor, STIBOR, NIBOR, CIBOR.", "Fixed legs of Euribor, STIBOR, NIBOR, CIBOR swaps."],
  ["ACT/ACT ISDA", "Jambe fixe des swaps WIBOR (PLN).", "Fixed leg of WIBOR swaps (PLN)."],
  ["BUS/252", "Marché brésilien.", "Brazilian market."],
];

const ROLL_EX: Record<string, [string, string]> = {
  following: ["Following", "Following"], preceding: ["Preceding", "Preceding"], modified_following: ["Modified following", "Modified following"],
  bimonthly: ["Modified following bimensuel", "Modified following bimonthly"], eom_1: ["Fin de mois", "End of month"],
  eom_2: ["Fin de mois (le 30 avril est un samedi)", "End of month (30 April is a Saturday)"], eom_3: ["Fin de mois (2012 bissextile : le 28 n'est pas la fin)", "End of month (2012 leap year: the 28th is not the end)"],
};

function DayCounts() {
  const [q, setQ] = useState<DayCountRequest>({ start: "2024-02-29", end: "2024-08-31", frequency: 2, stub: "none", calendar: "TARGET", is_maturity: false });
  const set = (patch: Partial<DayCountRequest>) => setQ((r) => ({ ...r, ...patch }));
  const debounced = useDebounced(q);
  const r = useQuery({ queryKey: ["daycount", debounced], queryFn: () => ratesDeskApi.daycount(debounced), placeholderData: keepPreviousData, retry: false, enabled: !!debounced.start && !!debounced.end });
  const d = r.data;
  const vals = d?.rows.map((x) => x.value).filter((v): v is number => v !== null) ?? [];
  const lo = Math.min(...vals), hi = Math.max(...vals);
  const ok = (b: boolean) => <span className={`badge ${b ? "check-ok" : "check-ko"}`}>{b ? "OK" : tr("Écart", "Mismatch")}</span>;
  return (
    <>
      <h2 className="section-title">{tr("Bases de calcul", "Day counts")}</h2>
      <p className="explainer" style={{ margin: 0 }}>
        {tr("Les treize bases du guide des conventions de marché de Henrard, appliquées à la même période. Par défaut, du 29 février au 31 août 2024 : une fin de février et un 31, là où les variantes de 30/360 divergent.",
          "The thirteen day counts of Henrard's market conventions guide, applied to the same period. By default, 29 February to 31 August 2024: an end of February and a 31st, where the 30/360 variants diverge.")}
      </p>
      <div className="grid cols-2">
        <Card title={tr("Période", "Period")}>
          <div className="form">
            <div className="form-row">
              <label className="field"><span className="field-label">{tr("Début", "Start")}</span><span className="input-wrap"><input type="date" value={q.start} onChange={(e) => set({ start: e.target.value })} /></span></label>
              <label className="field"><span className="field-label">{tr("Fin", "End")}</span><span className="input-wrap"><input type="date" value={q.end} onChange={(e) => set({ end: e.target.value })} /></span></label>
            </div>
            <div className="form-row">
              <SelectField label={tr("Fréquence des coupons", "Coupon frequency")} value={q.frequency} onChange={(f) => set({ frequency: Number(f) })} options={[
                { value: 1, label: tr("Annuelle", "Annual") }, { value: 2, label: tr("Semestrielle", "Semi-annual") }, { value: 4, label: tr("Trimestrielle", "Quarterly") }, { value: 12, label: tr("Mensuelle", "Monthly") }]} />
              <SelectField label={tr("Type de période (ICMA)", "Period type (ICMA)")} value={q.stub} onChange={(stub: StubKind | "none") => set({ stub })}
                options={[{ value: "none" as const, label: tr("Régulière", "Regular") }, ...STUBS.map(([value, fr, en]) => ({ value, label: tr(fr, en) }))]} />
            </div>
            <SelectField label={tr("Calendrier (BUS/252)", "Calendar (BUS/252)")} value={q.calendar} onChange={(calendar: string) => set({ calendar })}
              options={["TARGET", "FED", "NYSE", "EURONEXT"].map((c) => ({ value: c, label: c })).concat([{ value: "WEEKEND", label: tr("Week-ends seuls", "Weekends only") }])} />
            <Check label={tr("La fin est l'échéance (30E/360 ISDA)", "The end is the maturity (30E/360 ISDA)")} checked={q.is_maturity} onChange={(is_maturity) => set({ is_maturity })} />
          </div>
          {d && <div className="muted" style={{ marginTop: 12 }}>
            {tr(`${d.days} jours calendaires, ${d.business_days} jours ouvrés ; ${d.leap_day ? "un 29 février dans la période" : "pas de 29 février dans la période"}.`,
              `${d.days} calendar days, ${d.business_days} business days; ${d.leap_day ? "a 29 February in the period" : "no 29 February in the period"}.`)}
          </div>}
        </Card>
        <Card title={tr("Qui utilise quoi", "Who uses what")} flush>
          <div className="table-wrap"><table className="data"><tbody>
            {USES.map(([b, fr, en]) => <tr key={b}><td className="strong">{b}</td><td className="muted" style={WRAP}>{tr(fr, en)}</td></tr>)}
          </tbody></table></div>
        </Card>
      </div>
      <ErrorBox error={r.error} />
      <Card title={tr("La même période sous chaque base", "The same period under each day count")} flush>
        {d ? (
          <div className={`table-wrap${r.isFetching ? " busy" : ""}`}><table className="data">
            <thead><tr><th>Base</th><th style={WRAP}>{tr("Règle", "Rule")}</th><th>{tr("Fraction d'année", "Year fraction")}</th><th>{tr("En jours sur 360", "In days over 360")}</th></tr></thead>
            <tbody>{d.rows.map((x) => (
              <tr key={x.convention}>
                <td className="strong">{x.convention === "ACT/ACT" ? "ACT/ACT ISDA" : x.convention}</td>
                <td className="muted" style={WRAP}>{RULES[x.convention] ? tr(...RULES[x.convention]) : ""}</td>
                <td style={{ fontWeight: x.value === lo || x.value === hi ? 600 : undefined }}>{x.value === null ? "—" : num(x.value, 6)}</td>
                <td>{x.value === null ? "—" : num(x.value * 360, 2)}</td>
              </tr>
            ))}</tbody>
          </table></div>
        ) : <div className="card-body"><Skeleton height={300} /></div>}
      </Card>
      <Card title={tr("Exemples du guide, recalculés", "The guide's examples, recomputed")} flush>
          {d ? (
            <div className="table-wrap"><table className="data">
              <tbody>
                {d.examples.map((e) => <tr key={e.id}><td className="strong">ACT/ACT ISDA</td><td>{numDay(e.start)} → {numDay(e.end)}</td><td>{num(e.value, 6)}</td><td>{ok(Math.abs(e.value - e.expected) < 1e-12)}</td></tr>)}
                {d.rolls.map((x) => <tr key={x.id}><td className="strong" style={{ whiteSpace: "normal" }}>{tr(...ROLL_EX[x.id])}</td><td>{numDay(x.start)} + 1 {tr("mois", "month")}</td><td>{numDay(x.value)}</td><td>{ok(x.value === x.expected)}</td></tr>)}
              </tbody>
            </table></div>
          ) : <div className="card-body"><Skeleton height={200} /></div>}
      </Card>
    </>
  );
}

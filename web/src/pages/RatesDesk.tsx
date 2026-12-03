import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { ratesDeskApi, type Currency, type DateInfo, type FRARequest, type RollRule, type ScheduleRequest } from "../api/client";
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
  const [req, setReq] = useState<ScheduleRequest>({ currency: "EUR", trade: "2025-09-26", years: 5, frequency: 2, roll: "modified_following", end_of_month: false, rate: 0.0325, notional: 10_000_000 });
  const set = (patch: Partial<ScheduleRequest>) => setReq((r) => ({ ...r, ...patch }));
  const debounced = useDebounced(req);
  const s = useQuery({ queryKey: ["schedule", debounced], queryFn: () => ratesDeskApi.schedule(debounced), placeholderData: keepPreviousData, retry: false, enabled: !!debounced.trade });
  const d = s.data;
  const ref = d?.interest.thirty360;
  const bases = [["30/360", "thirty360"], ["ACT/360", "act360"], ["ACT/365F", "act365"], ["ACT/ACT", "actact"]] as const;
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
                <SelectField label={tr("Fréquence", "Frequency")} value={req.frequency} onChange={(f) => set({ frequency: Number(f) })} options={[
                  { value: 1, label: tr("Annuelle", "Annual") }, { value: 2, label: tr("Semestrielle", "Semi-annual") }, { value: 4, label: tr("Trimestrielle", "Quarterly") }]} />
              </div>
              <SelectField label={tr("Report des jours non ouvrés", "Business-day rolling")} value={req.roll} onChange={(roll: RollRule) => set({ roll })} options={[
                { value: "modified_following", label: "Modified following" }, { value: "following", label: "Following" },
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
              cela change de mois : on recule alors. La <b>règle de fin de mois</b> garde tous les paiements au dernier jour ouvré quand le départ en est un. La <b>base</b> dit combien d'intérêts courent entre deux dates. L'exemple par
              défaut est un swap EUR 5 ans négocié un vendredi.
            </>, <>
              A cash flow always falls on a business day. <b>Following</b> moves it to the next business day; <b>modified following</b> does
              too, unless that changes month: it then moves back. The <b>end-of-month rule</b> keeps every payment on the last business day when the start is one. The <b>day count</b> says how much interest accrues between two
              dates. The default example is a 5-year EUR swap traded on a Friday.
            </>)}
          </p>
          <div className="grid cols-4">
            <Stat label={tr("Date d'effet", "Effective date")} value={d ? shortDay(d.effective) : "—"} foot={d ? tr(`Négocié le ${day(d.trade)}`, `Traded ${day(d.trade)}`) : undefined} busy={s.isFetching} />
            <Stat label={tr("Échéance", "Maturity")} value={d ? shortDay(d.maturity) : "—"} foot={d ? d.maturity.slice(0, 4) : undefined} busy={s.isFetching} />
            <Stat label={tr("Dates décalées", "Dates moved")} value={d ? `${d.moved} / ${d.rows.length}` : "—"} foot={d ? tr(`Calendrier ${d.calendar}`, `${d.calendar} calendar`) : undefined} busy={s.isFetching} />
            <Stat label={tr("Intérêts 30/360", "30/360 interest")} value={money(ref, req.currency)} foot={tr("Somme, non actualisée", "Sum, undiscounted")} busy={s.isFetching} />
          </div>
          <Card title={tr("Échéances", "Payment dates")} flush>
            {d ? (
              <div className={`table-wrap${s.isFetching ? " busy" : ""}`} style={{ maxHeight: 460, overflowY: "auto" }}>
                <table className="data">
                  <thead><tr><th>{tr("Paiement", "Payment")}</th><th>{tr("Report", "Roll")}</th><th>Fixing</th><th>{tr("Jours", "Days")}</th><th>30/360</th><th>ACT/360</th><th>ACT/ACT</th></tr></thead>
                  <tbody>{d.rows.map((r) => (
                    <tr key={r.date}><td className="strong">{day(r.date)}</td><td className="muted">{why(r) || "—"}</td><td>{shortDay(r.fixing)}</td><td>{r.days}</td>
                      <td>{num(r.tau_thirty360, 5)}</td><td>{num(r.tau_act360, 5)}</td><td>{num(r.tau_actact, 5)}</td></tr>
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

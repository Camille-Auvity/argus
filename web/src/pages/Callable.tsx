import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { hullWhiteApi, type CallableRequest } from "../api/client";
import { EChart } from "../components/EChart";
import { ProvenancePanel } from "../components/ProvenancePanel";
import { Card, Check, ErrorBox, InfoBox, NumberField, Segmented, Skeleton, Stat } from "../components/ui";
import { num, pct } from "../lib/format";
import { useDebounced } from "../lib/hooks";
import { tr } from "../lib/i18n";
import type { ChartPalette } from "../lib/theme";

/** Callable and puttable bonds in the Hull-White tree: option value, OAS, effective duration and negative convexity. */

const GRID = { left: 8, right: 18, top: 56, bottom: 26, containLabel: true };
const CCY = [{ value: "EUR" as const, label: "EUR" }, { value: "USD" as const, label: "USD" }];
const price = (x: number | null | undefined, d = 3) => (x == null ? "—" : num(x, d));
const yrs = (t: number) => tr(`${num(t, t % 1 ? 1 : 0)} a`, `${num(t, t % 1 ? 1 : 0)}y`);

export default function CallablePage() {
  const [req, setReq] = useState<CallableRequest>({
    currency: "EUR", maturity_years: 10, coupon: 0.035, frequency: 1, kind: "callable", first_exercise_years: 3, schedule: "annual",
    strike: 100, calibrate: "sigma", vol: 0.009, a: 0.03, sigma: 0.009, market_price: null, steps_per_year: 48,
  });
  const [useMarket, setUseMarket] = useState(false);
  const set = (patch: Partial<CallableRequest>) => setReq((r) => ({ ...r, ...patch }));
  const body = { ...req, market_price: useMarket ? (req.market_price ?? 98) : null };
  const debounced = useDebounced(body, 400);
  const { data, error, isFetching } = useQuery({ queryKey: ["callable", debounced], queryFn: () => hullWhiteApi.callable(debounced), placeholderData: keepPreviousData, retry: false });
  const holder = req.kind === "puttable";
  const name = holder ? tr("Puttable", "Puttable") : tr("Callable", "Callable");

  const profileOption = useCallback((p: ChartPalette) => ({
    legend: {}, grid: GRID, tooltip: { trigger: "axis", valueFormatter: (v: number) => num(v, 3) },
    xAxis: { type: "category", data: data?.profile.shift_bp.map((s) => `${s > 0 ? "+" : ""}${num(s, 0)} bp`) ?? [], name: tr("choc parallèle de la courbe", "parallel curve shift"), nameLocation: "middle", nameGap: 26 },
    yAxis: { type: "value", scale: true, axisLabel: { formatter: (v: number) => num(v, 0) } },
    series: data ? [
      { type: "line", name: tr("Sans option", "Straight"), color: p.muted, lineStyle: { width: 1.8, type: "dashed" }, symbolSize: 4, data: data.profile.straight },
      { type: "line", name, color: p.series[0], lineStyle: { width: 2.6 }, symbolSize: 6, data: data.profile.bond },
      ...(holder ? [] : [{ type: "line", name: tr("Prix de call", "Call price"), color: p.series[2], symbol: "none", lineStyle: { width: 1.2 }, data: data.profile.bond.map(() => req.strike) }]),
    ] : [],
  }), [data, holder, name, req.strike]);

  const boundaryOption = useCallback((p: ChartPalette) => ({
    grid: { ...GRID, top: 24 }, tooltip: { trigger: "axis", valueFormatter: (v: number) => pct(v, 2) },
    xAxis: { type: "value", name: tr("date d'exercice (années)", "exercise date (years)"), nameLocation: "middle", nameGap: 26 },
    yAxis: { type: "value", scale: true, axisLabel: { formatter: (v: number) => pct(v, 1) } },
    series: data ? [{ type: "line", step: "middle", name: tr("Taux court critique", "Critical short rate"), color: p.series[1], lineStyle: { width: 2.4 }, symbolSize: 6,
      data: data.boundary.filter((b) => b.rate != null).map((b) => [b.time, b.rate]) }] : [],
  }), [data]);

  const sigmaOption = useCallback((p: ChartPalette) => ({
    grid: { ...GRID, top: 24 }, tooltip: { trigger: "axis", valueFormatter: (v: number) => num(v, 3) },
    xAxis: { type: "category", data: data?.by_sigma.sigma.map((s) => `${num(s * 1e4, 0)} bp`) ?? [], name: tr("vol du taux court σ", "short-rate vol σ"), nameLocation: "middle", nameGap: 26 },
    yAxis: { type: "value", scale: true, axisLabel: { formatter: (v: number) => num(v, 1) } },
    series: data ? [
      { type: "bar", name, color: p.series[0], barMaxWidth: 22, data: data.by_sigma.price },
      { type: "line", name: tr("Sans option", "Straight"), color: p.muted, symbol: "none", lineStyle: { width: 1.5, type: "dashed" }, data: data.by_sigma.price.map(() => data.straight) },
    ] : [],
  }), [data, name]);

  return (
    <div className="grid">
      <p className="explainer" style={{ margin: 0 }}>
        {tr(<>
          Une obligation <b>callable</b> laisse à l'émetteur le droit de la rembourser par anticipation à un prix fixé : c'est une obligation
          classique <b>moins</b> une option bermudéenne de remboursement, très proche d'une swaption bermudéenne receveuse. Une <b>puttable</b> laisse au porteur le droit de la revendre : elle vaut
          l'obligation <b>plus</b> l'option. L'arbre de Hull-White, calé sur la courbe et sur les swaptions de mêmes dates, décide à chaque date
          s'il vaut mieux exercer.
        </>, <>
          A <b>callable</b> bond lets the issuer redeem it early at a set price: it is a plain bond <b>minus</b> a Bermudan redemption option, very close to a Bermudan receiver swaption.
          A <b>puttable</b> lets the holder sell it back: it is worth the bond <b>plus</b> the option. The Hull-White tree, fitted to the curve and to
          swaptions of the same dates, decides at each date whether exercising is better.
        </>)}
      </p>
      <div className="split">
        <div className="sticky">
          <Card title={tr("Obligation", "Bond")}>
            <div className="form">
              <Segmented label={tr("Devise", "Currency")} value={req.currency} onChange={(currency) => set({ currency })} options={CCY} />
              <Segmented label={tr("Option", "Option")} value={req.kind} onChange={(kind) => set({ kind })} options={[{ value: "callable", label: tr("Callable (émetteur)", "Callable (issuer)") }, { value: "puttable", label: tr("Puttable (porteur)", "Puttable (holder)") }]} />
              <div className="form-row">
                <NumberField label={tr("Coupon", "Coupon")} value={req.coupon} suffix="%" scale={100} min={0} max={20} digits={3} step={0.25} onChange={(coupon) => set({ coupon })} />
                <NumberField label={tr("Échéance", "Maturity")} value={req.maturity_years} suffix={tr("ans", "years")} min={2} max={30} digits={0} onChange={(v) => set({ maturity_years: Math.round(v) })} />
              </div>
              <Segmented label={tr("Coupons par an", "Coupons a year")} value={req.frequency} onChange={(frequency) => set({ frequency })} options={[{ value: 1 as const, label: "1" }, { value: 2 as const, label: "2" }]} />
              <div className="form-row">
                <NumberField label={tr("Premier exercice", "First exercise")} value={req.first_exercise_years} suffix={tr("ans", "years")} min={1} max={29} digits={0} onChange={(v) => set({ first_exercise_years: Math.round(v) })} />
                <NumberField label={tr("Prix d'exercice", "Exercise price")} value={req.strike} min={50} max={150} digits={2} step={0.5} onChange={(strike) => set({ strike })} />
              </div>
              <Segmented label={tr("Dates d'exercice", "Exercise dates")} value={req.schedule} onChange={(schedule) => set({ schedule })} options={[
                { value: "annual", label: tr("Annuelles", "Annual") }, { value: "coupon", label: tr("Chaque coupon", "Every coupon") }, { value: "once", label: tr("Une seule", "Once") }]} />
              <Check label={tr("Prix de marché connu (calcule l'OAS)", "Market price known (gives the OAS)")} checked={useMarket} onChange={setUseMarket} />
              {useMarket && <NumberField label={tr("Prix de marché (pied de coupon)", "Market price (clean)")} value={req.market_price ?? 98} min={20} max={200} digits={3} step={0.25} onChange={(market_price) => set({ market_price })} />}
            </div>
          </Card>
          <Card title={tr("Modèle", "Model")}>
            <div className="form">
              <Segmented label={tr("Vol du taux court", "Short-rate vol")} value={req.calibrate} onChange={(calibrate) => set({ calibrate })} options={[
                { value: "sigma", label: tr("Calée sur swaptions", "Fitted to swaptions") }, { value: "none", label: tr("Saisie", "Typed") }]} />
              {req.calibrate === "sigma"
                ? <NumberField label={tr("Vol normale des swaptions", "Swaption normal vol")} value={req.vol} suffix="bp" scale={1e4} min={1} max={500} digits={0} onChange={(vol) => set({ vol })}
                    hint={tr("Co-terminales ATM des dates d'exercice : hypothèse saisie", "ATM co-terminals of the exercise dates: a typed assumption")} />
                : <NumberField label="σ" value={req.sigma} suffix="bp" scale={1e4} min={1} max={500} digits={0} onChange={(sigma) => set({ sigma })} />}
              <NumberField label={tr("Retour à la moyenne a", "Mean reversion a")} value={req.a} min={0.001} max={1} step={0.01} digits={3} onChange={(a) => set({ a })} />
            </div>
          </Card>
        </div>
        <div className="grid">
          <ErrorBox error={error} />
          <div className="grid cols-4">
            <Stat label={tr(`Prix ${holder ? "puttable" : "callable"}`, `${name} price`)} value={price(data?.price)} foot={data ? tr(`Sans option : ${price(data.straight)}`, `Straight: ${price(data.straight)}`) : undefined} busy={isFetching} />
            <Stat label={holder ? tr("Option de revente (porteur)", "Put option (holder)") : tr("Option de remboursement (émetteur)", "Call option (issuer)")} value={price(data?.option)}
              foot={data ? tr(`σ = ${num(data.sigma * 1e4, 0)} bp, a = ${num(data.a, 3)}`, `σ = ${num(data.sigma * 1e4, 0)} bp, a = ${num(data.a, 3)}`) : undefined} busy={isFetching} />
            <Stat label={tr("Duration effective", "Effective duration")} value={data ? num(data.effective.duration, 2) : "—"}
              foot={data ? tr(`Sans option : ${num(data.effective_straight.duration, 2)}`, `Straight: ${num(data.effective_straight.duration, 2)}`) : undefined} busy={isFetching} />
            <Stat label={data?.oas != null ? "OAS" : tr("Convexité effective", "Effective convexity")}
              value={data ? (data.oas != null ? `${num(data.oas * 1e4, 1)} bp` : num(data.effective.convexity, 1)) : "—"}
              foot={data ? (data.oas != null ? tr(`Convexité effective ${num(data.effective.convexity, 1)}`, `Effective convexity ${num(data.effective.convexity, 1)}`)
                : tr(`Sans option : ${num(data.effective_straight.convexity, 1)}`, `Straight: ${num(data.effective_straight.convexity, 1)}`)) : undefined} busy={isFetching} />
          </div>
          <Card title={tr("Prix selon le niveau des taux", "Price against the level of rates")}>
            {data ? <EChart option={profileOption} height={320} ariaLabel={tr("Prix de l'obligation avec et sans option selon un choc de la courbe", "Bond price with and without the option against a curve shift")} /> : <Skeleton height={300} />}
          </Card>
          <div className="grid cols-2">
            <Card title={tr("Frontière d'exercice", "Exercise boundary")}>
              {data && data.boundary.some((b) => b.rate != null)
                ? <EChart option={boundaryOption} height={270} ariaLabel={tr("Taux court au-delà duquel l'option est exercée", "Short rate beyond which the option is exercised")} />
                : data ? <InfoBox>{tr("L'option n'est exercée sur aucun nœud de l'arbre.", "The option is exercised at no node of the tree.")}</InfoBox> : <Skeleton height={250} />}
            </Card>
            <Card title={tr("Ce que fait la volatilité", "What volatility does")}>
              {data ? <EChart option={sigmaOption} height={270} ariaLabel={tr("Prix selon la vol du taux court", "Price against the short-rate vol")} /> : <Skeleton height={250} />}
            </Card>
          </div>
          <Card title={tr("Rendements", "Yields")} flush>
            {data ? (
              <div className="table-wrap"><table className="data">
                <thead><tr><th>{tr("Remboursement", "Redemption")}</th><th>{tr("Prix", "Price")}</th><th>{tr("Rendement", "Yield")}</th></tr></thead>
                <tbody>
                  {data.yields.map((y) => (
                    <tr key={y.date}><td className="strong">{tr(`${holder ? "Revente" : "Call"} à ${yrs(y.date)}`, `${holder ? "Put" : "Call"} in ${yrs(y.date)}`)}</td><td>{num(req.strike, 2)}</td>
                      <td>{pct(y.yield, 3)}{y.yield === data.worst && <span className="muted"> · {holder ? tr("le meilleur", "best") : tr("le pire", "worst")}</span>}</td></tr>
                  ))}
                  <tr><td className="strong">{tr(`Échéance ${yrs(req.maturity_years)}`, `Maturity ${yrs(req.maturity_years)}`)}</td><td>100</td>
                    <td>{pct(data.ytm, 3)}{data.ytm === data.worst && <span className="muted"> · {holder ? tr("le meilleur", "best") : tr("le pire", "worst")}</span>}</td></tr>
                </tbody>
              </table></div>
            ) : <div className="card-body"><Skeleton height={160} /></div>}
          </Card>
          <InfoBox>{tr(
            "Quand les taux baissent, le prix d'une obligation classique monte sans limite, mais celui d'une callable bute sur le prix de call : l'émetteur rembourserait pour se refinancer moins cher. La courbe s'aplatit, la convexité devient négative et la duration effective raccourcit. La puttable fait l'inverse : son prix est soutenu par le prix de revente quand les taux montent. Le rendement au pire (yield to worst) suppose un remboursement à la date la plus défavorable au porteur ; l'OAS est le spread constant au-dessus du taux court qui retrouve un prix de marché, une fois l'option valorisée.",
            "When rates fall, a plain bond's price rises without limit, but a callable's is capped by the call price: the issuer would redeem to refinance more cheaply. The curve flattens, convexity turns negative and the effective duration shortens. The puttable does the opposite: its price is supported by the put price when rates rise. The yield to worst assumes redemption at the date least favourable to the holder; the OAS is the constant spread over the short rate that matches a market price once the option is valued.")}</InfoBox>
          <ProvenancePanel p={data?.provenance} busy={isFetching} />
        </div>
      </div>
    </div>
  );
}

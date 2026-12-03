import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { hullWhiteApi, type HWRequest } from "../api/client";
import { EChart } from "../components/EChart";
import { ProvenancePanel } from "../components/ProvenancePanel";
import { Card, ErrorBox, InfoBox, NumberField, Segmented, Skeleton, Stat } from "../components/ui";
import { money, num, pct } from "../lib/format";
import { useDebounced } from "../lib/hooks";
import { tr } from "../lib/i18n";
import type { ChartPalette } from "../lib/theme";

/** Hull-White one-factor model on the market curve: calibration to co-terminal swaptions and Bermudan swaption by tree. */

const GRID = { left: 8, right: 18, top: 56, bottom: 26, containLabel: true };
const CCY = [{ value: "EUR" as const, label: "EUR" }, { value: "USD" as const, label: "USD" }];
const nbp = (x: number | null | undefined, d = 1) => (x == null ? "—" : `${num(x * 1e4, d)} bp`);

export default function HullWhitePage() {
  const [req, setReq] = useState<HWRequest>({
    currency: "EUR", final_years: 10, first_exercise_years: 1, kind: "payer", strike: null, notional: 10_000_000,
    calibrate: "sigma", a: 0.03, sigma: 0.009, vol: 0.009, steps_per_year: 48,
  });
  const set = (patch: Partial<HWRequest>) => setReq((r) => ({ ...r, ...patch }));
  const debounced = useDebounced(req, 400);
  const { data, error, isFetching } = useQuery({ queryKey: ["hull-white", debounced], queryFn: () => hullWhiteApi.price(debounced), placeholderData: keepPreviousData, retry: false });
  const ccy = req.currency;

  const stripOption = useCallback((p: ChartPalette) => ({
    legend: {}, grid: GRID, tooltip: { trigger: "axis", valueFormatter: (v: number) => money(v, ccy) },
    xAxis: { type: "category", data: data?.strip.map((s) => `${s.expiry}y×${s.tenor}y`) ?? [], name: tr("swaption co-terminale", "co-terminal swaption"), nameLocation: "middle", nameGap: 26 },
    yAxis: { type: "value", axisLabel: { formatter: (v: number) => money(v, ccy) } },
    series: data ? [
      { type: "bar", name: tr("Marché (Bachelier)", "Market (Bachelier)"), color: p.muted, barMaxWidth: 18, data: data.strip.map((s) => s.market) },
      { type: "bar", name: tr("Hull-White (Jamshidian)", "Hull-White (Jamshidian)"), color: p.series[0], barMaxWidth: 18, data: data.strip.map((s) => s.model) },
      { type: "line", name: tr("Bermudéenne", "Bermudan"), color: p.series[1], symbol: "none", lineStyle: { width: 2, type: "dashed" }, data: data.strip.map(() => data.bermudan) },
    ] : [],
  }), [data, ccy]);

  const boundaryOption = useCallback((p: ChartPalette) => ({
    legend: {}, grid: GRID, tooltip: { trigger: "axis", valueFormatter: (v: number) => pct(v, 2) },
    xAxis: { type: "value", min: 0, name: tr("date d'exercice (années)", "exercise date (years)"), nameLocation: "middle", nameGap: 26 },
    yAxis: { type: "value", scale: true, axisLabel: { formatter: (v: number) => pct(v, 1) } },
    series: data ? [
      { type: "line", step: "middle", name: tr("Taux swap critique", "Critical swap rate"), color: p.series[0], lineStyle: { width: 2.4 }, symbolSize: 6, data: data.boundary.expiry.map((t, i) => [t, data.boundary.rate[i]]) },
      { type: "line", name: tr("Forward du swap restant", "Forward of the remaining swap"), color: p.muted, symbolSize: 4, lineStyle: { width: 1.5, type: "dashed" }, data: data.strip.map((s, i) => [data.boundary.expiry[i], s.forward]) },
      { type: "line", name: "Strike", color: p.series[2], symbol: "none", lineStyle: { width: 1.5 }, data: data.boundary.expiry.map((t) => [t, data.strike]) },
    ] : [],
  }), [data]);

  const meanRevOption = useCallback((p: ChartPalette) => ({
    legend: {}, grid: GRID, tooltip: { trigger: "axis", valueFormatter: (v: number) => money(v, ccy) },
    xAxis: { type: "category", data: data?.by_a.a.map((a) => num(a, 3)) ?? [], name: tr("retour à la moyenne a (σ recalé à chaque fois)", "mean reversion a (σ refitted each time)"), nameLocation: "middle", nameGap: 26 },
    yAxis: { type: "value", scale: true, axisLabel: { formatter: (v: number) => money(v, ccy) } },
    series: data ? [
      { type: "line", name: tr("Bermudéenne", "Bermudan"), color: p.series[1], lineStyle: { width: 2.4 }, data: data.by_a.bermudan },
      { type: "line", name: tr("Plus chère des européennes", "Dearest European"), color: p.series[0], lineStyle: { width: 2 }, data: data.by_a.max_european },
    ] : [],
  }), [data, ccy]);

  const capsOption = useCallback((p: ChartPalette) => ({
    grid: { ...GRID, top: 24 }, tooltip: { trigger: "axis", valueFormatter: (v: number) => nbp(v) },
    xAxis: { type: "category", data: data?.caps.expiry.map((t) => tr(`${t} a`, `${t}y`)) ?? [], name: tr("échéance du caplet", "caplet expiry"), nameLocation: "middle", nameGap: 26 },
    yAxis: { type: "value", scale: true, axisLabel: { formatter: (v: number) => `${num(v * 1e4, 0)} bp` } },
    series: [{ type: "line", name: tr("Vol normale implicite", "Implied normal vol"), color: p.series[2], lineStyle: { width: 2.4 }, data: data?.caps.normal_vol ?? [] }],
  }), [data]);

  return (
    <div className="grid">
      <p className="explainer" style={{ margin: 0 }}>
        {tr(<>
          Le modèle de <b>Hull-White</b> fait suivre au taux court un processus d'Ornstein-Uhlenbeck, dr = [θ(t) − a·r]·dt + σ·dW,
          dont la dérive θ(t) recolle exactement la courbe du jour. Deux paramètres : <b>a</b> le retour à la moyenne, <b>σ</b> la vol
          du taux court. Calé sur des swaptions européennes, il valorise ce que les formules de Black ne savent pas traiter : la
          <b> swaption bermudéenne</b>, qui laisse choisir chaque année s'il faut entrer dans le swap.
        </>, <>
          The <b>Hull-White</b> model makes the short rate an Ornstein-Uhlenbeck process, dr = [θ(t) − a·r]·dt + σ·dW, whose drift θ(t)
          fits today's curve exactly. Two parameters: <b>a</b> the mean reversion, <b>σ</b> the short-rate vol. Fitted to European
          swaptions, it values what Black formulas cannot: the <b>Bermudan swaption</b>, which lets the holder choose every year
          whether to enter the swap.
        </>)}
      </p>
      <div className="split">
        <div className="sticky">
          <Card title={tr("Bermudéenne", "Bermudan")}>
            <div className="form">
              <Segmented label={tr("Devise", "Currency")} value={req.currency} onChange={(currency) => set({ currency })} options={CCY} />
              <Segmented label={tr("Type", "Type")} value={req.kind} onChange={(kind) => set({ kind })} options={[{ value: "payer", label: tr("Payeuse", "Payer") }, { value: "receiver", label: tr("Receveuse", "Receiver") }]} />
              <div className="form-row">
                <NumberField label={tr("Premier exercice", "First exercise")} value={req.first_exercise_years} suffix={tr("ans", "years")} min={1} max={29} digits={0} onChange={(v) => set({ first_exercise_years: Math.round(v) })} />
                <NumberField label={tr("Fin du swap", "Swap end")} value={req.final_years} suffix={tr("ans", "years")} min={2} max={30} digits={0} onChange={(v) => set({ final_years: Math.round(v) })} />
              </div>
              <NumberField label="Strike" value={req.strike ?? data?.strike ?? 0.03} suffix="%" scale={100} min={-5} max={50} digits={3} step={0.25} onChange={(strike) => set({ strike })}
                hint={req.strike == null ? tr("À la monnaie de la plus longue swaption", "At the money of the longest swaption") : undefined} />
              <NumberField label={tr("Nominal", "Notional")} value={req.notional} min={1} digits={0} step={1_000_000} onChange={(notional) => set({ notional })} />
            </div>
          </Card>
          <Card title={tr("Modèle", "Model")}>
            <div className="form">
              <NumberField label={tr("Vol normale des co-terminales", "Normal vol of the co-terminals")} value={req.vol} suffix="bp" scale={1e4} min={1} max={500} digits={0} onChange={(vol) => set({ vol })}
                hint={tr("La même pour toutes : hypothèse saisie", "The same for all: a typed assumption")} />
              <Segmented label={tr("Calibration", "Calibration")} value={req.calibrate} onChange={(calibrate) => set({ calibrate })} options={[
                { value: "sigma", label: tr("σ (a fixé)", "σ (a fixed)") }, { value: "both", label: tr("a et σ", "a and σ") }, { value: "none", label: tr("Aucune", "None") }]} />
              <div className="form-row">
                <NumberField label={tr("Retour à la moyenne a", "Mean reversion a")} value={req.a} min={0.001} max={1} step={0.01} digits={3} onChange={(a) => set({ a })} />
                {req.calibrate === "none" && <NumberField label="σ" value={req.sigma} suffix="bp" scale={1e4} min={1} max={500} digits={0} onChange={(sigma) => set({ sigma })} />}
              </div>
            </div>
          </Card>
        </div>
        <div className="grid">
          <ErrorBox error={error} />
          <div className="grid cols-4">
            <Stat label={tr("Bermudéenne", "Bermudan")} value={money(data?.bermudan, ccy)} foot={data ? tr(`${num((data.bermudan / req.notional) * 1e4, 1)} bp du nominal`, `${num((data.bermudan / req.notional) * 1e4, 1)} bp of notional`) : undefined} busy={isFetching} />
            <Stat label={tr("Plus chère des européennes", "Dearest European")} value={money(data?.max_european, ccy)} foot={data ? tr(`Exercice à ${data.best_expiry} an`, `Exercise in ${data.best_expiry}y`) : undefined} busy={isFetching} />
            <Stat label={tr("Option de choisir la date", "Option to choose the date")} value={money(data?.switch_premium, ccy)} foot={data ? tr(`${pct(data.switch_premium / data.max_european, 0)} de plus`, `${pct(data.switch_premium / data.max_european, 0)} more`) : undefined} busy={isFetching} />
            <Stat label={tr("Paramètres", "Parameters")} value={data ? `a ${num(data.a, 3)} · σ ${num(data.sigma * 1e4, 0)} bp` : "—"} foot={data?.rmse_bp != null ? tr(`Erreur de calibration ${num(data.rmse_bp, 2)} bp`, `Calibration error ${num(data.rmse_bp, 2)} bp`) : tr("Saisis", "Typed")} busy={isFetching} />
          </div>
          <Card title={tr("Rangée co-terminale : marché, modèle et bermudéenne", "Co-terminal strip: market, model and Bermudan")}>
            {data ? <EChart option={stripOption} height={320} ariaLabel={tr("Prix des swaptions co-terminales et de la bermudéenne", "Co-terminal swaption prices and the Bermudan")} /> : <Skeleton height={300} />}
          </Card>
          <div className="grid cols-2">
            <Card title={tr("Frontière d'exercice", "Exercise boundary")}>
              {data ? <EChart option={boundaryOption} height={290} ariaLabel={tr("Taux swap au-delà duquel exercer", "Swap rate beyond which to exercise")} /> : <Skeleton height={270} />}
            </Card>
            <Card title={tr("Ce que fait le retour à la moyenne", "What mean reversion does")}>
              {data && data.by_a.a.length ? <EChart option={meanRevOption} height={290} ariaLabel={tr("Prix selon a, à rangée de vols fixée", "Price against a, at a fixed vol strip")} />
                : data ? <InfoBox>{tr("Disponible quand σ est calé sur la rangée.", "Available when σ is fitted to the strip.")}</InfoBox> : <Skeleton height={270} />}
            </Card>
          </div>
          <Card title={tr("Vols de caplets impliquées par le modèle", "Caplet vols implied by the model")}>
            {data ? <EChart option={capsOption} height={240} ariaLabel={tr("Vol normale implicite des caplets selon l'échéance", "Implied normal caplet vol by expiry")} /> : <Skeleton height={220} />}
          </Card>
          <InfoBox>{tr(
            "Avec un seul facteur, toutes les maturités bougent ensemble ; le retour à la moyenne a amortit les chocs sur les taux longs et règle donc la corrélation effective entre les swaps des différentes dates. À rangée de vols européennes identique, une valeur plus forte de a rend la bermudéenne plus chère : les swaps de dates différentes sont moins corrélés, et le choix de la date vaut davantage. a ne se lit pas sur les européennes seules, c'est un paramètre de risque de modèle. La frontière d'exercice est le taux swap au-delà duquel il vaut mieux entrer dans le swap qu'attendre ; elle reste au-dessus du strike (payeuse) car attendre garde de la valeur. Les vols sont des hypothèses saisies, pas des cotations.",
            "With a single factor, all maturities move together; mean reversion a damps shocks on long rates and so sets the effective correlation between the swaps of the different dates. At an identical European vol strip, a larger a makes the Bermudan dearer: swaps of different dates are less correlated, and choosing the date is worth more. a cannot be read on Europeans alone: it is a model-risk parameter. The exercise boundary is the swap rate beyond which entering the swap beats waiting; it stays above the strike (payer) because waiting keeps value. Vols are typed assumptions, not quotes.")}</InfoBox>
          <ProvenancePanel p={data?.provenance} busy={isFetching} />
        </div>
      </div>
    </div>
  );
}

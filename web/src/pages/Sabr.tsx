import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { ApiError, sabrApi, type SabrLabRequest, type ZabrRequest } from "../api/client";
import { EChart } from "../components/EChart";
import { ProvenancePanel } from "../components/ProvenancePanel";
import { Card, ErrorBox, InfoBox, NumberField, Segmented, SelectField, Skeleton, Stat } from "../components/ui";
import { num, pct } from "../lib/format";
import { useDebounced, useTicker } from "../lib/hooks";
import { tr } from "../lib/i18n";
import type { ChartPalette } from "../lib/theme";

/** SABR: a laboratory on the parameters (rates, normal vols) and a calibration on a real listed equity smile. */

const GRID = { left: 8, right: 18, top: 56, bottom: 26, containLabel: true };
const nbp = (x: number | null | undefined, d = 1) => (x == null ? "—" : `${num(x * 1e4, d)} bp`);

export default function SabrPage() {
  const [part, setPart] = useState<"lab" | "zabr" | "equity">("lab");
  return (
    <div className="grid">
      <p className="explainer" style={{ margin: 0 }}>
        {tr(<>
          Le <b>SABR</b> fait suivre au forward la dynamique dF = α·F<sup>β</sup>·dW, avec une volatilité α elle-même aléatoire
          (dα = ν·α·dZ, corrélation ρ entre les deux). Hagan et al. (2002) en tirent une formule approchée de la vol implicite :
          c'est le modèle de smile standard des marchés de taux. Quatre paramètres : <b>α</b> le niveau, <b>β</b> le lien entre
          niveau des taux et vol, <b>ρ</b> le skew, <b>ν</b> la courbure.
        </>, <>
          <b>SABR</b> makes the forward follow dF = α·F<sup>β</sup>·dW, with a volatility α that is itself random (dα = ν·α·dZ,
          correlation ρ between the two). Hagan et al. (2002) derive an approximate formula for the implied vol: it is the
          standard smile model of rate markets. Four parameters: <b>α</b> the level, <b>β</b> the link between rate level and
          vol, <b>ρ</b> the skew, <b>ν</b> the curvature.
        </>)}
      </p>
      <Segmented value={part} onChange={setPart} options={[
        { value: "lab", label: tr("Laboratoire (taux)", "Laboratory (rates)") },
        { value: "zabr", label: tr("ZABR et smile sans arbitrage", "ZABR and arbitrage-free smile") },
        { value: "equity", label: tr("Calibration sur un smile réel", "Calibration on a real smile") }]} />
      {part === "lab" ? <Lab /> : part === "zabr" ? <Zabr /> : <Equity />}
    </div>
  );
}

// ----------------------------------------------------------------------------- laboratory

function Lab() {
  const [req, setReq] = useState<SabrLabRequest>({ forward: 0.03, expiry: 2, atm_vol_normal: 0.009, beta: 0.5, rho: -0.3, nu: 0.4, shift: 0, mc_paths: 40_000 });
  const set = (patch: Partial<SabrLabRequest>) => setReq((r) => ({ ...r, ...patch }));
  const debounced = useDebounced(req, 400);
  const { data, error, isFetching } = useQuery({ queryKey: ["sabr-lab", debounced], queryFn: () => sabrApi.lab(debounced), placeholderData: keepPreviousData, retry: false });

  const xAxis = { type: "value", min: "dataMin", max: "dataMax", name: "strike", nameLocation: "middle", nameGap: 26, axisLabel: { formatter: (v: number) => pct(v, 1), showMinLabel: false, showMaxLabel: false } };
  const smileOption = useCallback((p: ChartPalette) => ({
    legend: {}, grid: GRID, tooltip: { trigger: "axis" }, xAxis,
    yAxis: [{ type: "value", scale: true, axisLabel: { formatter: (v: number) => `${num(v * 1e4, 0)} bp` } },
      { type: "value", scale: true, splitLine: { show: false }, axisLabel: { formatter: (v: number) => pct(v, 0) } }],
    series: [
      { type: "line", name: tr("Vol normale (gauche)", "Normal vol (left)"), showSymbol: false, color: p.series[0], lineStyle: { width: 2.4 }, tooltip: { valueFormatter: (v: number) => nbp(v) }, data: data?.strikes.map((k, i) => [k, data.normal[i]]) ?? [] },
      { type: "line", name: tr("Vol de Black (droite)", "Black vol (right)"), yAxisIndex: 1, showSymbol: false, color: p.series[1], lineStyle: { width: 2 }, tooltip: { valueFormatter: (v: number) => pct(v, 2) }, data: data?.strikes.map((k, i) => [k, data.black[i]]) ?? [] },
      { type: "scatter", name: tr("Monte Carlo (gauche)", "Monte Carlo (left)"), symbolSize: 8, color: p.series[2], tooltip: { valueFormatter: (v: number) => nbp(v) }, data: data?.mc.map((m) => [m.strike, m.mc_normal]) ?? [] },
    ],
  }), [data]);

  const effectOption = useCallback((key: "rho" | "nu" | "beta") => (p: ChartPalette) => ({
    legend: {}, grid: GRID, tooltip: { trigger: "axis", valueFormatter: (v: number) => nbp(v) }, xAxis,
    yAxis: { type: "value", scale: true, axisLabel: { formatter: (v: number) => `${num(v * 1e4, 0)} bp` } },
    series: (data?.effects[key] ?? []).map((e, i) => ({ type: "line", name: `${key === "rho" ? "ρ" : key === "nu" ? "ν" : "β"} = ${num(e.value, 1)}${e.normal.every((v) => v === null) ? tr(" (aucun α)", " (no α)") : ""}`, showSymbol: false, color: p.series[i], lineStyle: { width: 2 },
      data: data!.strikes.map((k, j) => [k, e.normal[j]]) })),
  }), [data]);

  const backboneOption = useCallback((p: ChartPalette) => ({
    legend: {}, grid: GRID, tooltip: { trigger: "axis", valueFormatter: (v: number) => nbp(v) },
    xAxis: { type: "category", data: data?.backbone.moves.map((m) => `${m >= 0 ? "+" : ""}${num(m * 1e4, 0)}`) ?? [], name: tr("variation du forward (bp)", "forward move (bp)"), nameLocation: "middle", nameGap: 26 },
    yAxis: { type: "value", scale: true, axisLabel: { formatter: (v: number) => `${num(v * 1e4, 0)} bp` } },
    series: (data?.backbone.series ?? []).map((s, i) => ({ type: "line", name: `β = ${num(s.beta, 1)}${s.atm_normal.every((v) => v === null) ? tr(" (aucun α)", " (no α)") : ""}`, showSymbol: false, color: p.series[i], lineStyle: { width: 2 }, data: s.atm_normal })),
  }), [data]);

  const densityOption = useCallback((p: ChartPalette) => ({
    grid: { ...GRID, top: 16 }, tooltip: { trigger: "axis", valueFormatter: (v: number) => num(v, 2) },
    xAxis: { ...xAxis, name: tr("taux à l'échéance", "rate at expiry") },
    yAxis: { type: "value" },
    series: [{ type: "line", name: tr("Densité", "Density"), showSymbol: false, color: p.series[0], lineStyle: { width: 2 }, areaStyle: { opacity: 0.12 },
      data: data?.density.strike.map((k, i) => [k, data.density.pdf[i]]) ?? [],
      markLine: { silent: true, symbol: "none", data: [{ yAxis: 0 }], lineStyle: { color: p.critical, type: "dashed" }, label: { show: false } } }],
  }), [data]);

  return (
    <div className="split">
      <div className="sticky">
        <Card title={tr("Paramètres", "Parameters")}>
          <div className="form">
            <div className="form-row">
              <NumberField label="Forward" value={req.forward} suffix="%" scale={100} min={-0.05} max={0.3} digits={2} step={0.25} onChange={(forward) => set({ forward })} />
              <NumberField label={tr("Échéance", "Expiry")} value={req.expiry} suffix={tr("ans", "years")} min={0.1} max={30} digits={1} onChange={(expiry) => set({ expiry })} />
            </div>
            <NumberField label={tr("Vol ATM normale", "ATM normal vol")} value={req.atm_vol_normal} suffix="bp" scale={1e4} min={1} max={500} digits={0} onChange={(atm_vol_normal) => set({ atm_vol_normal })}
              hint={tr("Fixe α : la vol ATM du modèle vaut exactement cette valeur", "Sets α: the model's ATM vol equals exactly this value")} />
            <div className="form-row">
              <NumberField label="β" value={req.beta} min={0} max={1} step={0.25} digits={2} onChange={(beta) => set({ beta })} />
              <NumberField label="ρ" value={req.rho} min={-0.99} max={0.99} step={0.1} digits={2} onChange={(rho) => set({ rho })} />
            </div>
            <div className="form-row">
              <NumberField label="ν" value={req.nu} min={0} max={3} step={0.1} digits={2} onChange={(nu) => set({ nu })} />
              <NumberField label="Shift" value={req.shift} suffix="%" scale={100} min={0} max={0.1} digits={2} step={0.5} onChange={(shift) => set({ shift })}
                hint={tr("Décale les taux pour autoriser des forwards négatifs", "Shifts rates to allow negative forwards")} />
            </div>
          </div>
        </Card>
      </div>
      <div className="grid">
        <ErrorBox error={error} />
        <div className="grid cols-4">
          <Stat label="α" value={num(data?.alpha, 5)} foot={data ? tr(`Vol ATM de Black ${pct(data.atm_black, 2)}`, `ATM Black vol ${pct(data.atm_black, 2)}`) : undefined} busy={isFetching} />
          <Stat label={tr("Vol au 1er strike", "Vol at the 1st strike")} value={nbp(data?.normal[0])} foot={tr("Aile basse", "Low wing")} busy={isFetching} />
          <Stat label={tr("Densité minimale", "Minimum density")} value={num(data?.density.min, 2)} foot={data && data.density.min < -1e-6 ? tr("Négative : arbitrage dans l'aile basse", "Negative: arbitrage in the low wing") : tr("Positive partout", "Positive everywhere")} busy={isFetching} />
          <Stat label={tr("Trajectoires absorbées en 0", "Paths absorbed at 0")} value={pct(data?.absorbed, 1)} foot={tr("Monte Carlo, β < 1", "Monte Carlo, β < 1")} busy={isFetching} />
        </div>
        <Card title={tr("Smile : formule de Hagan et Monte Carlo", "Smile: Hagan's formula and Monte Carlo")}>
          {data ? <EChart option={smileOption} height={340} ariaLabel={tr("Smile SABR en vol normale et de Black", "SABR smile in normal and Black vol")} /> : <Skeleton height={300} />}
        </Card>
        <div className="grid cols-3">
          {(["rho", "nu", "beta"] as const).map((k) => (
            <Card key={k} title={k === "rho" ? tr("ρ : le skew", "ρ: the skew") : k === "nu" ? tr("ν : la courbure", "ν: the curvature") : tr("β : à vol ATM égale", "β: same ATM vol")}>
              {data ? <EChart option={effectOption(k)} height={260} ariaLabel={tr("Effet d'un paramètre sur le smile", "Effect of a parameter on the smile")} /> : <Skeleton height={240} />}
            </Card>
          ))}
        </div>
        <div className="grid cols-2">
          <Card title={tr("Backbone : la vol ATM quand le forward bouge", "Backbone: the ATM vol when the forward moves")}>
            {data ? <EChart option={backboneOption} height={300} ariaLabel={tr("Vol ATM selon le niveau du forward", "ATM vol against the forward level")} /> : <Skeleton height={280} />}
          </Card>
          <Card title={tr("Densité implicite du smile", "Density implied by the smile")}>
            {data ? <EChart option={densityOption} height={300} ariaLabel={tr("Densité risque-neutre du taux", "Risk-neutral density of the rate")} /> : <Skeleton height={280} />}
          </Card>
        </div>
        <InfoBox>{tr(
          "β et ρ créent tous deux du skew, d'où la pratique : fixer β, déduire α de la vol ATM, caler ρ et ν sur les ailes. β décide surtout de la dynamique (backbone) : avec β = 0, la vol normale bouge peu quand les taux montent ; avec β = 1, c'est la vol de Black qui reste fixe. La formule de Hagan est une approximation : loin de la monnaie et aux longues échéances, elle s'écarte du Monte Carlo et peut produire une densité négative, c'est-à-dire un arbitrage. Les valeurs par défaut sont des hypothèses, pas des cotations : aucune source gratuite ne publie de vols de swaptions.",
          "β and ρ both create skew, hence the practice: fix β, back α out of the ATM vol, fit ρ and ν on the wings. β mostly decides the dynamics (backbone): with β = 0 the normal vol barely moves when rates rise; with β = 1 it is the Black vol that stays fixed. Hagan's formula is an approximation: far from the money and at long expiries it departs from Monte Carlo and can produce a negative density, i.e. an arbitrage. Defaults are assumptions, not quotes: no free source publishes swaption vols.")}</InfoBox>
        <ProvenancePanel p={data?.provenance} busy={isFetching} />
      </div>
    </div>
  );
}

// ----------------------------------------------------------------------------- ZABR

function Zabr() {
  const [req, setReq] = useState<ZabrRequest>({ forward: 0.03, expiry: 10, atm_vol_normal: 0.009, beta: 0.5, rho: -0.3, nu: 0.4, gamma: 1, shift: 0 });
  const set = (patch: Partial<ZabrRequest>) => setReq((r) => ({ ...r, ...patch }));
  const debounced = useDebounced(req, 400);
  const { data, error, isFetching } = useQuery({ queryKey: ["zabr", debounced], queryFn: () => sabrApi.zabr(debounced), placeholderData: keepPreviousData, retry: false });

  const xAxis = { type: "value", min: "dataMin", max: "dataMax", name: "strike", nameLocation: "middle", nameGap: 26, axisLabel: { formatter: (v: number) => pct(v, 1), showMinLabel: false, showMaxLabel: false } };
  const bpAxis = { type: "value", scale: true, axisLabel: { formatter: (v: number) => `${num(v * 1e4, 0)} bp` } };
  const pts = (ys: (number | null)[] | null | undefined) => (ys ? data!.strikes.map((k, i) => [k, ys[i]]) : []);

  const smileOption = useCallback((p: ChartPalette) => ({
    legend: {}, grid: GRID, tooltip: { trigger: "axis", valueFormatter: (v: number) => nbp(v) }, xAxis, yAxis: bpAxis,
    series: data ? [
      { type: "line", name: tr("SABR, formule de Hagan", "SABR, Hagan's formula"), showSymbol: false, color: p.muted, lineStyle: { width: 2, type: "dashed" }, data: pts(data.hagan) },
      { type: "line", name: tr("ZABR, développement", "ZABR, expansion"), showSymbol: false, color: p.series[1], lineStyle: { width: 2 }, data: pts(data.expansion) },
      { type: "line", name: tr("ZABR, EDP sans arbitrage", "ZABR, arbitrage-free PDE"), showSymbol: false, color: p.series[0], lineStyle: { width: 2.6 }, data: pts(data.pde) },
    ] : [],
  }), [data]);

  const gammaOption = useCallback((p: ChartPalette) => ({
    legend: {}, grid: GRID, tooltip: { trigger: "axis", valueFormatter: (v: number) => nbp(v) }, xAxis, yAxis: bpAxis,
    series: (data?.gammas ?? []).map((g, i) => ({ type: "line", name: `γ = ${num(g.value, 1)}`, showSymbol: false, color: p.series[i], lineStyle: { width: g.value === 1 ? 2.6 : 2 }, data: pts(g.normal) })),
  }), [data]);

  const densityOption = useCallback((p: ChartPalette) => ({
    legend: {}, grid: GRID, tooltip: { trigger: "axis", valueFormatter: (v: number) => num(v, 1) },
    xAxis: { ...xAxis, name: tr("taux à l'échéance", "rate at expiry") },
    // Hagan's negative spike can be large: keep the axis within one PDE peak below zero so both curves stay readable
    yAxis: { type: "value", min: data && data.density.min_hagan != null && data.density.min_hagan < 0 ? -Math.ceil(Math.max(...data.density.pde)) : undefined },
    series: data ? [
      ...(data.density.hagan ? [{ type: "line", name: tr("Hagan", "Hagan"), showSymbol: false, color: p.muted, lineStyle: { width: 2, type: "dashed" }, data: data.density.strike.map((k, i) => [k, data.density.hagan![i]]) }] : []),
      { type: "line", name: tr("EDP ZABR", "ZABR PDE"), showSymbol: false, color: p.series[0], lineStyle: { width: 2.4 }, areaStyle: { opacity: 0.1 }, data: data.density.strike.map((k, i) => [k, data.density.pde[i]]),
        markLine: { silent: true, symbol: "none", data: [{ yAxis: 0 }], lineStyle: { color: p.critical, type: "dashed" }, label: { show: false } } },
    ] : [],
  }), [data]);

  const localOption = useCallback((p: ChartPalette) => ({
    grid: { ...GRID, top: 24 }, tooltip: { trigger: "axis", valueFormatter: (v: number) => nbp(v) }, xAxis, yAxis: bpAxis,
    series: [{ type: "line", name: tr("Vol locale effective", "Effective local vol"), showSymbol: false, color: p.series[2], lineStyle: { width: 2.4 }, data: pts(data?.local_vol) }],
  }), [data]);

  return (
    <div className="split">
      <div className="sticky">
        <Card title={tr("Paramètres", "Parameters")}>
          <div className="form">
            <div className="form-row">
              <NumberField label="Forward" value={req.forward} suffix="%" scale={100} min={-0.05} max={0.3} digits={2} step={0.25} onChange={(forward) => set({ forward })} />
              <NumberField label={tr("Échéance", "Expiry")} value={req.expiry} suffix={tr("ans", "years")} min={0.1} max={30} digits={1} onChange={(expiry) => set({ expiry })} />
            </div>
            <NumberField label={tr("Vol ATM normale", "ATM normal vol")} value={req.atm_vol_normal} suffix="bp" scale={1e4} min={1} max={500} digits={0} onChange={(atm_vol_normal) => set({ atm_vol_normal })} />
            <div className="form-row">
              <NumberField label="β" value={req.beta} min={0} max={1} step={0.25} digits={2} onChange={(beta) => set({ beta })} />
              <NumberField label="ρ" value={req.rho} min={-0.98} max={0.98} step={0.1} digits={2} onChange={(rho) => set({ rho })} />
            </div>
            <div className="form-row">
              <NumberField label="ν" value={req.nu} min={0} max={2} step={0.1} digits={2} onChange={(nu) => set({ nu })} />
              <NumberField label="γ" value={req.gamma} min={0} max={1.5} step={0.1} digits={2} onChange={(gamma) => set({ gamma })}
                hint={tr("Exposant de la vol de vol ; γ = 1 : SABR", "Exponent of the vol of vol; γ = 1: SABR")} />
            </div>
            <NumberField label="Shift" value={req.shift} suffix="%" scale={100} min={0} max={0.1} digits={2} step={0.5} onChange={(shift) => set({ shift })} />
          </div>
        </Card>
      </div>
      <div className="grid">
        <ErrorBox error={error} />
        <div className="grid cols-4">
          <Stat label={tr("α (EDP)", "α (PDE)")} value={num(data?.alpha_pde, 5)} foot={data ? tr(`Développement : ${num(data.alpha_expansion, 5)}`, `Expansion: ${num(data.alpha_expansion, 5)}`) : undefined} busy={isFetching} />
          <Stat label={tr("Densité de Hagan minimale", "Minimum Hagan density")} value={num(data?.density.min_hagan, 1)} foot={data?.density.min_hagan != null && data.density.min_hagan < -1e-6 ? tr("Négative : arbitrage papillon", "Negative: butterfly arbitrage") : tr("Positive", "Positive")} busy={isFetching} />
          <Stat label={tr("Densité EDP minimale", "Minimum PDE density")} value={num(data?.density.min_pde, 3)} foot={tr("Positive par construction", "Positive by construction")} busy={isFetching} />
          <Stat label={tr("Masse absorbée en −shift", "Mass absorbed at −shift")} value={pct(data?.absorbed, 1)} foot={tr("Probabilité que le taux touche le plancher", "Probability that the rate hits the floor")} busy={isFetching} />
        </div>
        <Card title={tr("Smile : Hagan, développement ZABR et EDP sans arbitrage", "Smile: Hagan, ZABR expansion and arbitrage-free PDE")}>
          {data ? <EChart option={smileOption} height={340} ariaLabel={tr("Trois smiles en vol normale", "Three smiles in normal vol")} /> : <Skeleton height={300} />}
        </Card>
        <div className="grid cols-2">
          <Card title={tr("Densité du taux à l'échéance", "Density of the rate at expiry")}>
            {data ? <EChart option={densityOption} height={290} ariaLabel={tr("Densités de Hagan et de l'EDP", "Hagan and PDE densities")} /> : <Skeleton height={270} />}
          </Card>
          <Card title={tr("γ : à vol ATM et ν égaux", "γ: same ATM vol and ν")}>
            {data ? <EChart option={gammaOption} height={290} ariaLabel={tr("Effet de γ sur le smile", "Effect of γ on the smile")} /> : <Skeleton height={270} />}
          </Card>
        </div>
        <Card title={tr("Vol locale effective tirée du développement", "Effective local vol from the expansion")}>
          {data ? <EChart option={localOption} height={250} ariaLabel={tr("Vol locale normale selon le strike", "Normal local vol by strike")} /> : <Skeleton height={230} />}
        </Card>
        <InfoBox>{tr(
          "Le ZABR remplace la vol de vol ν·z du SABR par ν·z^γ : γ > 1 épaissit les ailes, γ < 1 les aplatit. Son développement à courte échéance se calcule pour tout γ et donne en même temps une vol locale effective ; résoudre l'EDP de Dupire avec cette vol locale produit des prix sans arbitrage : densité positive, masse et moyenne conservées, absorption explicite en −shift. Aux longues échéances et à taux bas, la formule de Hagan donne au contraire une densité négative dans l'aile basse. Le développement est d'ordre 0 en T : à 10 ans, il diffère de Hagan, qui ajoute un terme en T, et de l'EDP, qui tient compte de l'absorption. Les paramètres sont des hypothèses saisies.",
          "ZABR replaces SABR's vol of vol ν·z with ν·z^γ: γ > 1 fattens the wings, γ < 1 flattens them. Its short-expiry expansion can be computed for any γ and yields at the same time an effective local vol; solving Dupire's PDE with that local vol produces arbitrage-free prices: positive density, mass and mean conserved, explicit absorption at −shift. At long expiries and low rates, Hagan's formula instead gives a negative density in the low wing. The expansion is order 0 in T: at 10 years it differs from Hagan, which adds a T term, and from the PDE, which accounts for absorption. Parameters are typed assumptions.")}</InfoBox>
        <ProvenancePanel p={data?.provenance} busy={isFetching} />
      </div>
    </div>
  );
}

// ----------------------------------------------------------------------------- calibration on a listed smile

function Equity() {
  const { ticker } = useTicker();
  const [expiry, setExpiry] = useState<string | null>(null);
  const [beta, setBeta] = useState(1);
  const { data, error, isFetching } = useQuery({ queryKey: ["sabr-equity", ticker, expiry, beta], queryFn: () => sabrApi.equity(ticker, expiry, beta), placeholderData: keepPreviousData, retry: false });

  const option = useCallback((p: ChartPalette) => ({
    legend: {}, grid: GRID, tooltip: { trigger: "axis", valueFormatter: (v: number) => pct(v, 2) },
    xAxis: { type: "value", min: "dataMin", max: "dataMax", name: "strike", nameLocation: "middle", nameGap: 26, axisLabel: { formatter: (v: number) => num(v, 0) } },
    yAxis: { type: "value", scale: true, axisLabel: { formatter: (v: number) => pct(v, 0) } },
    series: [
      { type: "scatter", name: tr("Marché", "Market"), symbolSize: 5, color: p.muted, data: data?.market.strike.map((k, i) => [k, data.market.vol[i]]) ?? [] },
      { type: "line", name: "SABR", showSymbol: false, color: p.series[0], lineStyle: { width: 2.4 }, data: data?.curve.strike.map((k, i) => [k, data.curve.sabr[i]]) ?? [] },
      { type: "line", name: "SVI", showSymbol: false, color: p.series[1], lineStyle: { width: 2, type: "dashed" }, data: data?.curve.strike.map((k, i) => [k, data.curve.svi[i]]) ?? [] },
    ],
  }), [data]);

  if (error instanceof ApiError && error.status === 404) {
    return <InfoBox>{error.message}. {tr("La calibration utilise les chaînes d'options cotées : choisissez SPY, QQQ, AAPL, MSFT ou NVDA en haut de page.", "The calibration uses listed option chains: pick SPY, QQQ, AAPL, MSFT or NVDA at the top of the page.")}</InfoBox>;
  }
  return (
    <div className="grid">
      <ErrorBox error={error} />
      <Card title={tr(`Smile de ${ticker}`, `${ticker} smile`)} actions={
        <div className="card-controls">
          {data && <SelectField label="" value={data.expiry} onChange={(e: string) => setExpiry(e)} options={data.expiries.map((e) => ({ value: e.expiry, label: tr(`${e.days} j (${e.expiry})`, `${e.days} d (${e.expiry})`) }))} />}
          <Segmented value={beta} onChange={(b) => setBeta(Number(b))} options={[{ value: 1, label: "β = 1" }, { value: 0.5, label: "β = 0,5" }, { value: 0, label: "β = 0" }]} />
        </div>
      }>
        {data ? <EChart option={option} height={360} ariaLabel={tr("Vols implicites du marché, SABR et SVI", "Market implied vols, SABR and SVI")} /> : <Skeleton height={320} />}
      </Card>
      <div className="grid cols-4">
        <Stat label="α" value={num(data?.params.alpha, 4)} busy={isFetching} />
        <Stat label="ρ" value={num(data?.params.rho, 3)} foot={tr("Corrélation spot / vol : négative = skew baissier", "Spot / vol correlation: negative = downside skew")} busy={isFetching} />
        <Stat label="ν" value={num(data?.params.nu, 3)} foot={tr("Vol de la vol : la courbure", "Vol of vol: the curvature")} busy={isFetching} />
        <Stat label={tr("Erreur moyenne", "Mean error")} value={data ? `${num(data.fit.rmse_vol * 100, 2)} pt` : "—"} foot={data ? tr(`${data.fit.n_points} options, max ${num(data.fit.max_error_vol * 100, 2)} pt`, `${data.fit.n_points} options, max ${num(data.fit.max_error_vol * 100, 2)} pt`) : undefined} busy={isFetching} />
      </div>
      <InfoBox>{tr(
        "Sur les actions, on prend en général β = 1 (vol de Black). Changer β ne dégrade presque pas l'ajustement : ρ compense. C'est pourquoi β est fixé plutôt que calibré, et qu'il se choisit pour la dynamique qu'il donne au smile, pas pour la qualité de l'ajustement d'un jour.",
        "On equities one usually takes β = 1 (Black vol). Changing β barely degrades the fit: ρ compensates. This is why β is fixed rather than calibrated, and chosen for the dynamics it gives the smile, not for the quality of one day's fit.")}</InfoBox>
      <ProvenancePanel p={data?.provenance} busy={isFetching} />
    </div>
  );
}

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { swaptionApi, type ConsistencyRequest, type SwaptionRequest } from "../api/client";
import { EChart } from "../components/EChart";
import { Card, Check, ErrorBox, InfoBox, NumberField, Segmented, SelectField, Skeleton, Stat } from "../components/ui";
import { money, num, pct, signedMoney } from "../lib/format";
import { useDebounced } from "../lib/hooks";
import { locale, tr } from "../lib/i18n";
import type { ChartPalette } from "../lib/theme";
import { ProvenancePanel } from "../components/ProvenancePanel";

const GRID = { left: 8, right: 18, top: 56, bottom: 26, containLabel: true };
const CCY = [{ value: "USD" as const, label: "USD" }, { value: "EUR" as const, label: "EUR" }];
const day = (iso: string) => new Date(`${iso}T12:00:00Z`).toLocaleDateString(locale(), { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const nbp = (x: number | null | undefined, d = 1) => (x == null ? "—" : `${num(x * 1e4, d)} bp`);
const term = (months: number) => (months % 12 ? tr(`${months} mois`, `${months}M`) : tr(`${months / 12} an${months > 12 ? "s" : ""}`, `${months / 12}Y`));
const EXPIRIES = [1, 3, 6, 12, 24, 36, 60, 84, 120, 180, 240];
const NOTE = { whiteSpace: "normal", textAlign: "left", minWidth: 180 } as const;

export default function SwaptionPage() {
  const [req, setReq] = useState<SwaptionRequest>({
    currency: "EUR", expiry_months: 24, tenor_years: 5, frequency: 1, kind: "payer", settlement: "swap", strike: null,
    model: "bachelier", vol: 0.009, notional: 10_000_000, market_price: null,
  });
  const set = (patch: Partial<SwaptionRequest>) => setReq((r) => ({ ...r, ...patch }));
  const debounced = useDebounced(req);
  const { data, error, isFetching } = useQuery({ queryKey: ["swaption", debounced], queryFn: () => swaptionApi.price(debounced), placeholderData: keepPreviousData, retry: false });
  const ccy = req.currency;
  const normal = req.model !== "black";
  const sabr = req.model === "sabr";
  const g = data?.greeks;
  const vol = (x: number | null | undefined, isNormal: boolean) => (x == null ? "—" : isNormal ? nbp(x) : pct(x, 1));
  const switchModel = (model: SwaptionRequest["model"]) => {
    const f = Math.max(data?.swap_rate ?? 0.03, 0.005);       // comparable vol: normal ~ lognormal x forward
    const wasNormal = req.model !== "black", isNormal = model !== "black";   // SABR takes the ATM normal vol
    set({ model, vol: wasNormal === isNormal ? req.vol : isNormal ? Math.max(5e-4, req.vol * f) : Math.min(2, req.vol / f),
      sabr_beta: req.sabr_beta ?? 0.5, sabr_rho: req.sabr_rho ?? -0.3, sabr_nu: req.sabr_nu ?? 0.4 });
  };

  const profileOption = useCallback((p: ChartPalette) => ({
    legend: {}, grid: GRID, tooltip: { trigger: "axis", valueFormatter: (v: number) => money(v, ccy) },
    xAxis: { type: "value", min: "dataMin", max: "dataMax", name: "strike", nameLocation: "middle", nameGap: 26, axisLabel: { formatter: (v: number) => pct(v, 1), showMinLabel: false, showMaxLabel: false } },
    yAxis: { type: "value", axisLabel: { formatter: (v: number) => `${num(v / 1000, 0)}k` } },
    series: (["payer", "receiver"] as const).map((k, i) => ({
      type: "line", name: k === "payer" ? tr("Payeuse", "Payer") : tr("Receveuse", "Receiver"), showSymbol: false, color: p.series[i], lineStyle: { width: 2.2 },
      data: data?.profile.strike.map((x, j) => [x, data.profile[k][j]]) ?? [],
      ...(i === 0 && data ? { markLine: { silent: true, symbol: "none", lineStyle: { color: p.muted, type: "dashed" }, label: { show: false }, data: [{ xAxis: data.swap_rate }] } } : {}),
    })),
  }), [data, ccy]);

  const smileOption = useCallback((p: ChartPalette) => ({
    legend: {}, grid: GRID, tooltip: { trigger: "axis" },
    xAxis: { type: "value", min: "dataMin", max: "dataMax", name: "strike", nameLocation: "middle", nameGap: 26, axisLabel: { formatter: (v: number) => pct(v, 1), showMinLabel: false, showMaxLabel: false } },
    yAxis: [
      { type: "value", scale: true, axisLabel: { formatter: (v: number) => pct(v, 0) } },
      { type: "value", scale: true, splitLine: { show: false }, axisLabel: { formatter: (v: number) => `${num(v * 1e4, 0)} bp` } },
    ],
    series: [
      { type: "line", name: tr("Vol Black (gauche)", "Black vol (left)"), showSymbol: false, color: p.series[0], lineStyle: { width: 2.2 }, tooltip: { valueFormatter: (v: number) => pct(v, 1) }, data: data?.smile.map((s) => [s.strike, s.black]) ?? [] },
      { type: "line", name: tr("Vol normale (droite)", "Normal vol (right)"), yAxisIndex: 1, showSymbol: false, color: p.series[1], lineStyle: { width: 2.2 }, tooltip: { valueFormatter: (v: number) => nbp(v) }, data: data?.smile.map((s) => [s.strike, s.normal]) ?? [] },
    ],
  }), [data]);

  const st = data?.settlement;
  const rows: [string, number | undefined, string][] = [
    [tr("Règlement en swap", "Swap-settled"), st?.swap, tr("annuité de la courbe : formule exacte", "curve annuity: exact formula")],
    [tr("Règlement en cash, formule de marché", "Cash-settled, market formula"), st?.cash_market, tr("annuité calculée avec le seul taux swap ; simple, mais pas exempte d'arbitrage", "annuity computed from the swap rate alone; simple, but not arbitrage-free")],
    [tr("Règlement en cash, valeur cohérente", "Cash-settled, consistent value"), st?.cash_tsr, tr("même payoff sous la mesure de l'annuité (modèle linéaire du taux swap)", "same payoff under the annuity measure (linear swap-rate model)")],
  ];
  return (
    <div className="split">
      <div className="sticky">
        <Card title={tr("Paramètres", "Parameters")}>
          <div className="form">
            <Segmented value={req.kind} onChange={(kind) => set({ kind })} options={[{ value: "payer", label: tr("Payeuse", "Payer") }, { value: "receiver", label: tr("Receveuse", "Receiver") }]} />
            <Segmented label={tr("Courbe", "Curve")} value={ccy} onChange={(currency) => set({ currency })} options={CCY} />
            <div className="form-row">
              <SelectField label={tr("Échéance", "Expiry")} value={req.expiry_months} onChange={(v) => set({ expiry_months: Number(v) })} options={EXPIRIES.map((m) => ({ value: m, label: term(m) }))} />
              <NumberField label={tr("Durée du swap", "Swap tenor")} value={req.tenor_years} suffix={tr("ans", "years")} min={1} max={30} digits={0} onChange={(v) => set({ tenor_years: Math.round(v) })} />
            </div>
            <SelectField label={tr("Jambe fixe", "Fixed leg")} value={req.frequency} onChange={(f) => set({ frequency: Number(f) })} options={[{ value: 1, label: tr("Annuelle", "Annual") }, { value: 2, label: tr("Semestrielle", "Semi-annual") }]} />
            <Check label={tr("Strike à la monnaie", "At-the-money strike")} checked={req.strike === null} onChange={(v) => set({ strike: v ? null : Number((data?.swap_rate ?? 0.03).toFixed(5)) })} />
            {req.strike !== null && <NumberField label="Strike" value={req.strike} suffix="%" scale={100} min={-0.05} max={0.5} digits={3} step={0.25} onChange={(strike) => set({ strike })} />}
            <Segmented label={tr("Règlement", "Settlement")} value={req.settlement} onChange={(settlement) => set({ settlement })} options={[{ value: "swap", label: "Swap" }, { value: "cash", label: "Cash" }]} />
            <div className="form-sep" />
            <Segmented label={tr("Modèle", "Model")} value={req.model} onChange={switchModel} options={[{ value: "bachelier", label: "Bachelier" }, { value: "black", label: "Black-76" }, { value: "sabr", label: "SABR" }]} />
            {normal
              ? <NumberField label={sabr ? tr("Vol ATM normale", "ATM normal vol") : tr("Vol normale", "Normal vol")} value={req.vol} suffix="bp" scale={1e4} min={0.0001} max={0.1} digits={1} onChange={(v) => set({ vol: v })} />
              : <NumberField label={tr("Vol log-normale", "Lognormal vol")} value={req.vol} suffix="%" scale={100} min={0.01} max={3} digits={1} onChange={(v) => set({ vol: v })} />}
            {sabr && (
              <div className="form-row">
                <NumberField label="β" value={req.sabr_beta ?? 0.5} min={0} max={1} step={0.25} digits={2} onChange={(v) => set({ sabr_beta: v })} />
                <NumberField label="ρ" value={req.sabr_rho ?? -0.3} min={-0.99} max={0.99} step={0.1} digits={2} onChange={(v) => set({ sabr_rho: v })} />
                <NumberField label="ν" value={req.sabr_nu ?? 0.4} min={0} max={3} step={0.1} digits={2} onChange={(v) => set({ sabr_nu: v })} />
              </div>
            )}
            <NumberField label={tr("Nominal", "Notional")} value={req.notional} suffix={ccy === "EUR" ? "€" : "$"} min={1} digits={0} onChange={(notional) => set({ notional })} />
            {!sabr && <NumberField label={tr("Prix de marché (optionnel)", "Market price (optional)")} value={req.market_price ?? 0} suffix={ccy === "EUR" ? "€" : "$"} min={0} digits={0} hint={tr("Pour retrouver la vol implicite", "To back out the implied vol")} onChange={(v) => set({ market_price: v > 0 ? v : null })} />}
          </div>
        </Card>
      </div>
      <div className="grid">
        <ErrorBox error={error} />
        <p className="explainer" style={{ margin: 0 }}>
          {tr(<>
            Une swaption donne le droit d'entrer dans un swap à une date future. La <b>payeuse</b> donne le droit de payer le taux fixe K :
            elle protège contre une hausse des taux. Vue sous l'annuité comme numéraire, c'est un simple call sur le taux swap forward :
            <b> annuité × E[(S − K)⁺]</b>.
          </>, <>
            A swaption gives the right to enter a swap at a future date. A <b>payer</b> gives the right to pay the fixed rate K: it
            protects against rising rates. With the annuity as numeraire, it is a plain call on the forward swap rate:
            <b> annuity × E[(S − K)⁺]</b>.
          </>)}
        </p>
        <div className="grid cols-4">
          <Stat label={tr("Prime", "Premium")} value={money(g?.price, ccy)} foot={data ? tr(`${num(data.price_bp, 1)} bp du nominal`, `${num(data.price_bp, 1)} bp of notional`) : undefined} busy={isFetching} />
          <Stat label={tr("Taux swap forward", "Forward swap rate")} value={pct(data?.swap_rate, 3)} foot={data ? `Strike ${pct(data.strike, 3)}` : undefined} busy={isFetching} />
          <Stat label={tr("Exercice", "Exercise")} value={data ? day(data.expiry) : "—"} foot={data ? tr(`Swap à partir du ${day(data.start)}`, `Swap starts ${day(data.start)}`) : undefined} busy={isFetching} />
          {sabr ? <Stat label={tr("Vol SABR au strike", "SABR vol at the strike")} value={data?.sabr ? pct(data.sabr.vol_at_strike, 2) : "—"}
            foot={data?.sabr ? tr(`Black ; ATM ${pct(data.sabr.atm_black, 2)}, α = ${num(data.sabr.alpha, 4)}`, `Black; ATM ${pct(data.sabr.atm_black, 2)}, α = ${num(data.sabr.alpha, 4)}`) : undefined} busy={isFetching} /> :
          <Stat label={normal ? tr("Vol Black équivalente", "Equivalent Black vol") : tr("Vol normale équivalente", "Equivalent normal vol")} value={vol(data?.other_vol, !normal)}
            foot={data?.implied_vol != null ? tr(`Vol implicite du prix : ${vol(data.implied_vol, normal)}`, `Vol implied by the price: ${vol(data.implied_vol, normal)}`)
              : req.market_price && data ? tr("Aucune vol ne redonne ce prix", "No vol reprices this price") : data?.rule_normal != null ? tr(`Règle σ × F : ${nbp(data.rule_normal)}`, `Rule σ × F: ${nbp(data.rule_normal)}`) : tr("À ce strike", "At this strike")} busy={isFetching} />}
        </div>
        <div className="grid cols-4">
          <Stat label="DV01 (+1 bp)" value={signedMoney(g?.dv01, ccy)} foot={g ? `Gamma 1 bp : ${num(g.gamma_1bp, 1)}` : undefined} busy={isFetching} />
          <Stat label="Vega" value={signedMoney(g?.vega, ccy)} foot={req.model === "bachelier" ? tr("Pour 1 bp de vol normale", "Per 1 bp of normal vol") : tr("Pour 1 % de vol Black", "Per 1% of Black vol")} busy={isFetching} />
          <Stat label={tr("Theta 1 jour", "1-day theta")} value={signedMoney(g?.theta, ccy)} foot={tr("Courbe et vol inchangées", "Curve and vol unchanged")} busy={isFetching} />
          <Stat label="Delta" value={num(g?.hedge_ratio, 3)} foot={tr("Nominal de swap forward par unité", "Forward swap notional per unit")} busy={isFetching} />
        </div>
        <Card title={tr("Le mode de règlement change la valeur", "Settlement changes the value")} flush>
          <div className={`table-wrap${isFetching ? " busy" : ""}`}><table className="data">
            <thead><tr><th>{tr("Règlement", "Settlement")}</th><th>{tr("Valeur", "Value")}</th><th>{tr("Écart avec swap", "Gap to swap")}</th><th style={NOTE}>{tr("Lecture", "Meaning")}</th></tr></thead>
            <tbody>{rows.map(([l, v, n], i) => <tr key={l}><td className="strong">{l}</td><td>{v == null ? "—" : `${num(v, 0)} ${ccy === "EUR" ? "€" : "$"}`}</td><td>{i === 0 || v == null || !st ? "—" : signedMoney(v - st.swap, ccy)}</td><td className="muted" style={NOTE}>{n}</td></tr>)}</tbody>
          </table></div>
        </Card>
        <ProvenancePanel p={data?.provenance} busy={isFetching} />
        <div className="grid cols-2">
          <Card title={tr("Valeur selon le strike", "Value against the strike")}>
            {data ? <EChart option={profileOption} height={320} ariaLabel={tr("Valeur de la swaption selon le strike", "Swaption value against the strike")} /> : <Skeleton height={300} />}
          </Card>
          <Card title={tr("Le même modèle vu en vol Black et en vol normale", "The same model in Black and normal vol")}>
            {data ? <EChart option={smileOption} height={320} ariaLabel={tr("Vols implicites Black et normale selon le strike", "Black and normal implied vols against the strike")} /> : <Skeleton height={300} />}
          </Card>
        </div>
        <InfoBox>{tr("Une vol constante dans un modèle devient un smile dans l'autre : Bachelier à vol fixe donne un skew décroissant en vol Black. La règle σ normale ≈ σ Black × F ne vaut donc qu'à la monnaie. Les vols sont saisies (pas de source gratuite), et la courbe est celle des emprunts d'État.",
          "A constant vol in one model becomes a smile in the other: Bachelier with a fixed vol gives a downward Black skew. The rule normal σ ≈ Black σ × F therefore only holds at the money. Vols are user inputs (no free source), and the curve is the government curve.")}</InfoBox>
        <ConsistencyLab />
      </div>
    </div>
  );
}

// ----------------------------------------------------------------------------- caps vs swaptions

function ConsistencyLab() {
  const [req, setReq] = useState<ConsistencyRequest>({ currency: "EUR", expiry_months: 60, tenor_years: 10, vol: 0.25, beta: 0.1 });
  const set = (patch: Partial<ConsistencyRequest>) => setReq((r) => ({ ...r, ...patch }));
  const debounced = useDebounced(req, 500);
  const { data, error, isFetching } = useQuery({ queryKey: ["swaption-consistency", debounced], queryFn: () => swaptionApi.consistency(debounced), placeholderData: keepPreviousData, retry: false });

  const smile = useCallback((p: ChartPalette) => {
    const line = (v: number, name: string, color: string) => ({ type: "line", name, showSymbol: false, color, lineStyle: { width: 1.8, type: "dashed" }, data: data ? [[data.rows[0].strike, v], [data.rows[data.rows.length - 1].strike, v]] : [] });
    return {
      legend: {}, grid: GRID, tooltip: { trigger: "axis", valueFormatter: (v: number | null) => pct(v, 2) },
      xAxis: { type: "value", min: "dataMin", max: "dataMax", name: "strike", nameLocation: "middle", nameGap: 26, axisLabel: { formatter: (v: number) => pct(v, 1), showMinLabel: false, showMaxLabel: false } },
      yAxis: { type: "value", scale: true, axisLabel: { formatter: (v: number) => pct(v, 1) } },
      series: [
        { type: "line", name: tr("Simulation", "Simulation"), color: p.series[0], symbolSize: 6, lineStyle: { width: 2.4 }, data: data?.rows.map((r) => [r.strike, r.vol]) ?? [] },
        ...(["lo", "hi"] as const).map((k) => ({ type: "line", name: tr("± 2 erreurs types", "± 2 standard errors"), color: p.series[0], showSymbol: false, lineStyle: { width: 1, type: "dotted" }, data: data?.rows.map((r) => [r.strike, r[k]]) ?? [] })),
        line(data?.rebonato ?? 0, tr("Approximation de Rebonato", "Rebonato approximation"), p.series[2]),
        line(data?.cap_vol ?? 0, tr("Vol des caplets", "Caplet vol"), p.series[1]),
      ],
    };
  }, [data]);
  const byBeta = useCallback((p: ChartPalette) => ({
    legend: {}, grid: GRID, tooltip: { trigger: "axis", valueFormatter: (v: number) => pct(v, 2) },
    xAxis: { type: "value", min: 0, max: 0.5, name: tr("vitesse de décorrélation β", "decorrelation speed β"), nameLocation: "middle", nameGap: 26 },
    yAxis: { type: "value", scale: true, axisLabel: { formatter: (v: number) => pct(v, 1) } },
    series: [{ type: "line", name: tr("Vol de swaption", "Swaption vol"), showSymbol: false, color: p.series[0], lineStyle: { width: 2.4 }, data: data?.by_beta.beta.map((b, i) => [b, data.by_beta.vol[i]]) ?? [],
      ...(data ? { markLine: { silent: true, symbol: "none", lineStyle: { color: p.muted, type: "dashed" }, label: { show: false }, data: [{ xAxis: debounced.beta }] } } : {}) }],
  }), [data, debounced.beta]);

  return (
    <>
      <h2 className="section-title">{tr("Caps et swaptions dans un même modèle", "Caps and swaptions in one model")}</h2>
      <p className="explainer" style={{ margin: 0 }}>
        {tr("Black pour les caps suppose chaque taux forward log-normal ; Black pour les swaptions suppose le taux swap log-normal. Or le taux swap est une moyenne pondérée des forwards, et une somme de log-normales n'est pas log-normale. On simule ici les forwards ensemble (modèle de marché Libor, calé sur la vol des caplets), puis on lit la vol de swaption qui en sort.",
          "Black for caps assumes each forward rate is lognormal; Black for swaptions assumes the swap rate is lognormal. But the swap rate is a weighted average of the forwards, and a sum of lognormals is not lognormal. Here the forwards are simulated together (Libor market model, matching the caplet vol), and the swaption vol that comes out is read off.")}
      </p>
      <Card title={tr("Modèle de marché Libor", "Libor market model")}>
        <div className="form toolbar-grid">
          <Segmented label={tr("Courbe", "Curve")} value={req.currency} onChange={(currency) => set({ currency })} options={CCY} />
          <SelectField label={tr("Échéance", "Expiry")} value={req.expiry_months} onChange={(v) => set({ expiry_months: Number(v) })} options={[12, 24, 60, 84, 120].map((m) => ({ value: m, label: term(m) }))} />
          <NumberField label={tr("Durée du swap", "Swap tenor")} value={req.tenor_years} suffix={tr("ans", "years")} min={2} max={15} digits={0} onChange={(v) => set({ tenor_years: Math.round(v) })} />
          <NumberField label={tr("Vol Black des caplets", "Caplet Black vol")} value={req.vol} suffix="%" scale={100} min={0.02} max={0.8} digits={1} onChange={(v) => set({ vol: v })} />
          <NumberField label={tr("Décorrélation β", "Decorrelation β")} value={req.beta} min={0} max={1} step={0.05} digits={2} onChange={(beta) => set({ beta })} />
        </div>
      </Card>
      <ErrorBox error={error} />
      <div className="grid cols-4">
        <Stat label={tr("Vol des caplets", "Caplet vol")} value={pct(data?.cap_vol, 1)} foot={tr("La même pour tous les forwards", "The same for every forward")} busy={isFetching} />
        <Stat label={tr("Vol de swaption ATM", "ATM swaption vol")} value={pct(data?.atm_vol, 2)} foot={data ? `Rebonato : ${pct(data.rebonato, 2)}` : undefined} busy={isFetching} />
        <Stat label={tr("Erreur si on ignore la corrélation", "Error if correlation is ignored")} value={data ? `${num(data.price_gap_bp, 1)} bp` : "—"} foot={tr("Prix ATM surévalué, en bp du nominal", "ATM price overstated, bp of notional")} busy={isFetching} />
        <Stat label={tr("Asymétrie de ln S", "Skewness of ln S")} value={num(data?.log_skew, 3)} foot={tr("0 si S était log-normal", "0 if S were lognormal")} busy={isFetching} />
      </div>
      <div className="grid cols-2">
        <Card title={tr("Vol implicite des swaptions simulées", "Implied vol of simulated swaptions")}>
          {data ? <EChart option={smile} height={340} ariaLabel={tr("Vol implicite des swaptions dans le modèle de marché Libor", "Swaption implied vol in the Libor market model")} /> : <Skeleton height={300} />}
        </Card>
        <Card title={tr("Moins de corrélation, moins de vol", "Less correlation, less vol")}>
          {data ? <EChart option={byBeta} height={340} ariaLabel={tr("Vol de swaption selon la décorrélation", "Swaption vol against decorrelation")} /> : <Skeleton height={300} />}
        </Card>
      </div>
      <InfoBox>{data && tr(`Deux enseignements. La vol de swaption dépend de la corrélation, qu'aucun cap ne révèle : ici les deux taux extrêmes sont corrélés à ${pct(data.end_correlation, 0)}. La courbe simulée n'est pas exactement plate : c'est l'incohérence entre les deux modèles de Black, souvent petite face à l'effet de la corrélation et au bruit de ${num(data.n_paths, 0)} trajectoires.`,
        `Two lessons. The swaption vol depends on correlation, which no cap reveals: here the two end rates are ${pct(data.end_correlation, 0)} correlated. The simulated curve is not exactly flat: this is the inconsistency between the two Black models, often small next to the correlation effect and the noise of ${num(data.n_paths, 0)} paths.`)}</InfoBox>
    </>
  );
}

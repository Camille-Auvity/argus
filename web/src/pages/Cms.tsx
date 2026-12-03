import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { cmsApi, type CmsRequest, type CmsSpreadRequest } from "../api/client";
import { EChart } from "../components/EChart";
import { ProvenancePanel } from "../components/ProvenancePanel";
import { Card, ErrorBox, InfoBox, NumberField, Segmented, SelectField, Skeleton, Stat } from "../components/ui";
import { money, num, pct } from "../lib/format";
import { useDebounced } from "../lib/hooks";
import { tr } from "../lib/i18n";
import type { ChartPalette } from "../lib/theme";

/** Convexity adjustments: CMS coupons and options by replication on the swaption smile, Libor in arrears, CMS spread options. */

const GRID = { left: 8, right: 18, top: 56, bottom: 26, containLabel: true };
const CCY = [{ value: "EUR" as const, label: "EUR" }, { value: "USD" as const, label: "USD" }];
const ACCRUAL = [{ value: 0.25 as const, label: "3M" }, { value: 0.5 as const, label: "6M" }, { value: 1 as const, label: "1Y" }];
const nbp = (x: number | null | undefined, d = 1) => (x == null ? "—" : `${num(x * 1e4, d)} bp`);
const MODEL_NAME = { normal: "Bachelier", black: "Black", sabr: "SABR" } as const;

export default function CmsPage() {
  const [part, setPart] = useState<"cms" | "spread">("cms");
  return (
    <div className="grid">
      <p className="explainer" style={{ margin: 0 }}>
        {tr(<>
          Un taux payé à une date qui n'est pas celle de son propre numéraire n'est plus une martingale : son espérance sous la
          mesure de paiement s'écarte du forward d'un <b>ajustement de convexité</b>. Le coupon <b>CMS</b> (un taux swap 10 ans
          fixé dans 5 ans, payé un an plus tard) en est l'exemple type. L'ajustement se lit sur le <b>smile des swaptions</b> par
          réplication statique : il dépend de toute la distribution du taux, et surtout de son aile droite.
        </>, <>
          A rate paid on a date that is not its own numeraire's is no longer a martingale: its expectation under the payment measure
          departs from the forward by a <b>convexity adjustment</b>. The <b>CMS</b> coupon (a 10-year swap rate fixed in 5 years,
          paid a year later) is the textbook case. The adjustment is read on the <b>swaption smile</b> by static replication: it
          depends on the whole distribution of the rate, mostly on its right wing.
        </>)}
      </p>
      <Segmented value={part} onChange={setPart} options={[
        { value: "cms", label: tr("Coupon CMS et Libor in arrears", "CMS coupon and Libor in arrears") },
        { value: "spread", label: tr("Spread options CMS", "CMS spread options") }]} />
      {part === "cms" ? <Coupon /> : <Spread />}
    </div>
  );
}

// ----------------------------------------------------------------------------- CMS coupon, caplet, floorlet, LIA

function Coupon() {
  const [req, setReq] = useState<CmsRequest>({
    currency: "EUR", fixing_months: 60, tenor_years: 10, frequency: 1, accrual: 1, strike: null, notional: 10_000_000,
    model: "sabr", vol: 0.009, sabr_beta: 0.5, sabr_rho: -0.3, sabr_nu: 0.4,
  });
  const set = (patch: Partial<CmsRequest>) => setReq((r) => ({ ...r, ...patch }));
  const debounced = useDebounced(req, 400);
  const { data, error, isFetching } = useQuery({ queryKey: ["cms", debounced], queryFn: () => cmsApi.price(debounced), placeholderData: keepPreviousData, retry: false });
  const ccy = req.currency;
  const switchModel = (model: CmsRequest["model"]) => set({ model, vol: model === "black" ? 0.25 : 0.009 });

  const tailOption = useCallback((p: ChartPalette) => ({
    grid: { ...GRID, top: 24 }, tooltip: { trigger: "axis", valueFormatter: (v: number) => nbp(v, 2) },
    xAxis: { type: "value", min: "dataMin", max: "dataMax", name: tr("strike maximal de la réplication", "highest strike in the replication"), nameLocation: "middle", nameGap: 26,
      axisLabel: { formatter: (v: number) => pct(v, 0), showMinLabel: false, showMaxLabel: false } },
    yAxis: { type: "value", scale: true, axisLabel: { formatter: (v: number) => `${num(v * 1e4, 0)} bp` } },
    series: [{ type: "line", name: tr("Ajustement", "Adjustment"), showSymbol: false, color: p.series[0], lineStyle: { width: 2.4 }, areaStyle: { opacity: 0.1 },
      data: data?.tail.strike.map((k, i) => [k, data.tail.adjustment[i]]) ?? [] }],
  }), [data]);

  const termOption = useCallback((p: ChartPalette) => ({
    grid: { ...GRID, top: 24 }, tooltip: { trigger: "axis", valueFormatter: (v: number) => nbp(v, 1) },
    xAxis: { type: "category", data: data?.term.fixing.map((y) => tr(`${y} a`, `${y}y`)) ?? [], name: tr("date de fixing", "fixing date"), nameLocation: "middle", nameGap: 26 },
    yAxis: { type: "value", axisLabel: { formatter: (v: number) => `${num(v * 1e4, 0)} bp` } },
    series: [{ type: "bar", name: tr("Ajustement", "Adjustment"), color: p.series[0], barMaxWidth: 28, data: data?.term.adjustment ?? [] }],
  }), [data]);

  const lia = data?.lia;
  return (
    <div className="split">
      <div className="sticky">
        <Card title={tr("Coupon CMS", "CMS coupon")}>
          <div className="form">
            <Segmented label={tr("Devise", "Currency")} value={req.currency} onChange={(currency) => set({ currency })} options={CCY} />
            <div className="form-row">
              <NumberField label={tr("Fixing dans", "Fixing in")} value={req.fixing_months / 12} suffix={tr("ans", "years")} min={0.25} max={20} digits={2} onChange={(y) => set({ fixing_months: Math.max(3, Math.round(y * 12)) })} />
              <NumberField label={tr("Taux swap", "Swap rate")} value={req.tenor_years} suffix={tr("ans", "years")} min={1} max={30} digits={0} onChange={(tenor_years) => set({ tenor_years: Math.round(tenor_years) })} />
            </div>
            <Segmented label={tr("Période du coupon (paiement après le départ)", "Coupon period (payment after the start)")} value={req.accrual} onChange={(accrual) => set({ accrual })} options={ACCRUAL} />
            <NumberField label={tr("Strike du caplet / floorlet", "Caplet / floorlet strike")} value={req.strike ?? data?.swap_rate ?? 0.03} suffix="%" scale={100} min={-5} max={50} digits={3} step={0.25}
              onChange={(strike) => set({ strike })} hint={req.strike == null ? tr("À la monnaie (taux swap forward)", "At the money (forward swap rate)") : undefined} />
            <NumberField label={tr("Nominal", "Notional")} value={req.notional} min={1} digits={0} step={1_000_000} onChange={(notional) => set({ notional })} />
          </div>
        </Card>
        <Card title={tr("Smile des swaptions", "Swaption smile")}>
          <div className="form">
            <Segmented label={tr("Modèle", "Model")} value={req.model} onChange={switchModel} options={[{ value: "sabr", label: "SABR" }, { value: "normal", label: "Bachelier" }, { value: "black", label: "Black" }]} />
            {req.model === "black"
              ? <NumberField label={tr("Vol de Black", "Black vol")} value={req.vol} suffix="%" scale={100} min={1} max={300} digits={1} onChange={(vol) => set({ vol })} />
              : <NumberField label={req.model === "sabr" ? tr("Vol ATM normale", "ATM normal vol") : tr("Vol normale", "Normal vol")} value={req.vol} suffix="bp" scale={1e4} min={1} max={500} digits={0} onChange={(vol) => set({ vol })} />}
            {req.model === "sabr" && (
              <div className="form-row">
                <NumberField label="β" value={req.sabr_beta} min={0} max={1} step={0.25} digits={2} onChange={(sabr_beta) => set({ sabr_beta })} />
                <NumberField label="ρ" value={req.sabr_rho} min={-0.99} max={0.99} step={0.1} digits={2} onChange={(sabr_rho) => set({ sabr_rho })} />
                <NumberField label="ν" value={req.sabr_nu} min={0} max={3} step={0.1} digits={2} onChange={(sabr_nu) => set({ sabr_nu })} />
              </div>
            )}
          </div>
        </Card>
      </div>
      <div className="grid">
        <ErrorBox error={error} />
        <div className="grid cols-4">
          <Stat label={tr("Taux swap forward", "Forward swap rate")} value={pct(data?.swap_rate, 3)} foot={data ? tr(`Fixing le ${data.fixing}`, `Fixing on ${data.fixing}`) : undefined} busy={isFetching} />
          <Stat label={tr("Taux CMS", "CMS rate")} value={pct(data?.cms_rate, 3)} foot={tr("Espérance sous la mesure de paiement", "Expectation under the payment measure")} busy={isFetching} />
          <Stat label={tr("Ajustement de convexité", "Convexity adjustment")} value={nbp(data?.adjustment, 1)} foot={data ? tr(`a = ${num(data.a, 3)}, b = ${num(data.b, 3)}`, `a = ${num(data.a, 3)}, b = ${num(data.b, 3)}`) : undefined} busy={isFetching} />
          <Stat label={tr("Jambe CMS (1 coupon)", "CMS leg (1 coupon)")} value={money(data?.leg_value, ccy)} foot={data ? tr(`Sans ajustement : ${money(data.leg_value_naive, ccy)}`, `Without adjustment: ${money(data.leg_value_naive, ccy)}`) : undefined} busy={isFetching} />
        </div>
        <div className="grid cols-3">
          <Stat label={tr("Caplet CMS", "CMS caplet")} value={money(data?.caplet, ccy)} foot={data ? tr(`Strike ${pct(data.strike, 3)}`, `Strike ${pct(data.strike, 3)}`) : undefined} busy={isFetching} />
          <Stat label={tr("Floorlet CMS", "CMS floorlet")} value={money(data?.floorlet, ccy)} foot={data ? tr(`Caplet − floorlet = ${money(data.parity_rhs, ccy)}`, `Caplet − floorlet = ${money(data.parity_rhs, ccy)}`) : undefined} busy={isFetching} />
          <Stat label={tr("Ajustement à vol ATM égale", "Adjustment at the same ATM vol")} value={data?.by_model.sabr != null ? `SABR ${nbp(data.by_model.sabr, 1)}` : "—"}
            foot={data ? (["normal", "black"] as const).filter((m) => data.by_model[m] != null).map((m) => `${MODEL_NAME[m]} ${nbp(data.by_model[m], 1)}`).join(" · ") : undefined} busy={isFetching} />
        </div>
        <div className="grid cols-2">
          <Card title={tr("D'où vient l'ajustement : réplication coupée à un strike maximal", "Where the adjustment comes from: replication cut at a highest strike")}>
            {data ? <EChart option={tailOption} height={290} ariaLabel={tr("Ajustement selon le strike maximal de la réplication", "Adjustment against the highest replication strike")} /> : <Skeleton height={270} />}
          </Card>
          <Card title={tr("Ajustement selon la date de fixing", "Adjustment by fixing date")}>
            {data ? <EChart option={termOption} height={290} ariaLabel={tr("Ajustement de convexité selon la maturité", "Convexity adjustment by maturity")} /> : <Skeleton height={270} />}
          </Card>
        </div>
        <Card title={tr("Libor in arrears sur les mêmes dates", "Libor in arrears on the same dates")}>
          {lia ? (
            <div className="grid cols-4">
              <Stat label={tr("Forward de la période", "Period forward")} value={pct(lia.forward, 3)} foot={tr("Payé normalement en fin de période", "Normally paid at the end of the period")} />
              <Stat label={tr("Taux payé en début de période", "Rate paid at the start")} value={pct(lia.in_arrears, 3)} foot={tr(`Ajustement ${nbp(lia.adjustment, 1)}`, `Adjustment ${nbp(lia.adjustment, 1)}`)} />
              <Stat label={tr("Formule fermée de Black", "Black closed form")} value={pct(lia.black_closed_form, 3)} foot={lia.black_vol != null ? tr(`Vol ATM équivalente ${pct(lia.black_vol, 1)}`, `Equivalent ATM vol ${pct(lia.black_vol, 1)}`) : undefined} />
              <Stat label={tr("Valeur du coupon", "Coupon value")} value={money(lia.value, ccy)} foot={tr(`Payé à la date naturelle : ${money(lia.value_natural, ccy)}`, `Paid on the natural date: ${money(lia.value_natural, ccy)}`)} />
            </div>
          ) : <InfoBox>{tr("Forward négatif : Black et SABR sans shift ne s'appliquent pas, passez en Bachelier.", "Negative forward: Black and unshifted SABR do not apply, switch to Bachelier.")}</InfoBox>}
        </Card>
        <InfoBox>{tr(
          "Payer le taux plus tôt que sa date naturelle, ou un taux swap une seule fois au lieu de sur son annuité, revient à recevoir une fonction convexe du taux : l'ajustement est toujours positif et croît avec la variance du taux, donc avec la maturité et la vol. Le graphique de gauche montre qu'une bonne part vient des strikes élevés : à vol ATM égale, un smile SABR avec de la vol de vol donne un ajustement plus grand qu'un smile normal plat. C'est le « conundrum » de Hagan : le prix d'un CMS dépend d'options très loin de la monnaie, peu liquides. Aux longues maturités, avec de la vol de vol, l'ajustement SABR s'envole : la formule de Hagan épaissit trop les ailes quand ν²T est grand, et la réplication est coupée à 10 écarts types. Les vols sont des hypothèses saisies, pas des cotations.",
          "Paying the rate earlier than its natural date, or a swap rate once instead of over its annuity, amounts to receiving a convex function of the rate: the adjustment is always positive and grows with the rate's variance, hence with maturity and vol. The left chart shows that a good share comes from high strikes: at the same ATM vol, a SABR smile with vol of vol gives a larger adjustment than a flat normal smile. This is Hagan's conundrum: a CMS price depends on options far from the money, which are illiquid. At long maturities with vol of vol, the SABR adjustment takes off: Hagan's formula fattens the wings too much when ν²T is large, and the replication is cut at 10 standard deviations. Vols are typed assumptions, not quotes.")}</InfoBox>
        <ProvenancePanel p={data?.provenance} busy={isFetching} />
      </div>
    </div>
  );
}

// ----------------------------------------------------------------------------- CMS spread options

function Spread() {
  const [req, setReq] = useState<CmsSpreadRequest>({
    currency: "EUR", fixing_months: 24, tenor_long: 10, tenor_short: 2, accrual: 1, vol_long: 0.0085, vol_short: 0.0095,
    correlation: 0.8, strike: 0, option_type: "call", notional: 10_000_000, mc_paths: 100_000,
  });
  const set = (patch: Partial<CmsSpreadRequest>) => setReq((r) => ({ ...r, ...patch }));
  const debounced = useDebounced(req, 400);
  const { data, error, isFetching } = useQuery({ queryKey: ["cms-spread", debounced], queryFn: () => cmsApi.spread(debounced), placeholderData: keepPreviousData, retry: false });
  const ccy = req.currency;

  const rhoOption = useCallback((p: ChartPalette) => ({
    grid: { ...GRID, top: 24 }, tooltip: { trigger: "axis", valueFormatter: (v: number) => `${num(v, 1)} bp` },
    xAxis: { type: "value", min: -1, max: 1, name: tr("corrélation ρ", "correlation ρ"), nameLocation: "middle", nameGap: 26 },
    yAxis: { type: "value", axisLabel: { formatter: (v: number) => `${num(v, 0)} bp` } },
    series: [{ type: "line", name: tr("Prix", "Price"), showSymbol: false, color: p.series[0], lineStyle: { width: 2.4 },
      data: data?.by_rho.rho.map((r, i) => [r, data.by_rho.price_bp[i]]) ?? [],
      markLine: { silent: true, symbol: "none", data: [{ xAxis: req.correlation }], lineStyle: { color: p.muted, type: "dashed" }, label: { show: false } } }],
  }), [data, req.correlation]);

  const strikeOption = useCallback((p: ChartPalette) => ({
    legend: {}, grid: GRID, tooltip: { trigger: "axis", valueFormatter: (v: number) => `${num(v, 1)} bp` },
    xAxis: { type: "value", min: "dataMin", max: "dataMax", name: "strike", nameLocation: "middle", nameGap: 26, axisLabel: { formatter: (v: number) => `${num(v * 1e4, 0)}` } },
    yAxis: { type: "value", axisLabel: { formatter: (v: number) => `${num(v, 0)} bp` } },
    series: ["0.5", "0.8", "0.95"].map((c, i) => ({ type: "line", name: `ρ = ${c}`, showSymbol: false, color: p.series[i], lineStyle: { width: 2 },
      data: data?.by_strike.strike.map((k, j) => [k, data.by_strike[c]?.[j]]) ?? [] })),
  }), [data]);

  const tenors = [1, 2, 3, 5, 7, 10, 15, 20, 30].map((y) => ({ value: y, label: tr(`${y} ans`, `${y}Y`) }));
  return (
    <div className="split">
      <div className="sticky">
        <Card title={tr("Spread option", "Spread option")}>
          <div className="form">
            <Segmented label={tr("Devise", "Currency")} value={req.currency} onChange={(currency) => set({ currency })} options={CCY} />
            <Segmented label={tr("Type", "Type")} value={req.option_type} onChange={(option_type) => set({ option_type })} options={[{ value: "call", label: "Call" }, { value: "put", label: "Put" }]} />
            <div className="form-row">
              <SelectField label={tr("Taux long", "Long rate")} value={req.tenor_long} onChange={(tenor_long) => set({ tenor_long: Number(tenor_long) })} options={tenors.filter((t) => t.value >= 2)} />
              <SelectField label={tr("Taux court", "Short rate")} value={req.tenor_short} onChange={(tenor_short) => set({ tenor_short: Number(tenor_short) })} options={tenors.filter((t) => t.value < 30)} />
            </div>
            <div className="form-row">
              <NumberField label={tr("Fixing dans", "Fixing in")} value={req.fixing_months / 12} suffix={tr("ans", "years")} min={0.25} max={10} digits={2} onChange={(y) => set({ fixing_months: Math.max(3, Math.round(y * 12)) })} />
              <NumberField label="Strike" value={req.strike} suffix="bp" scale={1e4} min={-500} max={500} digits={0} step={10} onChange={(strike) => set({ strike })} />
            </div>
            <div className="form-row">
              <NumberField label={tr("Vol normale long", "Long normal vol")} value={req.vol_long} suffix="bp" scale={1e4} min={1} max={500} digits={0} onChange={(vol_long) => set({ vol_long })} />
              <NumberField label={tr("Vol normale court", "Short normal vol")} value={req.vol_short} suffix="bp" scale={1e4} min={1} max={500} digits={0} onChange={(vol_short) => set({ vol_short })} />
            </div>
            <NumberField label={tr("Corrélation", "Correlation")} value={req.correlation} min={-1} max={1} step={0.05} digits={2} onChange={(correlation) => set({ correlation })} />
            <NumberField label={tr("Nominal", "Notional")} value={req.notional} min={1} digits={0} step={1_000_000} onChange={(notional) => set({ notional })} />
          </div>
        </Card>
      </div>
      <div className="grid">
        <ErrorBox error={error} />
        <div className="grid cols-4">
          <Stat label={tr("Spread CMS forward", "Forward CMS spread")} value={nbp(data?.spread_forward, 1)} foot={data ? tr(`Sans ajustement : ${nbp(data.spread_forward_naive, 1)}`, `Without adjustment: ${nbp(data.spread_forward_naive, 1)}`) : undefined} busy={isFetching} />
          <Stat label={tr("Vol du spread", "Spread vol")} value={nbp(data?.spread_vol, 1)} foot="σ² = σ₁² − 2ρσ₁σ₂ + σ₂²" busy={isFetching} />
          <Stat label={tr("Prime", "Premium")} value={money(data?.price, ccy)} foot={data ? tr(`${num(data.price_bp, 1)} bp du nominal, à terme`, `${num(data.price_bp, 1)} bp of notional, forward`) : undefined} busy={isFetching} />
          <Stat label="Monte Carlo" value={money(data?.mc.price, ccy)} foot={data ? tr(`± ${money(data.mc.se, ccy)} (erreur type)`, `± ${money(data.mc.se, ccy)} (standard error)`) : undefined} busy={isFetching} />
        </div>
        {data && (
          <div className="grid cols-2">
            {(["long", "short"] as const).map((k) => (
              <Stat key={k} label={tr(`Taux CMS ${data.legs[k].tenor} ans`, `${data.legs[k].tenor}Y CMS rate`)} value={pct(data.legs[k].cms, 3)}
                foot={tr(`Forward ${pct(data.legs[k].forward, 3)} + ajustement ${nbp(data.legs[k].adjustment, 1)}`, `Forward ${pct(data.legs[k].forward, 3)} + adjustment ${nbp(data.legs[k].adjustment, 1)}`)} busy={isFetching} />
            ))}
          </div>
        )}
        <div className="grid cols-2">
          <Card title={tr("Prix selon la corrélation", "Price against correlation")}>
            {data ? <EChart option={rhoOption} height={290} ariaLabel={tr("Prix de la spread option selon la corrélation", "Spread option price against correlation")} /> : <Skeleton height={270} />}
          </Card>
          <Card title={tr("Prix selon le strike (bp)", "Price against strike (bp)")}>
            {data ? <EChart option={strikeOption} height={290} ariaLabel={tr("Prix de la spread option selon le strike", "Spread option price against strike")} /> : <Skeleton height={270} />}
          </Card>
        </div>
        <InfoBox>{tr(
          "Une spread option CMS paie selon la pente de la courbe (par exemple 10 ans − 2 ans). On calcule d'abord chaque taux CMS ajusté de sa convexité, puis on applique Bachelier à l'écart, en supposant les deux taux gaussiens et corrélés. Le prix baisse quand la corrélation monte : deux taux très corrélés bougent ensemble, et leur écart varie peu. La corrélation ne se lit sur aucune option vanille : en 2008, des produits indexés sur la pente vendus sur l'hypothèse d'une corrélation élevée ont fortement perdu quand la courbe s'est déformée. Vols et corrélation sont des hypothèses saisies.",
          "A CMS spread option pays on the slope of the curve (for example 10y − 2y). Each CMS rate is first adjusted for convexity, then Bachelier is applied to the spread, assuming both rates are Gaussian and correlated. The price falls as correlation rises: two highly correlated rates move together, and their gap barely changes. Correlation cannot be read on any vanilla option: in 2008, products indexed on the slope and sold on the assumption of high correlation lost heavily when the curve twisted. Vols and correlation are typed assumptions.")}</InfoBox>
        <ProvenancePanel p={data?.provenance} busy={isFetching} />
      </div>
    </div>
  );
}

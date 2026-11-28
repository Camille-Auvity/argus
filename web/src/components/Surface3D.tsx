import { useCallback, useEffect, useState } from "react";
import { pct } from "../lib/format";
import { tr } from "../lib/i18n";
import { useTheme, type ChartPalette, type ThemeMode } from "../lib/theme";
import { EChart } from "./EChart";
import { Skeleton } from "./ui";

/** Volatility surface in 3D (drag to rotate, scroll to zoom). echarts-gl is loaded only when a 3D view is shown. */

let glLoaded: Promise<unknown> | null = null;
const loadGl = () => (glLoaded ??= import("echarts-gl"));

const RAMP: Record<ThemeMode, string[]> = {
  light: ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"],
  dark: ["#0d366b", "#184f95", "#256abf", "#3987e5", "#6da7ec", "#9ec5f4", "#cde2fb"],
};
// diverging ramp for a change of surface: blue = lower vol, red = higher vol
const DIVERGING = ["#184f95", "#6da7ec", "#e8e8e8", "#f08a6c", "#b3261e"];

interface Props {
  moneyness: number[];             // x: K/F
  days: number[];                  // y: maturity in days
  z: (number | null)[][];          // [maturity][moneyness]
  height?: number;
  diverging?: boolean;             // a change of vol (centred on 0) rather than a level
  zName?: string;
  ariaLabel: string;
}

export function Surface3D({ moneyness, days, z, height = 480, diverging = false, zName, ariaLabel }: Props) {
  const [ready, setReady] = useState(false);
  const { mode } = useTheme();
  useEffect(() => {
    let live = true;
    loadGl().then(() => live && setReady(true));
    return () => { live = false; };
  }, []);

  const option = useCallback((p: ChartPalette) => {
    const finite = z.flat().filter((v): v is number => v !== null && Number.isFinite(v)).sort((a, b) => a - b);
    const q = (x: number) => finite[Math.min(finite.length - 1, Math.max(0, Math.round(x * (finite.length - 1))))] ?? 0;
    let lo = q(0.02), hi = q(0.98);
    if (diverging) { const m = Math.max(Math.abs(lo), Math.abs(hi), 1e-4); lo = -m; hi = m; }
    // vertical axis from just below the lowest point: starting at 0 would flatten the shape against the floor
    const zMin = diverging ? undefined : Math.max(0, Math.floor((finite[0] ?? 0) * 20) / 20);
    // echarts-gl draws nothing if a cell is missing: drop the maturities not covered (beyond the last quoted expiry),
    // and fill an isolated hole (local vol where the surface has an arbitrage) with its nearest neighbour on the row
    const ok = (v: number | null | undefined): v is number => v !== null && v !== undefined && Number.isFinite(v);
    const rows = days.map((d, i) => ({ d, row: z[i] ?? [] })).filter(({ row }) => row.filter(ok).length >= row.length / 2);
    const data: number[][] = [];
    rows.forEach(({ d, row }) => moneyness.forEach((m, j) => {
      let v = row[j];
      for (let s = 1; !ok(v) && s < row.length; s++) v = ok(row[j - s]) ? row[j - s] : row[j + s];
      data.push([m, d, ok(v) ? v : 0]);
    }));
    const shownDays = rows.map((r) => r.d);
    const axis = (name: string, fmt: (v: number) => string) => ({
      name, nameTextStyle: { color: p.muted, fontSize: 11 },
      axisLabel: { color: p.muted, fontSize: 10, formatter: fmt },
      axisLine: { lineStyle: { color: p.axis } }, splitLine: { lineStyle: { color: p.grid } },
      axisPointer: { lineStyle: { color: p.muted } },
    });
    const narrow = typeof window !== "undefined" && window.innerWidth < 640;   // phones: step the camera back
    const fmtZ = (v: number) => (diverging ? `${v > 0 ? "+" : ""}${(v * 100).toFixed(1)} pts` : pct(v, 0));
    return {
      tooltip: {
        trigger: "item",
        formatter: (it: { value: number[] }) =>
          `K/F ${it.value[0].toFixed(3)} · ${Math.round(it.value[1])} ${tr("j", "d")}<br/><b>${fmtZ(it.value[2])}</b>`,
      },
      visualMap: {
        show: true, dimension: 2, min: lo, max: hi, calculable: true, right: 0, top: "middle", itemHeight: 200,
        inRange: { color: diverging ? DIVERGING : RAMP[mode] }, textStyle: { color: p.textSecondary },
        formatter: (v: number) => fmtZ(v),
      },
      xAxis3D: { type: "value", min: moneyness[0], max: moneyness[moneyness.length - 1], ...axis("K/F", (v) => v.toFixed(2)) },
      yAxis3D: { type: "value", min: shownDays[0], max: shownDays[shownDays.length - 1], ...axis(tr("Jours", "Days"), (v) => `${Math.round(v)}`) },
      zAxis3D: { type: "value", min: zMin, ...axis(zName ?? tr("Vol", "Vol"), fmtZ) },
      grid3D: {
        boxWidth: 120, boxDepth: 95, boxHeight: 70, top: -10,
        viewControl: { alpha: 22, beta: 40, distance: narrow ? 250 : 175, rotateSensitivity: 1.2, zoomSensitivity: 1 },
        light: { main: { intensity: 1.1, shadow: false }, ambient: { intensity: 0.45 } },
        axisPointer: { lineStyle: { color: p.muted } },
      },
      series: [{
        type: "surface", data, shading: "lambert", wireframe: { show: true, lineStyle: { color: p.grid, width: 0.6 } },
        itemStyle: { opacity: 0.95 },
      }],
    };
  }, [moneyness, days, z, diverging, mode, zName]);

  if (!ready) return <Skeleton height={height} />;
  return <EChart option={option} height={height} ariaLabel={ariaLabel} />;
}

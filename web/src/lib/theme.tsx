import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

export type ThemeMode = "dark" | "light";

/** Visual worlds. "classic" is the original design (dark / light toggle); the others have one fixed scheme each. */
export type Design = "classic" | "eyes" | "metro" | "billets" | "paper";

export const DESIGNS: { value: Design; label: [string, string]; mode: ThemeMode | null }[] = [
  { value: "classic", label: ["Classique", "Classic"] as [string, string], mode: null },
  { value: "eyes", label: ["Les cent yeux", "Hundred eyes"] as [string, string], mode: "light" },
  { value: "metro", label: ["Plan de métro", "Metro map"] as [string, string], mode: "dark" },
  { value: "billets", label: ["Série de billets", "Banknote series"] as [string, string], mode: "light" },
  { value: "paper", label: ["Working paper", "Working paper"] as [string, string], mode: "light" },
];

/** Chart palette — the validated reference palette, stepped per mode (mirrors tokens.css). */
export interface ChartPalette {
  surface: string;
  text: string;
  textSecondary: string;
  muted: string;
  grid: string;
  axis: string;
  series: string[];
  good: string;
  critical: string;
  /** diverging blue <-> red with a gray midpoint, for sentiment */
  diverging: [string, string, string];
  /** chart typography (mirrors the design's --font) */
  font: string;
  /** sequential ramp (7 steps) for heatmaps and surfaces, its low end receding into the surface */
  ramp: string[];
  /** diverging ramp (5 steps) for a change of surface: accent = lower, critical = higher */
  divergingRamp: string[];
}

// Classique's ramps (blue), as they were drawn before the worlds existed
const CLASSIC_RAMP = ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"];
const CLASSIC_DIVERGING = ["#184f95", "#6da7ec", "#e8e8e8", "#f08a6c", "#b3261e"];

const PALETTES: Record<ThemeMode, ChartPalette> = {
  dark: {
    surface: "#1a1a19",
    text: "#ffffff",
    textSecondary: "#c3c2b7",
    muted: "#898781",
    grid: "#2c2c2a",
    axis: "#383835",
    series: ["#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#008300", "#9085e9", "#e66767"],
    good: "#0ca30c",
    critical: "#e66767",
    diverging: ["#e66767", "#383835", "#3987e5"],
    font: "Inter Variable, system-ui, sans-serif",
    ramp: [...CLASSIC_RAMP].reverse(),
    divergingRamp: CLASSIC_DIVERGING,
  },
  light: {
    surface: "#fcfcfb",
    text: "#0b0b0b",
    textSecondary: "#52514e",
    muted: "#6f6d68",
    grid: "#e1e0d9",
    axis: "#c3c2b7",
    series: ["#2a78d6", "#eb6834", "#19a472", "#c48500", "#e46595", "#008300", "#4a3aa7", "#e34948"],
    good: "#0ca30c",
    critical: "#d03b3b",
    diverging: ["#d03b3b", "#f0efec", "#2a78d6"],
    font: "Inter Variable, system-ui, sans-serif",
    ramp: CLASSIC_RAMP,
    divergingRamp: CLASSIC_DIVERGING,
  },
};

const DESIGN_PALETTES: Record<Exclude<Design, "classic">, ChartPalette> = {
  eyes: {
    surface: "#ffffff", text: "#0b1f24", textSecondary: "#3a5157", muted: "#546a6f", grid: "#e3ebe8", axis: "#b9c9c4",
    series: ["#1f4fd1", "#b88d2a", "#1e8a5a", "#5b3fa8", "#b23a48", "#0e7c86", "#8c6a2b", "#546a6f"],
    good: "#1e8a5a", critical: "#b23a48", diverging: ["#b23a48", "#e3ebe8", "#1f4fd1"],
    font: "Hanken Grotesk Variable, system-ui, sans-serif",
    ramp: ["#d7dff7", "#aec0ee", "#829ce5", "#5076db", "#1f4fd1", "#183ea3", "#122e79"],
    divergingRamp: ["#1a43b2", "#819ddc", "#e3ebe8", "#ca9298", "#a03441"],
  },
  metro: {
    surface: "#16234a", text: "#f4f1e8", textSecondary: "#c9c6bc", muted: "#9aa3bd", grid: "#223163", axis: "#34447a",
    series: ["#4d8bf0", "#e5484d", "#f2a541", "#2ba84a", "#a78bfa", "#35c2c1", "#f4f1e8", "#9aa3bd"],
    good: "#2ba84a", critical: "#e5484d", diverging: ["#e5484d", "#34447a", "#4d8bf0"],
    font: "Red Hat Text Variable, system-ui, sans-serif",
    ramp: ["#26427c", "#32579d", "#3e6ec2", "#4d8bf0", "#82aef4", "#afcbf8", "#d8e5fc"],
    divergingRamp: ["#8bb4f5", "#4d8bf0", "#34447a", "#e5484d", "#ee888b"],
  },
  billets: {
    surface: "#ffffff", text: "#1c2230", textSecondary: "#454b57", muted: "#6a6f78", grid: "#e4e7eb", axis: "#c4c8c1",
    series: ["#2f5da8", "#c8423b", "#d67d26", "#2e8b57", "#7b4b94", "#b28f22", "#8a8d91", "#1c2230"],
    good: "#2e8b57", critical: "#c8423b", diverging: ["#c8423b", "#e4e7eb", "#2f5da8"],
    font: "Public Sans Variable, system-ui, sans-serif",
    ramp: ["#dae2ef", "#b4c5e0", "#8ba4ce", "#5d81bb", "#2f5da8", "#254983", "#1b3661"],
    divergingRamp: ["#284f8f", "#8aa2ca", "#e4e7eb", "#d69493", "#b43b35"],
  },
  paper: {
    surface: "#fcfcfa", text: "#16181d", textSecondary: "#3f434c", muted: "#6b6f78", grid: "#e8e6e0", axis: "#16181d",
    series: ["#2b4c7e", "#7a1f2b", "#5e7f3e", "#b8860b", "#6b4e9b", "#3f434c", "#a0522d", "#8a8f98"],
    good: "#2f6b3f", critical: "#9b1c1c", diverging: ["#9b1c1c", "#e8e6e0", "#2b4c7e"],
    font: "Source Serif 4 Variable, Georgia, serif",
    ramp: ["#d9dfe8", "#b3bfd1", "#889bb7", "#5a739a", "#2b4c7e", "#223b62", "#192c49"],
    divergingRamp: ["#25416b", "#8a99af", "#e8e6e0", "#c2817e", "#8c1919"],
  },
};

interface ThemeCtx {
  mode: ThemeMode;
  palette: ChartPalette;
  toggle: () => void;
  design: Design;
  setDesign: (d: Design) => void;
  /** the design menu is an easter egg: a transient menu opened by 3 clicks on the logo or by typing "argus",
   *  closed as soon as a design is picked (or on Escape / outside click); nothing stays on screen */
  pickerOpen: boolean;
  togglePicker: () => void;
  closePicker: () => void;
}

const Ctx = createContext<ThemeCtx | null>(null);

function initialMode(): ThemeMode {
  const stamped = document.documentElement.dataset.theme;
  if (stamped === "light" || stamped === "dark") return stamped;
  return window.matchMedia?.("(prefers-color-scheme: light)").matches ? "light" : "dark";
}

/** what a visitor sees before choosing anything */
export const DEFAULT_DESIGN: Design = "eyes";

function initialDesign(): Design {
  const stamped = document.documentElement.dataset.design;
  return DESIGNS.some((d) => d.value === stamped) ? (stamped as Design) : DEFAULT_DESIGN;
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [userMode, setMode] = useState<ThemeMode>(initialMode);
  const [design, setDesignState] = useState<Design>(initialDesign);
  const mode = DESIGNS.find((d) => d.value === design)?.mode ?? userMode;

  useEffect(() => {
    document.documentElement.dataset.theme = mode;
    document.documentElement.dataset.design = design;
  }, [mode, design]);

  const [pickerOpen, setPickerOpen] = useState(false);
  const togglePicker = useCallback(() => setPickerOpen((open) => !open), []);
  const closePicker = useCallback(() => setPickerOpen(false), []);

  // typing "argus" anywhere outside a text field toggles the picker
  useEffect(() => {
    let typed = "";
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement | null;
      if (el && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName))) return;
      if (e.key.length !== 1 || e.metaKey || e.ctrlKey || e.altKey) return;
      typed = (typed + e.key.toLowerCase()).slice(-5);
      if (typed === "argus") {
        typed = "";
        togglePicker();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [togglePicker]);

  const setDesign = useCallback((d: Design) => {
    setDesignState(d);
    try {
      localStorage.setItem("argus-design", d);
    } catch {
      /* storage unavailable: design still switches for this session */
    }
  }, []);

  const toggle = useCallback(() => {
    setMode((m) => {
      const next = m === "dark" ? "light" : "dark";
      try {
        localStorage.setItem("qplat-theme", next);
      } catch {
        /* storage unavailable: theme still switches for this session */
      }
      return next;
    });
  }, []);

  const value = useMemo(
    () => ({ mode, palette: design === "classic" ? PALETTES[mode] : DESIGN_PALETTES[design], toggle, design, setDesign,
      pickerOpen, togglePicker, closePicker }),
    [mode, toggle, design, setDesign, pickerOpen, togglePicker, closePicker],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useTheme(): ThemeCtx {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useTheme outside ThemeProvider");
  return ctx;
}

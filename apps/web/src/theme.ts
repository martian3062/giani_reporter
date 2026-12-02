import { useSyncExternalStore } from "react";

/** Light (clay + glass on a soft shader) or dark (matte black). Saved per browser. */
export type Theme = "light" | "dark";

const KEY = "giani-theme";
const EVENT = "giani-theme-change";
const META_COLOR: Record<Theme, string> = { light: "#f3eef8", dark: "#0b0b0d" };

export const currentTheme = (): Theme => (document.documentElement.dataset.theme === "dark" ? "dark" : "light");

export function applyTheme(theme: Theme, persist = true): void {
  document.documentElement.classList.add("theme-ready"); // enables the colour transition after first paint
  document.documentElement.dataset.theme = theme;
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", META_COLOR[theme]);
  if (persist) {
    try {
      localStorage.setItem(KEY, theme);
    } catch {
      /* private mode: the choice just will not persist */
    }
  }
  window.dispatchEvent(new Event(EVENT));
}

const subscribe = (onChange: () => void) => {
  window.addEventListener(EVENT, onChange);
  return () => window.removeEventListener(EVENT, onChange);
};

export function useTheme(): [Theme, () => void] {
  const theme = useSyncExternalStore(subscribe, currentTheme, () => "light" as Theme);
  return [theme, () => applyTheme(theme === "dark" ? "light" : "dark")];
}

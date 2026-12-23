"use client";

import { useState } from "react";

type Theme = "light" | "dark";

/** Switches the viewer between the light theme and the black dark theme. The choice is saved in localStorage
 *  ("theme"); app/layout.tsx applies it before the first paint on the next visit. */
export default function ThemeToggle() {
  // read what the layout's inline script already applied to <html> (the header renders only in the browser, after the
  // data catalogue loads, so there is no server render to disagree with)
  const [theme, setTheme] = useState<Theme>(() =>
    typeof document !== "undefined" && document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light");
  const flip = () => {
    const next: Theme = theme === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    try { localStorage.setItem("theme", next); } catch { /* private mode: the choice lasts for this page only */ }
    setTheme(next);
  };
  const dark = theme === "dark";
  return (
    <button onClick={flip} aria-pressed={dark} title={dark ? "Switch to the light theme" : "Switch to the dark theme"}
      className="min-h-6 whitespace-nowrap rounded-md border border-line px-2.5 py-1.5 text-[13.5px] text-muted hover:bg-surface-2 hover:text-ink">
      <span aria-hidden>{dark ? "☀" : "☾"}</span> {dark ? "Light" : "Dark"}
    </button>
  );
}

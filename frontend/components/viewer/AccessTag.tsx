import { ACCESS_LABELS } from "@/lib/types";

/** GIFT City access status. Status is always shown as text, never by colour alone. */
export function AccessTag({ access }: { access: string }) {
  const tone = access === "now" ? "border-accent text-accent" : access === "now_press" ? "border-warn text-warn" : "border-line text-muted";
  return <span className={`whitespace-nowrap rounded-full border px-1.5 text-[11px] ${tone}`}>{ACCESS_LABELS[access] ?? access}</span>;
}

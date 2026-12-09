import type { KeyboardEvent } from "react";
import { formatCount } from "../lib/format";

export interface TabItem<K extends string> { key: K; label: string; count?: number }

// A row of tabs that filter or switch what is below. Left and Right move between them; the chosen one is in the Tab
// order. A count, when known, follows the name: "Active (108)".
export function Tabs<K extends string>({ label, items, value, onChange }: { label: string; items: readonly TabItem<K>[]; value: K; onChange: (key: K) => void }) {
  const move = (e: KeyboardEvent<HTMLDivElement>) => {
    const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (step === 0) return;
    e.preventDefault();
    const at = items.findIndex((t) => t.key === value);
    const next = items[(at + step + items.length) % items.length];
    onChange(next.key);
    e.currentTarget.querySelector<HTMLElement>(`[data-tab="${next.key}"]`)?.focus();
  };
  return (
    <div className="tabs" role="tablist" aria-label={label} onKeyDown={move}>
      {items.map((t) => (
        <button key={t.key} type="button" role="tab" data-tab={t.key} aria-selected={value === t.key} tabIndex={value === t.key ? 0 : -1} className="tabs__tab" onClick={() => onChange(t.key)}>
          {t.label}{t.count === undefined ? "" : ` (${formatCount(t.count)})`}
        </button>
      ))}
    </div>
  );
}

"use client";

import { Check } from "lucide-react";
import { useRef } from "react";

export type TabItem<K extends string> = {
  key: K;
  label: string;
  /** Número del paso (recorridos por pasos); sin número es una pestaña común. */
  step?: number;
  /** Paso ya completo: muestra un ✓ en vez del número. */
  done?: boolean;
  /** Pequeño contador o aviso a la derecha (p. ej. «3»). */
  badge?: string;
};

/**
 * Barra de pestañas accesible (role=tablist, flechas ← → para moverse). El contenido de cada
 * pestaña lo pinta quien la usa, con `id={`${id}-panel`}` y role="tabpanel".
 */
export function TabBar<K extends string>({
  id,
  label,
  items,
  active,
  onChange,
}: {
  id: string;
  label: string;
  items: TabItem<K>[];
  active: K;
  onChange: (key: K) => void;
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  const move = (from: number, delta: number) => {
    const next = (from + delta + items.length) % items.length;
    onChange(items[next].key);
    refs.current[next]?.focus();
  };

  return (
    <div role="tablist" aria-label={label} className="-mx-5 flex gap-1 overflow-x-auto border-b px-5 md:mx-0 md:px-0">
      {items.map((item, i) => {
        const selected = item.key === active;
        return (
          <button
            key={item.key}
            ref={(el) => {
              refs.current[i] = el;
            }}
            type="button"
            role="tab"
            id={`${id}-tab-${item.key}`}
            aria-selected={selected}
            aria-controls={`${id}-panel`}
            tabIndex={selected ? 0 : -1}
            onClick={() => onChange(item.key)}
            onKeyDown={(e) => {
              if (e.key === "ArrowRight") move(i, 1);
              if (e.key === "ArrowLeft") move(i, -1);
            }}
            className={`relative -mb-px flex h-11 shrink-0 items-center gap-2 border-b-2 px-3.5 text-sm font-semibold transition-colors duration-200 focus-visible:rounded-t-lg focus-visible:ring-2 focus-visible:ring-ring ${
              selected ? "border-primary text-foreground" : "border-transparent text-muted-foreground hover:border-border hover:text-foreground"
            }`}
          >
            {item.step !== undefined && (
              <span
                className={`grid size-5 place-items-center rounded-full text-[11px] font-bold ${
                  selected ? "bg-gradient-primary text-white" : item.done ? "bg-success/15 text-success" : "bg-muted"
                }`}
                aria-hidden
              >
                {item.done ? <Check className="size-3" /> : item.step}
              </span>
            )}
            {item.label}
            {item.done && item.step !== undefined && <span className="sr-only">✓</span>}
            {item.badge && (
              <span className={`rounded-full px-1.5 text-xs ${selected ? "bg-primary/15 text-brand" : "bg-muted"}`}>{item.badge}</span>
            )}
          </button>
        );
      })}
    </div>
  );
}

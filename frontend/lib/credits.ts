import { useCallback, useEffect, useState } from "react";
import { createClient } from "@/lib/supabase/client";

/** Créditos de la API de Claude. La API de Anthropic no informa el saldo: el usuario anota el
 * saldo que ve en la consola (`balance`) y cada recarga (`topup`), y lo que queda se calcula
 * restando el costo de IA registrado (`ai_usage`) desde el último saldo anotado. */
export type CreditKind = "balance" | "topup";

export type CreditEntry = {
  id: number;
  kind: CreditKind;
  amount_usd: number | string; // PostgREST devuelve numeric como texto
  at: string;
  note?: string | null;
};

export type CreditSummary = {
  /** Desde cuándo se cuenta: el último saldo anotado o, si no hay, la primera recarga. */
  since: string;
  /** Saldo anotado + recargas posteriores. */
  loaded: number;
  /** Costo de IA registrado desde `since`. */
  spent: number;
  /** Lo que queda (puede ser negativo si se gastó más de lo anotado). */
  remaining: number;
  /** Fracción que queda, entre 0 y 1. */
  left: number;
  low: boolean;
};

export const CONSOLE_BILLING_URL = "https://platform.claude.com/settings/billing";
/** Se avisa saldo bajo con menos de esto o del 10 % de lo cargado. */
export const LOW_USD = 5;
export const LOW_SHARE = 0.1;

const time = (iso: string) => new Date(iso).getTime();

/** Punto de partida del cálculo: el último saldo anotado más las recargas posteriores; sin
 * saldo, la suma de las recargas desde la primera. `null` si no hay nada anotado. */
export function creditBase(entries: CreditEntry[]): { since: string; loaded: number } | null {
  if (entries.length === 0) return null;
  const sorted = [...entries].sort((a, b) => time(a.at) - time(b.at));
  const balances = sorted.filter((e) => e.kind === "balance");
  const last = balances[balances.length - 1];
  const start = last ?? sorted[0];
  const after = sorted.filter((e) => e.kind === "topup" && (last ? time(e.at) > time(last.at) : true));
  const loaded = (last ? Number(last.amount_usd) : 0) + after.reduce((s, e) => s + Number(e.amount_usd), 0);
  return { since: start.at, loaded };
}

export function creditSummary(entries: CreditEntry[], spent: number): CreditSummary | null {
  const base = creditBase(entries);
  if (!base) return null;
  const remaining = base.loaded - spent;
  const left = base.loaded > 0 ? Math.min(1, Math.max(0, remaining / base.loaded)) : 0;
  return {
    ...base,
    spent,
    remaining,
    left,
    low: remaining < LOW_USD || left < LOW_SHARE,
  };
}

/** Costo de IA desde una fecha, sumado en la base (función `ai_spent_since`, con RLS). Si la
 * función no existe aún (migración sin aplicar), suma las filas (máx. 1000 por el tope de
 * PostgREST). `null` si no se pudo leer. */
export async function spentSince(since: string): Promise<number | null> {
  const supabase = createClient();
  const { data, error } = await supabase.rpc("ai_spent_since", { since });
  if (!error && data !== null) return Number(data);
  const rows = await supabase.from("ai_usage").select("cost_usd").gte("created_at", since).limit(1000);
  if (rows.error || !rows.data) return null;
  return rows.data.reduce((sum, r) => sum + Number(r.cost_usd || 0), 0);
}

/** Lo anotado y el resumen, leídos con RLS. `entries` es `null` mientras carga o si la tabla no
 * existe todavía (migración sin aplicar). */
export function useCredits() {
  const [entries, setEntries] = useState<CreditEntry[] | null>(null);
  const [summary, setSummary] = useState<CreditSummary | null>(null);
  const [tick, setTick] = useState(0);
  const reload = useCallback(() => setTick((n) => n + 1), []);

  useEffect(() => {
    let alive = true;
    void (async () => {
      const { data, error } = await createClient()
        .from("ai_credits")
        .select("id, kind, amount_usd, at, note")
        .order("at", { ascending: false })
        .limit(200);
      if (!alive) return;
      if (error || !data) {
        setEntries(null);
        setSummary(null);
        return;
      }
      const rows = data as CreditEntry[];
      setEntries(rows);
      const base = creditBase(rows);
      if (!base) {
        setSummary(null);
        return;
      }
      const spent = await spentSince(base.since);
      if (alive) setSummary(spent === null ? null : creditSummary(rows, spent));
    })();
    return () => {
      alive = false;
    };
  }, [tick]);

  return { entries, summary, reload };
}

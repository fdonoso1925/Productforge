import { useEffect, useState } from "react";
import { createClient } from "@/lib/supabase/client";

/** Suma del costo de IA (USD) registrado para un lote de anuncios o una página de ventas. */
export function sumCost(rows: { cost_usd: number | string }[]): number {
  return rows.reduce((total, r) => total + Number(r.cost_usd || 0), 0);
}

/** Costo de IA de un lote (`batch_id`) o una página (`page_id`), leído con RLS. `null` mientras
 * carga o si la base aún no tiene la columna (migración sin aplicar): no se muestra nada. */
export function useAiCost(column: "batch_id" | "page_id", id: string, refreshKey = ""): number | null {
  const [cost, setCost] = useState<number | null>(null);
  useEffect(() => {
    let alive = true;
    void createClient()
      .from("ai_usage")
      .select("cost_usd")
      .eq(column, id)
      .then(({ data, error }) => {
        if (alive) setCost(error || !data ? null : sumCost(data));
      });
    return () => {
      alive = false;
    };
  }, [column, id, refreshKey]);
  return cost;
}

export function formatUsd(value: number): string {
  return `US$ ${value.toFixed(2)}`;
}

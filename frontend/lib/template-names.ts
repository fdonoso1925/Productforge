"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";

// Nombres legibles de las plantillas («Minimal Clean» en vez de «minimal-clean»). El catálogo
// es público y casi no cambia: se pide una vez por sesión del navegador y se comparte.
let cache: Promise<Record<string, string>> | null = null;

function load(): Promise<Record<string, string>> {
  cache ??= api
    .templates()
    .then((list) => Object.fromEntries(list.map((t) => [t.id, t.name])))
    .catch(() => {
      cache = null; // reintentar la próxima vez
      return {};
    });
  return cache;
}

/** Devuelve una función id → nombre; mientras carga (o si falla) devuelve el id tal cual. */
export function useTemplateNames(): (id: string | null | undefined) => string {
  const [names, setNames] = useState<Record<string, string>>({});
  useEffect(() => {
    let alive = true;
    void load().then((map) => alive && setNames(map));
    return () => {
      alive = false;
    };
  }, []);
  return (id) => (id ? (names[id] ?? id) : "");
}

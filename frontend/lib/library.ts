// La API puede devolver menos filas de las pedidas. Avanzar por las recibidas.
export async function readPages<T>(fetchPage: (start: number, end: number) => PromiseLike<{
  data: T[] | null; count: number | null; error: unknown;
}>) {
  const result: T[] = [];
  for (;;) {
    const { data, count, error } = await fetchPage(result.length, result.length + 499);
    if (error || !data || count === null) return null;
    result.push(...data);
    if (result.length >= count) return result;
    if (!data.length) return null;
  }
}

export function libraryPage<T>(items: T[], requested: unknown) {
  const pages = Math.max(1, Math.ceil(items.length / 48));
  const n = Number(requested);
  const page = Number.isSafeInteger(n) ? Math.min(pages, Math.max(1, n)) : 1;
  return { page, pages, rows: items.slice((page - 1) * 48, page * 48) };
}

export function canAdvertise(status: string) {
  return status === "ready" || status === "error";
}

export function itemProgress(progress?: { done?: number; total?: number } | null) {
  const { done, total } = progress ?? {};
  if (typeof done !== "number" || typeof total !== "number" || !Number.isInteger(done)
    || !Number.isInteger(total) || total <= 0 || done < 0 || done > total) return null;
  return { done, total, percent: Math.round(100 * done / total) };
}

/** Carga masiva de imágenes propias: a qué anuncio (y formato) va cada archivo.
 *
 * El nombre manda: el número del anuncio («3.png», «anuncio-03.jpg») y, si lo trae, el formato
 * («3_9x16.png», «4-5_2.jpg»). Los archivos sin número válido se reparten en orden entre los
 * anuncios que quedaron libres. Si un anuncio recibe un solo archivo sin formato en el nombre,
 * va en todos sus formatos (se recorta a cada uno); si recibe varios, cada uno va al formato
 * que dice su nombre o, si no lo dice, al más parecido a su proporción. */

export const RATIO_VALUES: Record<string, number> = { "4x5": 4 / 5, "9x16": 9 / 16, "1x1": 1 };
export const ALL = "all";

export type FileInfo = { name: string; width: number; height: number };
export type PackTarget = { number: number; ratios: string[] };
export type Assignment = { item: number | null; ratio: string };

const RATIO_IN_NAME = /(9\s*[x:×_-]\s*16|4\s*[x:×_-]\s*5|1\s*[x:×_-]\s*1)/i;

export function parseName(name: string): { number: number | null; ratio: string | null } {
  let base = name.replace(/\.[a-z0-9]+$/i, "");
  const found = base.match(RATIO_IN_NAME);
  let ratio: string | null = null;
  if (found) {
    const [a, b] = found[0].split(/\s*[x:×_-]\s*/i);
    ratio = `${Number(a)}x${Number(b)}`;
    base = base.replace(found[0], " ");
  }
  const digits = base.match(/\d+/);
  return { number: digits ? Number(digits[0]) : null, ratio };
}

/** El formato del anuncio más parecido a la proporción de la imagen. */
export function closestRatio(width: number, height: number, ratios: string[]): string {
  const aspect = width / Math.max(1, height);
  return [...ratios].sort(
    (a, b) => Math.abs((RATIO_VALUES[a] ?? 1) - aspect) - Math.abs((RATIO_VALUES[b] ?? 1) - aspect),
  )[0];
}

export function assignFiles(files: FileInfo[], items: PackTarget[]): Assignment[] {
  const numbers = new Set(items.map((i) => i.number));
  const parsed = files.map((f) => parseName(f.name));
  const item: (number | null)[] = parsed.map((p) => (p.number !== null && numbers.has(p.number) ? p.number : null));
  const taken = new Set(item.filter((n): n is number => n !== null));
  const free = items.map((i) => i.number).filter((n) => !taken.has(n));
  const loose = files
    .map((f, i) => ({ f, i }))
    .filter(({ i }) => item[i] === null)
    .sort((a, b) => a.f.name.localeCompare(b.f.name, undefined, { numeric: true }));
  for (const { i } of loose) item[i] = free.shift() ?? null;

  const perItem = new Map<number, number>();
  for (const n of item) if (n !== null) perItem.set(n, (perItem.get(n) ?? 0) + 1);
  return files.map((f, i) => {
    const n = item[i];
    if (n === null) return { item: null, ratio: ALL };
    const ratios = items.find((t) => t.number === n)?.ratios ?? [];
    const named = parsed[i].ratio;
    if (named && ratios.includes(named)) return { item: n, ratio: named };
    if ((perItem.get(n) ?? 0) > 1 && ratios.length) return { item: n, ratio: closestRatio(f.width, f.height, ratios) };
    return { item: n, ratio: ALL };
  });
}

/** Qué creativo (formato) recibe qué archivo. Un archivo de un formato concreto gana a uno
 * para «todos» en ese formato. */
export function targets(
  assignments: Assignment[],
  creativeIds: Record<number, Record<string, string>>,
): Map<string, number> {
  const out = new Map<string, number>();
  const order = assignments.map((a, i) => ({ a, i })).sort((x, y) => Number(x.a.ratio !== ALL) - Number(y.a.ratio !== ALL));
  for (const { a, i } of order) {
    if (a.item === null) continue;
    const ids = creativeIds[a.item] ?? {};
    const ratios = a.ratio === ALL ? Object.keys(ids) : [a.ratio];
    for (const r of ratios) if (ids[r]) out.set(ids[r], i);
  }
  return out;
}

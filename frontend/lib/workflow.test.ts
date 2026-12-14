import { afterEach, describe, expect, it, vi } from "vitest";
import { once, readDraft, storeDraft } from "./workflow";
import { canAdvertise, itemProgress, libraryPage, readPages } from "./library";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("solicitudes de IA", () => {
  it("comparte una petición durante la navegación y admite una nueva al terminar", async () => {
    const run = vi.fn(async () => 7);
    const first = once("owner:problems:A", run);
    expect(once("owner:problems:A", run)).toBe(first);
    await Promise.all([first, once("owner:problems:B", run)]);
    expect(run).toHaveBeenCalledTimes(2);
    await once("owner:problems:A", run);
    expect(run).toHaveBeenCalledTimes(3);
  });

  it("permite reintentar después de un error", async () => {
    await expect(once("outline", async () => { throw new Error("offline"); })).rejects.toThrow();
    expect(await once("outline", async () => "ready")).toBe("ready");
  });
});

describe("borradores", () => {
  it("recupera, separa y descarta los datos por propietario e idioma", () => {
    const db = new Map<string, string>();
    vi.stubGlobal("localStorage", {
      getItem: db.get.bind(db), setItem: db.set.bind(db), removeItem: db.delete.bind(db),
    });
    const data = { step: 2, state: { niche: "Cocina" } };
    expect(storeDraft("package:a:es", data)).toBe(true);
    expect(readDraft("package:a:es")).toEqual(data);
    expect(readDraft("package:b:es")).toBeNull();
    expect(readDraft("package:a:pt")).toBeNull();
    expect(readDraft("ads:a:es")).toBeNull();
    storeDraft("package:a:es", null);
    expect(readDraft("package:a:es")).toBeNull();
    storeDraft("ads:a:es", data);
    vi.useFakeTimers();
    vi.setSystemTime(Date.now() + 8 * 86400000);
    expect(readDraft("ads:a:es")).toBeNull();
  });

  it("no guarda sin propietario ni falla si el almacenamiento está bloqueado", () => {
    vi.stubGlobal("localStorage", {});
    expect(storeDraft("", {})).toBe(false);
    expect(storeDraft("a", {})).toBe(false);
    expect(readDraft("a")).toBeNull();
  });
});

describe("biblioteca", () => {
  it("lee paquetes anteriores al 100 aunque el servidor limite el tamaño", async () => {
    const rows = Array.from({ length: 125 }, (_, i) => i);
    const all = await readPages(async (start) => ({
      data: rows.slice(start, start + 30), count: rows.length, error: null,
    }));
    expect(all).toEqual(rows);
    expect(libraryPage(all!, 3).rows).toContain(124);
    expect(libraryPage(all!.filter(x => x === 119), 5)).toEqual({ page: 1, pages: 1, rows: [119] });
  });

  it("no confunde un fallo con una biblioteca vacía", async () => {
    expect(await readPages(async () => ({ data: [], count: 0, error: null }))).toEqual([]);
    expect(await readPages(async () => ({ data: [], count: 12, error: null }))).toBeNull();
    expect(await readPages(async () => ({ data: null, count: null, error: true }))).toBeNull();
  });

  it("solo permite anuncios para estados aptos", () => {
    expect(["draft", "outline_ready", "generating", "ready", "error"].filter(canAdvertise))
      .toEqual(["ready", "error"]);
  });

  it("solo muestra progreso medible", () => {
    expect(itemProgress({ done: 2, total: 3 })?.percent).toBe(67);
    expect(itemProgress({ done: 0, total: 3 })?.percent).toBe(0);
    expect(itemProgress({ total: 2 })).toBeNull();
    expect(itemProgress({ done: 3, total: 1 })).toBeNull();
    expect(itemProgress(null)).toBeNull();
  });
});

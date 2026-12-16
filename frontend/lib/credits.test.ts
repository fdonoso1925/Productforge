import { describe, expect, it } from "vitest";
import { type CreditEntry, creditBase, creditSummary } from "./credits";

const entry = (id: number, kind: CreditEntry["kind"], amount: number | string, at: string): CreditEntry => ({
  id,
  kind,
  amount_usd: amount,
  at,
});

describe("créditos de IA", () => {
  it("sin nada anotado no hay saldo", () => {
    expect(creditBase([])).toBeNull();
    expect(creditSummary([], 3)).toBeNull();
  });

  it("parte del último saldo anotado y suma solo las recargas posteriores", () => {
    const rows = [
      entry(1, "topup", 100, "2026-11-01T00:00:00Z"),
      entry(2, "balance", "40.50", "2026-12-01T00:00:00Z"),
      entry(3, "topup", 20, "2026-12-10T00:00:00Z"),
      entry(4, "balance", 10, "2026-10-01T00:00:00Z"), // saldo viejo: no cuenta
    ];
    expect(creditBase(rows)).toEqual({ since: "2026-12-01T00:00:00Z", loaded: 60.5 });
  });

  it("sin saldo anotado, suma las recargas desde la primera", () => {
    const rows = [entry(1, "topup", 25, "2026-12-05T00:00:00Z"), entry(2, "topup", 25, "2026-12-01T00:00:00Z")];
    expect(creditBase(rows)).toEqual({ since: "2026-12-01T00:00:00Z", loaded: 50 });
  });

  it("resta lo gastado y avisa cuando queda poco", () => {
    const rows = [entry(1, "balance", 100, "2026-12-01T00:00:00Z")];
    const ok = creditSummary(rows, 30)!;
    expect(ok.remaining).toBe(70);
    expect(ok.left).toBeCloseTo(0.7);
    expect(ok.low).toBe(false);
    expect(creditSummary(rows, 95)!.low).toBe(true); // < 10 %
    const over = creditSummary(rows, 120)!;
    expect(over.remaining).toBe(-20);
    expect(over.left).toBe(0);
    expect(over.low).toBe(true);
    expect(creditSummary([entry(1, "balance", 4, "2026-12-01T00:00:00Z")], 0)!.low).toBe(true); // < US$ 5
  });
});

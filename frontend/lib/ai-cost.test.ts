import { describe, expect, it } from "vitest";
import { formatUsd, sumCost } from "./ai-cost";

describe("costo de IA", () => {
  it("suma el costo de las llamadas (PostgREST devuelve numeric como texto)", () => {
    expect(sumCost([{ cost_usd: "0.12345" }, { cost_usd: 1.5 }, { cost_usd: "0" }])).toBeCloseTo(1.62345);
    expect(sumCost([])).toBe(0);
  });
  it("muestra dólares con 2 decimales", () => {
    expect(formatUsd(1.62345)).toBe("US$ 1.62");
  });
});

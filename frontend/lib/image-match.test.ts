import { describe, expect, it } from "vitest";
import { ALL, assignFiles, closestRatio, parseName, targets } from "./image-match";

const items = [
  { number: 1, ratios: ["4x5", "9x16"] },
  { number: 2, ratios: ["4x5", "9x16"] },
  { number: 3, ratios: ["4x5", "9x16"] },
];
const file = (name: string, width = 1080, height = 1350) => ({ name, width, height });

describe("parseName", () => {
  it("lee el número del anuncio y el formato, sin confundir el formato con el número", () => {
    expect(parseName("3.png")).toEqual({ number: 3, ratio: null });
    expect(parseName("anuncio-03_9x16.jpg")).toEqual({ number: 3, ratio: "9x16" });
    expect(parseName("9x16_2.png")).toEqual({ number: 2, ratio: "9x16" });
    expect(parseName("Gemini 4-5 (1).png")).toEqual({ number: 1, ratio: "4x5" });
    expect(parseName("foto.png")).toEqual({ number: null, ratio: null });
  });
});

describe("assignFiles", () => {
  it("un archivo por anuncio va en todos sus formatos", () => {
    expect(assignFiles([file("2.png"), file("1.png")], items)).toEqual([
      { item: 2, ratio: ALL },
      { item: 1, ratio: ALL },
    ]);
  });

  it("dos archivos del mismo anuncio van cada uno a su formato (nombre o proporción)", () => {
    const got = assignFiles([file("1_9x16.png"), file("1.png", 1080, 1350)], items);
    expect(got).toEqual([
      { item: 1, ratio: "9x16" },
      { item: 1, ratio: "4x5" },
    ]);
  });

  it("los archivos sin número se reparten en orden entre los anuncios libres", () => {
    const got = assignFiles([file("b.png"), file("2.png"), file("a.png"), file("z.png")], items);
    expect(got.map((a) => a.item)).toEqual([3, 2, 1, null]);
  });
});

describe("targets", () => {
  it("el archivo de un formato concreto gana al de «todos»", () => {
    const ids = { 1: { "4x5": "a", "9x16": "b" } };
    const map = targets(
      [
        { item: 1, ratio: "9x16" },
        { item: 1, ratio: ALL },
      ],
      ids,
    );
    expect(Object.fromEntries(map)).toEqual({ a: 1, b: 0 });
  });

  it("elige el formato más parecido", () => {
    expect(closestRatio(1080, 1920, ["4x5", "9x16"])).toBe("9x16");
  });
});

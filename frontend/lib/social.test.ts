import { describe, expect, it } from "vitest";
import { captionsFor, countsError, hashtagsText, isHttpsUrl, isWorking, networkStates, overallPercent, parseHashtags, scheduleError, type SocialPostRow, type SocialSetRow } from "./social";

describe("redes sociales", () => {
  it("lee hashtags con o sin #, comas o espacios, sin repetir", () => {
    expect(parseHashtags("#uno dos, #Tres  #uno ##cuatro")).toEqual(["uno", "dos", "Tres", "cuatro"]);
    expect(hashtagsText(["a", "b"])).toBe("#a #b");
    expect(parseHashtags(hashtagsText(["a", "b"]))).toEqual(["a", "b"]);
  });

  it("valida la cantidad pedida con los límites del backend", () => {
    expect(countsError({ image: 0, carousel: 0, reel: 0 })).toBe("none");
    expect(countsError({ image: 10, carousel: 6, reel: 0 })).toBe("tooMany");
    expect(countsError({ image: 3, carousel: 2, reel: 1 })).toBeNull();
  });

  it("solo programa a futuro y hasta 60 días", () => {
    const now = Date.parse("2026-12-15T12:00:00Z");
    expect(scheduleError(null, now)).toBeNull();
    expect(scheduleError("2026-12-15T12:01:00Z", now)).toBe("past");
    expect(scheduleError("2026-12-16T09:00:00Z", now)).toBeNull();
    expect(scheduleError("2027-03-01T09:00:00Z", now)).toBe("far");
  });

  it("el enlace de compra debe ser https con dominio", () => {
    expect(isHttpsUrl("https://pay.hotmart.com/X1")).toBe(true);
    expect(isHttpsUrl("http://pay.hotmart.com/X1")).toBe(false);
    expect(isHttpsUrl("https://localhost")).toBe(false);
    expect(isHttpsUrl("no es un enlace")).toBe(false);
  });

  it("sigue consultando mientras el backend trabaja", () => {
    const set = { status: "review" } as SocialSetRow;
    const post = (status: SocialPostRow["status"]) => ({ status }) as SocialPostRow;
    expect(isWorking({ status: "planning" } as SocialSetRow, [])).toBe(true);
    expect(isWorking(set, [post("review"), post("publishing")])).toBe(true);
    expect(isWorking(set, [post("review"), post("published"), post("scheduled")])).toBe(false);
  });
});

describe("avance al publicar", () => {
  const base = {
    id: "p1",
    kind: "carousel",
    status: "publishing",
    targets: { instagram: true, facebook: true },
    published: {},
    caption: "Texto",
    hashtags: ["a", "b"],
    purpose: "sale",
  } as unknown as SocialPostRow;

  it("cada red: lista, en curso con su porcentaje, en espera o fallida", () => {
    const post = { ...base, published: { instagram: { id: "1" }, facebook: { state: "waiting" } } } as SocialPostRow;
    const progress = { post_id: "p1", network: "facebook", network_percent: 40, percent: 70 } as const;
    expect(networkStates(post, progress)).toEqual([
      { network: "instagram", state: "done", percent: 100 },
      { network: "facebook", state: "running", percent: 40 },
    ]);
    expect(overallPercent(post, progress)).toBe(70);
    const failed = { ...post, status: "partial", published: { instagram: { id: "1" }, facebook: { error: "x", step: "upload" } } } as SocialPostRow;
    expect(networkStates(failed, null).map((r) => r.state)).toEqual(["done", "failed"]);
    const cut = { ...post, status: "partial", published: { instagram: { id: "1" }, facebook: { state: "waiting" } } } as SocialPostRow;
    expect(networkStates(cut, null).map((r) => r.state)).toEqual(["done", "failed"]);
    // Nunca aprobada: no hay nada que resumir.
    expect(networkStates({ ...base, status: "review" } as SocialPostRow, null).map((r) => r.state)).toEqual(["waiting", "waiting"]);
  });

  it("no muestra 100 % hasta que termina, ni el avance de otra publicación", () => {
    expect(overallPercent(base, { post_id: "p1", percent: 100 })).toBe(99);
    expect(overallPercent(base, { post_id: "otra", percent: 60 })).toBe(0);
    expect(overallPercent({ ...base, status: "published" }, null)).toBe(100);
  });

  it("el texto final de cada red es el mismo que publica el backend", () => {
    expect(captionsFor(base, "https://pay.test/x")).toEqual({
      instagram: "Texto\n\n#a #b",
      facebook: "Texto\n\nhttps://pay.test/x\n\n#a #b",
    });
    expect(captionsFor({ ...base, purpose: "value" }, "https://pay.test/x").facebook).toBe("Texto\n\n#a #b");
  });
});

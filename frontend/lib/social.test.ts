import { describe, expect, it } from "vitest";
import { countsError, hashtagsText, isHttpsUrl, isWorking, parseHashtags, scheduleError, type SocialPostRow, type SocialSetRow } from "./social";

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

import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import es from "../messages/es.json";
import pt from "../messages/pt.json";

// Cada componente que pide un texto con `t("clave")` debe encontrarlo en los dos idiomas: si no,
// la pantalla se cae con MISSING_MESSAGE (pasó con `ads.images` cuando otro panel reusó el nombre).
// Se revisan los archivos con UN solo espacio de nombres y claves literales; las dinámicas
// (`t(variable)`, `t(\`x.${y}\`)`) quedan fuera.

const ROOTS = ["app", "components"];

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return files(path);
    return /\.tsx?$/.test(name) && !name.endsWith(".test.ts") ? [path] : [];
  });
}

function lookup(messages: unknown, key: string): unknown {
  return key.split(".").reduce<unknown>((node, part) => {
    return node && typeof node === "object" ? (node as Record<string, unknown>)[part] : undefined;
  }, messages);
}

const checks: { file: string; key: string; raw: boolean }[] = [];
for (const file of ROOTS.flatMap((root) => files(join(__dirname, "..", root)))) {
  const source = readFileSync(file, "utf8");
  // Cada variable con su espacio de nombres: `const tc = useTranslations("x")`. Una variable
  // ligada a más de un espacio (o a uno dinámico) no se revisa.
  const bound = new Map<string, Set<string>>();
  for (const m of source.matchAll(
    /(?:const|let)\s+(\w+)\s*=\s*(?:await\s+)?(?:useTranslations|getTranslations)\(\s*(?:\{\s*(?:locale[^,}]*,\s*)?namespace:\s*)?(["`])([^"`]*)\2/g,
  )) {
    const names = bound.get(m[1]) ?? new Set<string>();
    names.add(m[2] === "`" && m[3].includes("${") ? "*" : m[3]);
    bound.set(m[1], names);
  }
  const short = file.split(/[\\/](?=app|components)/).pop() ?? file;
  for (const [name, namespaces] of bound) {
    if (namespaces.size !== 1 || namespaces.has("*")) continue;
    const [namespace] = namespaces;
    const call = new RegExp(`(?<![\\w.$])${name}(\\.rich|\\.raw|\\.markup)?\\(\\s*"([\\w.]+)"`, "g");
    for (const match of source.matchAll(call)) {
      const key = namespace ? `${namespace}.${match[2]}` : match[2];
      checks.push({ file: short, key, raw: match[1] === ".raw" });
    }
  }
}

describe("textos usados por los componentes", () => {
  it("encuentra claves para revisar", () => {
    expect(checks.length).toBeGreaterThan(100);
  });

  it.each([
    ["es", es],
    ["pt", pt],
  ] as const)("cada t(\"clave\") existe en %s", (_, messages) => {
    const missing = checks
      // `t.raw` puede devolver listas u objetos: basta con que exista.
      .filter(({ key, raw }) => (raw ? lookup(messages, key) === undefined : typeof lookup(messages, key) !== "string"))
      .map(({ file, key }) => `${file}: ${key}`);
    expect([...new Set(missing)]).toEqual([]);
  });
});

"use client";

import { Check, Globe } from "lucide-react";
import { useTranslations } from "next-intl";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { nicheSchema } from "@/lib/schemas";
import type { Market, Niche, SalesReference } from "@/lib/types";
import { ReferencePanel } from "./reference-panel";
import { StepNav } from "./step-nav";
import type { StepProps } from "./wizard";

const MARKETS: Market[] = ["pt-BR", "es-LATAM"];

export function StepNiche({ niches, state, update, nav }: StepProps & { niches: Niche[] }) {
  const t = useTranslations("wizard.niche");
  const tw = useTranslations("workflow");
  const tm = useTranslations("markets");
  const suggestions = niches.filter((n) => n.market === state.market);
  const valid = nicheSchema.safeParse(state.niche).success;

  // Cambiar nicho o mercado invalida los problemas propuestos.
  const set = (patch: { niche?: string; market?: Market; reference?: SalesReference | null }) =>
    update({ ...patch, problems: null, problem: null });

  return (
    <section className="flex flex-col gap-6">
      <h2 className="text-xl font-semibold">{t("heading")}</h2>

      <fieldset className="flex flex-col gap-2">
        <legend className="mb-2 text-sm font-medium">{t("market")}</legend>
        <div className="grid gap-3 sm:grid-cols-2">
          {MARKETS.map((m) => (
            <button
              key={m}
              type="button"
              aria-pressed={state.market === m}
              onClick={() => state.market !== m && set({ market: m, niche: "", reference: null })}
              className={`flex items-center gap-3 rounded-2xl border bg-card p-4 text-left transition-[border-color,background-color,box-shadow] duration-200 ${
                state.market === m ? "border-primary bg-primary/8 ring-2 ring-primary/30" : "hover:border-primary/40"
              }`}
            >
              <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-primary/12 text-brand" aria-hidden>
                <Globe className="size-5" />
              </span>
              <span className="flex-1 font-semibold">{tm(m)}</span>
              {state.market === m && <Check className="size-5 text-brand" aria-hidden />}
            </button>
          ))}
        </div>
      </fieldset>

      <div className="flex flex-col gap-2">
        <span className="text-sm font-medium">{t("suggested")}</span>
        <div className="flex flex-wrap gap-2">
          {suggestions.map((n) => (
            <button
              key={n.id}
              type="button"
              aria-pressed={state.niche === n.name}
              onClick={() => n.name !== state.niche && set({ niche: n.name })}
              className={`rounded-full border px-3.5 py-2 text-sm transition-colors duration-150 ${
                state.niche === n.name ? "border-primary bg-primary/15 font-semibold text-foreground" : "bg-card text-muted-foreground hover:border-primary/40 hover:text-foreground"
              }`}
            >
              {n.name}
            </button>
          ))}
        </div>
      </div>

      <div className="flex max-w-md flex-col gap-2">
        <Label htmlFor="custom-niche">{t("custom")}</Label>
        <Input
          id="custom-niche"
          maxLength={120}
          placeholder={t("customPlaceholder")}
          value={suggestions.some((n) => n.name === state.niche) ? "" : state.niche}
          onChange={(e) => set({ niche: e.target.value })}
        />
      </div>

      <ReferencePanel
        // La referencia se resume en el idioma del mercado: cambiar de mercado la descarta (arriba).
        key={state.market}
        market={state.market}
        value={state.reference}
        onChange={(reference) =>
          // Sin nicho escrito, el de la página sirve de punto de partida.
          set({ reference, ...(reference && !state.niche.trim() && reference.niche_hint ? { niche: reference.niche_hint.slice(0, 120) } : {}) })
        }
      />

      <StepNav nextLabel={state.problems ? undefined : tw("propose")} onNext={nav.next} nextDisabled={!valid} />
    </section>
  );
}

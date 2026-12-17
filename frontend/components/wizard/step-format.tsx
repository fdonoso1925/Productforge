"use client";

import { useTranslations } from "next-intl";
import { Sparkles } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  applyRecommended,
  canAddExtra,
  FORMAT_ICONS,
  makeMain,
  toggleFormat,
} from "@/lib/formats";
import { FORMATS } from "@/lib/types";
import { StepNav } from "./step-nav";
import type { StepProps } from "./wizard";

/**
 * Formatos del paquete: el primero es el producto principal; tocar otros los suma (o quita) como
 * formatos que el paquete incluye sí o sí, como order bump o bonus. «Hacer principal» cambia cuál
 * es el principal.
 */
export function StepFormat({ state, update, nav }: StepProps) {
  const t = useTranslations("wizard.format");
  const tf = useTranslations("formats");
  const pick = { format: state.format, extraFormats: state.extraFormats };
  const recommended = state.problem?.recommended_format ?? null;

  return (
    <section className="flex flex-col gap-6">
      <div className="flex flex-col gap-1">
        <h2 className="text-xl font-semibold">{t("heading")}</h2>
        <p className="text-sm text-muted-foreground">{t("hint")}</p>
      </div>
      {recommended && (
        <div className="flex flex-col gap-2 rounded-2xl border border-primary/40 bg-primary/8 p-4 sm:flex-row sm:items-center sm:justify-between">
          <p className="flex items-start gap-2 text-sm">
            <Sparkles className="mt-0.5 size-4 shrink-0 text-brand" aria-hidden />
            <span>
              <b>{t("recommended", { format: tf(`${recommended}.name`) })}</b>
              {state.problem?.format_reason ? ` ${state.problem.format_reason}` : ""}
            </span>
          </p>
          {recommended !== state.format && (
            <Button size="sm" variant="outline" onClick={() => update(applyRecommended(pick, recommended))}>
              {t("useRecommended")}
            </Button>
          )}
        </div>
      )}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {FORMATS.map((format) => {
          const Icon = FORMAT_ICONS[format];
          const isMain = state.format === format;
          const isExtra = state.extraFormats.includes(format);
          const blocked = !isMain && !isExtra && !canAddExtra(pick, format);
          return (
            <div
              key={format}
              className={`flex flex-col gap-2 rounded-2xl border bg-card p-4 transition-[border-color,background-color,box-shadow] duration-200 ${
                isMain
                  ? "border-primary ring-2 ring-primary/30"
                  : isExtra
                    ? "border-primary/60 bg-primary/5"
                    : "hover:border-primary/40"
              } ${blocked ? "opacity-50" : ""}`}
            >
              <button
                type="button"
                aria-pressed={isMain || isExtra}
                disabled={blocked}
                onClick={() => update(toggleFormat(pick, format))}
                className="flex gap-3 text-left disabled:cursor-not-allowed"
              >
                <Icon
                  className="mt-0.5 size-5 shrink-0 text-brand"
                  aria-hidden
                />
                <span className="flex min-w-0 flex-col gap-1">
                  <span className="flex flex-wrap items-center gap-2 font-medium">
                    {tf(`${format}.name`)}
                    {isMain && (
                      <span className="rounded-full bg-primary px-2 py-0.5 text-[11px] font-semibold text-primary-foreground">
                        {t("main")}
                      </span>
                    )}
                    {isExtra && (
                      <span className="rounded-full border border-primary/60 px-2 py-0.5 text-[11px] font-semibold text-brand">
                        {t("included")}
                      </span>
                    )}
                  </span>
                  <span className="text-sm text-muted-foreground">
                    {tf(`${format}.description`)}
                  </span>
                </span>
              </button>
              {isExtra && (
                <button
                  type="button"
                  onClick={() => update(makeMain(pick, format))}
                  className="self-start text-xs font-medium text-brand hover:underline"
                >
                  {t("makeMain")}
                </button>
              )}
            </div>
          );
        })}
      </div>
      {state.extraFormats.length > 0 && (
        <p className="text-sm text-muted-foreground" aria-live="polite">
          {t("summary", {
            main: tf(`${state.format}.name`),
            extras: state.extraFormats.map((f) => tf(`${f}.name`)).join(", "),
          })}
        </p>
      )}
      <StepNav onBack={nav.back} onNext={nav.next} />
    </section>
  );
}

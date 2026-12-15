"use client";

import { Lightbulb, PackageCheck } from "lucide-react";
import { useTranslations } from "next-intl";
import { useCallback, useState } from "react";
import { Stepper } from "@/components/ui/stepper";
import { useTemplateNames } from "@/lib/template-names";
import type { CoverSpec, Format, Market, Niche, PackageOutline, Problem, SalesReference } from "@/lib/types";
import { DraftGate, DraftNotice, useDraft } from "./draft";
import { StepFormat } from "./step-format";
import { StepNiche } from "./step-niche";
import { StepOutline } from "./step-outline";
import { StepProblem } from "./step-problem";
import { StepTemplate } from "./step-template";

const STEPS = ["niche", "problem", "format", "template", "outline"] as const;

export type WizardState = {
  market: Market;
  niche: string;
  problems: Problem[] | null;
  problem: Problem | null;
  format: Format;
  // Otros formatos que el paquete debe incluir sí o sí (como order bump o bonus).
  extraFormats: Format[];
  templateId: string;
  // Página de ventas de referencia (opcional): inspira los problemas y todo el paquete.
  reference: SalesReference | null;
  // La portada no entra en `inputsKey`: cambiarla no obliga a rehacer el outline.
  cover: CoverSpec;
  // El outline queda atado a las elecciones con que se creó; si cambian, se rehace.
  offerAds?: boolean;
  offerPage?: boolean;
  built: { key: string; productId: string; outline: PackageOutline; dirty: boolean } | null;
};

export function inputsKey(s: WizardState): string {
  return JSON.stringify([s.market, s.niche, s.problem, s.format, s.extraFormats, s.templateId, s.reference]);
}

type Props = { niches: Niche[]; defaultMarket: Market; draftKey: string };
export function Wizard(props: Props) {
  return <DraftGate><PackageForm {...props} /></DraftGate>;
}

function PackageForm({ niches, defaultMarket, draftKey }: Props) {
  const draft = useDraft<{ state: WizardState; step: number }>(draftKey);
  const restored = draft.initial?.state?.cover ? draft.initial : null;
  const [busy, setBusy] = useState(false);
  const t = useTranslations("wizard");
  const [step, setStep] = useState(restored?.step ?? 0);
  const [state, setState] = useState<WizardState>(restored?.state ?? {
    market: defaultMarket,
    niche: "",
    problems: null,
    problem: null,
    format: "pdf_guide",
    extraFormats: [],
    templateId: "minimal-clean",
    reference: null,
    cover: { art: "auto", image_id: null, design: "template" },
    built: null,
  });
  const update = useCallback(
    (patch: Partial<WizardState>, accept?: (s: WizardState) => boolean) =>
      setState((s) => accept && !accept(s) ? s : { ...s, ...patch }),
    [],
  );
  const go = (to: (s: number) => number) => {
    setStep(to);
    window.scrollTo({ top: 0 });
  };
  const next = () => go((s) => Math.min(s + 1, STEPS.length - 1));
  const back = () => go((s) => Math.max(s - 1, 0));
  const nav = { next, back, draftKey, clear: draft.clear, setBusy };
  // Una recarga durante la generación vuelve a la decisión anterior, sin repetir el gasto.
  const safeStep = step === 1 && !state.problems ? 0
    : step === 4 && state.built?.key !== inputsKey(state) ? 3 : step;

  return (
    <main className="mx-auto flex w-full max-w-6xl flex-1 flex-col gap-6 px-5 pt-6 md:px-10 md:pt-8">
      <header className="flex flex-col gap-5">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-[28px] leading-tight font-semibold md:text-[32px]">{t("title")}</h1>
            <p className="mt-1 text-[15px] text-muted-foreground">{t("subtitle")}</p>
          </div>
          <DraftNotice draft={draft} value={state.niche || state.reference || state.market !== defaultMarket || restored
            ? { state, step: safeStep } : null} busy={busy} />
        </div>
        <Stepper
          label={t("title")}
          progressLabel={t("progress", { current: step + 1, total: STEPS.length })}
          steps={STEPS.map((name) => ({ key: name, label: t(`steps.${name}`) }))}
          current={step}
          onSelect={busy ? undefined : (i) => go(() => i)}
        />
      </header>

      <div className="grid flex-1 gap-8 lg:grid-cols-[minmax(0,1fr)_300px]">
        <div className="min-w-0">
          {step === 0 && <StepNiche niches={niches} state={state} update={update} nav={nav} />}
          {step === 1 && <StepProblem state={state} update={update} nav={nav} />}
          {step === 2 && <StepFormat state={state} update={update} nav={nav} />}
          {step === 3 && <StepTemplate state={state} update={update} nav={nav} />}
          {step === 4 && <StepOutline state={state} update={update} nav={nav} />}
        </div>
        <WizardSummary state={state} step={STEPS[step]} />
      </div>
    </main>
  );
}

/** Columna derecha: lo elegido hasta ahora y un consejo para el paso actual. */
function WizardSummary({ state, step }: { state: WizardState; step: (typeof STEPS)[number] }) {
  const t = useTranslations("wizard.summary");
  const tm = useTranslations("markets");
  const tf = useTranslations("formats");
  const templateName = useTemplateNames();
  const rows = [
    { label: t("market"), value: tm(state.market) },
    { label: t("niche"), value: state.niche },
    { label: t("problem"), value: state.problem?.title },
    { label: t("formats"), value: [state.format, ...state.extraFormats].map((f) => tf(`${f}.name`)).join(" · ") },
    { label: t("template"), value: templateName(state.templateId) },
  ];
  return (
    <aside className="hidden flex-col gap-4 lg:flex" aria-label={t("title")}>
      <div className="sticky top-20 flex flex-col gap-4">
        <div className="glass rounded-2xl p-5">
          <p className="flex items-center gap-2 font-heading text-sm font-semibold">
            <PackageCheck className="size-4 text-brand" aria-hidden />
            {t("title")}
          </p>
          <dl className="mt-4 flex flex-col gap-3 text-sm">
            {rows.map((r) => (
              <div key={r.label} className="flex flex-col gap-0.5">
                <dt className="text-xs text-muted-foreground">{r.label}</dt>
                <dd className={r.value ? "line-clamp-3 font-medium" : "text-muted-foreground/70"}>{r.value || t("empty")}</dd>
              </div>
            ))}
          </dl>
        </div>
        <div className="rounded-2xl border border-primary/25 bg-primary/8 p-4 text-sm">
          <p className="flex items-center gap-2 font-semibold text-brand">
            <Lightbulb className="size-4" aria-hidden />
            {t("tipTitle")}
          </p>
          <p className="mt-1.5 leading-relaxed text-muted-foreground">{t(`tips.${step}`)}</p>
        </div>
      </div>
    </aside>
  );
}

export type StepProps = {
  state: WizardState;
  update: (patch: Partial<WizardState>, accept?: (s: WizardState) => boolean) => void;
  nav: { next: () => void; back: () => void; draftKey: string; clear: () => boolean; setBusy: (value: boolean) => void };
};

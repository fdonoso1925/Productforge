"use client";

import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api";
import { applyRecommended } from "@/lib/formats";
import { once } from "@/lib/workflow";
import { referenceKey } from "@/lib/reference";
import { problemSchema } from "@/lib/schemas";
import type { Problem } from "@/lib/types";
import { ErrorBox, Loading, StepNav } from "./step-nav";
import type { StepProps } from "./wizard";

const EMPTY: Problem = {
  title: "",
  audience: "",
  pain: "",
  promised_result: "",
  timeframe: "",
  why_pay: "",
  urgency: 3,
};

export function StepProblem({ state, update, nav }: StepProps) {
  const t = useTranslations("wizard.problem");
  const tf = useTranslations("formats");
  const pick = { format: state.format, extraFormats: state.extraFormats };
  // Elegir un problema deja preseleccionado el formato que la IA recomienda para el principal.
  const choose = (p: Problem) => update({ problem: p, ...applyRecommended(pick, p.recommended_format) });
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const tw = useTranslations("workflow");
  const scope = nav.draftKey;
  const loading = state.problems === null && !error;

  useEffect(() => {
    if (state.problems !== null) return;
    let active = true;
    const key = JSON.stringify([scope, "problems", state.market, state.niche, referenceKey(state.reference)]);
    once(key, () => api.proposeProblems(state.niche, state.market, state.reference)).then(
      ({ problems }) => update(
        {
          problems,
          problem: problems[0] ?? null,
          ...applyRecommended(
            { format: state.format, extraFormats: state.extraFormats },
            problems[0]?.recommended_format,
          ),
        },
        (s) => !s.problems && s.niche === state.niche && s.market === state.market
          && referenceKey(s.reference) === referenceKey(state.reference),
      ),
      (e) => { if (active) setError(e instanceof Error ? e.message : String(e)); },
    );
    return () => { active = false; };
  }, [scope, state.problems, state.niche, state.market, state.reference, state.format, state.extraFormats, attempt, update]);

  const load = () => {
    setError(null);
    setAttempt((n) => n + 1);
    update({ problems: null, problem: null });
  };

  const problem = state.problem;
  const valid = problem !== null && problemSchema.safeParse(problem).success;
  const edit = (patch: Partial<Problem>) => problem && update({ problem: { ...problem, ...patch } });

  return (
    <section className="flex flex-col gap-6">
      <div className="flex items-center justify-between gap-4">
        <h2 className="text-xl font-semibold">{t("heading")}</h2>
        {state.problems && (
          <Button variant="ghost" size="sm" onClick={load} disabled={loading}>
            {t("regenerate")} · IA
          </Button>
        )}
      </div>

      {loading && <Loading text={t("loading")} />}
      {error && <ErrorBox message={error} onRetry={load} retryLabel={tw("retry")} />}

      {state.problems && !loading && (
        <div className="grid gap-3 md:grid-cols-2">
          {state.problems.map((p, i) => {
            const selected = problem?.title === p.title;
            return (
              <button
                key={`${i}-${p.title}`}
                type="button"
                aria-pressed={selected}
                onClick={() => choose(p)}
                className={`flex flex-col gap-2 rounded-2xl border bg-card p-4 text-left transition-[border-color,background-color,box-shadow] duration-200 ${
                  selected ? "border-primary bg-primary/8 ring-2 ring-primary/30" : "hover:border-primary/40"
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <span className="font-medium leading-snug">{p.title}</span>
                  <Badge variant={p.urgency >= 4 ? "default" : "secondary"}>
                    {t("urgency", { value: p.urgency })}
                  </Badge>
                </div>
                <span className="text-sm text-muted-foreground">
                  <b>{t("audience")}:</b> {p.audience}
                </span>
                <span className="text-sm text-muted-foreground">
                  <b>{t("result")}:</b> {p.promised_result} · {p.timeframe}
                </span>
                {p.recommended_format && (
                  <span className="text-xs font-medium text-brand">
                    {t("recommended", { format: tf(`${p.recommended_format}.name`) })}
                  </span>
                )}
              </button>
            );
          })}
          <button
            type="button"
            onClick={() => update({ problem: { ...EMPTY } })}
            className="rounded-2xl border border-dashed p-4 text-left text-sm text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground"
          >
            + {t("own")}
          </button>
        </div>
      )}

      {problem && !loading && (
        <div className="grid gap-4 rounded-2xl border bg-card p-4 md:grid-cols-2">
          <h3 className="font-medium md:col-span-2">{t("edit")}</h3>
          <Field label={t("titleField")} className="md:col-span-2">
            <Input maxLength={500} value={problem.title} onChange={(e) => edit({ title: e.target.value })} />
          </Field>
          <Field label={t("audience")}>
            <Textarea maxLength={1000} value={problem.audience} onChange={(e) => edit({ audience: e.target.value })} />
          </Field>
          <Field label={t("timeframe")}>
            <Input maxLength={400} value={problem.timeframe} onChange={(e) => edit({ timeframe: e.target.value })} />
          </Field>
          <Field label={t("pain")}>
            <Textarea maxLength={1000} value={problem.pain} onChange={(e) => edit({ pain: e.target.value })} />
          </Field>
          <Field label={t("result")}>
            <Textarea
              maxLength={1000}
              value={problem.promised_result}
              onChange={(e) => edit({ promised_result: e.target.value })}
            />
          </Field>
        </div>
      )}

      <StepNav onBack={nav.back} onNext={nav.next} nextDisabled={!valid} />
    </section>
  );
}

function Field({ label, className, children }: { label: string; className?: string; children: React.ReactNode }) {
  return (
    <div className={`flex flex-col gap-1.5 ${className ?? ""}`}>
      <Label>{label}</Label>
      {children}
    </div>
  );
}

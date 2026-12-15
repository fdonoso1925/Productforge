"use client";

import { Pause, RefreshCw, Rocket, ShieldAlert } from "lucide-react";
import { Link } from "@/i18n/navigation";
import { useTranslations } from "next-intl";
import { useCallback, useEffect, useRef, useState } from "react";
import { ConfirmButton } from "@/components/product/confirm-button";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ErrorBox } from "@/components/wizard/step-nav";
import {
  BUDGET_MODES,
  CAMPAIGN_CTAS,
  fitBudgets,
  fromLocalInput,
  toLocalInput,
  type BudgetMode,
  type CampaignCta,
  type MetaBatch,
  type MetaPlan,
  type MetaStatus,
} from "@/lib/ads";
import { ApiError, api } from "@/lib/api";
import { MetaUploadPlan } from "./meta-plan";

const POLL_MS = 3000;
const SELECT_CLASS = "h-11 w-full min-w-0 rounded-[14px] border border-border bg-card px-3 text-sm font-semibold";

function message(e: unknown): string {
  if (e instanceof ApiError) return e.errors.length ? e.errors.join(" · ") : e.message;
  return e instanceof Error ? e.message : String(e);
}

/**
 * Subir el lote a Meta Ads. Campaña, conjunto y anuncios se crean SIEMPRE en pausa: no se gasta nada
 * hasta que el usuario los active en Ads Manager. Las métricas se leen solas cada 6 horas.
 */
export function MetaPanel({
  batchId,
  market,
  refreshKey,
  urls,
}: {
  batchId: string;
  market: string;
  refreshKey: string;
  /** Miniaturas firmadas de los creativos (para la lista de lo que se sube). */
  urls: Record<string, string>;
}) {
  const t = useTranslations("ads.meta");
  const [account, setAccount] = useState<MetaStatus | null>(null);
  const [state, setState] = useState<MetaBatch | null>(null);
  const [nonce, setNonce] = useState(0);
  const prefilled = useRef(false);
  // Con la campaña ya completa: el usuario puede pedir otra (p. ej. si la archivó en Ads Manager).
  const [again, setAgain] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // La campaña del lote sigue en Meta con otros ajustes: qué cambió (para ofrecer una nueva).
  const [conflict, setConflict] = useState<string[] | null>(null);
  const [newBudget, setNewBudget] = useState("");
  const [newBudgets, setNewBudgets] = useState<string[]>([]);
  const [newStart, setNewStart] = useState("");
  // La hora actual para validar el inicio (se refresca: no se lee el reloj al dibujar).
  const [now, setNow] = useState(0);
  useEffect(() => {
    const tick = () => setNow(Date.now());
    tick();
    const timer = setInterval(tick, 30_000);
    return () => clearInterval(timer);
  }, []);
  // Cuántas campañas tendrá la estructura 3-1-5 (del plan): un presupuesto por cada una.
  const [planCampaigns, setPlanCampaigns] = useState(0);
  const [planSplit, setPlanSplit] = useState(true);
  const onPlan = useCallback((plan: MetaPlan | null) => {
    setPlanCampaigns(plan?.structure === "split" ? plan.campaigns : 0);
    setPlanSplit(plan?.structure !== "angles");
  }, []);
  const [form, setForm] = useState<{
    link: string;
    objective: string;
    budget: string;
    budgets: string[];
    start: string;
    cta: CampaignCta;
    countries: string;
    mode: BudgetMode;
  }>({ link: "", objective: "traffic", budget: "5", budgets: [], start: "", cta: "auto", countries: "", mode: "cbo" });

  useEffect(() => {
    let alive = true;
    void api
      .adsMetaStatus()
      .then((s) => {
        if (!alive) return;
        setAccount(s);
        setForm((f) => (f.countries ? f : { ...f, countries: (s.default_countries[market.slice(0, 2)] ?? []).join(", ") }));
      })
      .catch(() => alive && setAccount(null)); // Meta es un extra: nunca estorba el resto
    return () => {
      alive = false;
    };
  }, [market]);

  useEffect(() => {
    if (!account?.configured) return;
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    const tick = async () => {
      try {
        const next = await api.adsMeta(batchId);
        if (!alive) return;
        setState(next);
        // Una vez: precarga los ajustes de la campaña ya creada (completar sin volver a escribirlos).
        if (!prefilled.current && next.campaign_id) {
          prefilled.current = true;
          setForm((f) => ({
            link: next.link_url ?? f.link,
            objective: next.objective ?? f.objective,
            budget: next.daily_budget != null ? String(next.daily_budget) : f.budget,
            budgets: next.campaign_budgets?.length ? next.campaign_budgets.map(String) : f.budgets,
            start: toLocalInput(next.start_time) || f.start,
            cta: next.cta ?? f.cta,
            countries: next.countries.length ? next.countries.join(", ") : f.countries,
            mode: next.budget_mode ?? f.mode,
          }));
        }
        if (next.status === "publishing") timer = setTimeout(tick, POLL_MS);
      } catch {
        if (alive) setState(null);
      }
    };
    void tick();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [batchId, account?.configured, refreshKey, nonce]);

  if (!account) return null;

  if (!account.configured) {
    return (
      <p className="text-xs text-muted-foreground">
        {t("notConfigured", { missing: account.missing.join(", ") })}{" "}
        <Link href="/settings" className="text-primary underline underline-offset-2">
          {t("connectLink")}
        </Link>
      </p>
    );
  }

  // CBO 3-1-5: un presupuesto por campaña (las que arma el plan). ABO: un solo total.
  const perCampaign = form.mode === "cbo" && planSplit && planCampaigns > 0;
  const campaignBudgets = fitBudgets(form.budgets, planCampaigns, form.budget);

  const publish = async (newCampaign: boolean) => {
    setConflict(null);
    setError(null);
    try {
      await api.adsMetaPublish(batchId, {
        link_url: form.link.trim(),
        objective: form.objective as "traffic" | "sales",
        ...(perCampaign
          ? { campaign_budgets: campaignBudgets.map(Number) }
          : { daily_budget: Number(form.budget) }),
        start_time: fromLocalInput(form.start),
        cta: form.cta,
        budget_mode: form.mode,
        countries: form.countries
          .split(/[,\s]+/)
          .map((c) => c.trim().toUpperCase())
          .filter(Boolean),
        ...(newCampaign ? { new_campaign: true } : {}),
      });
      setNonce((n) => n + 1);
    } catch (e) {
      if (e instanceof ApiError && e.code === "campaign_settings_changed") setConflict(e.errors);
      else if (e instanceof ApiError && e.code === "campaign_confirmation_required") setConflict([]);
      else setError(e instanceof ApiError ? e.message : String(e));
    }
  };

  const run = async (action: () => Promise<unknown>) => {
    setError(null);
    try {
      await action();
      setNonce((n) => n + 1);
    } catch (e) {
      setError(message(e));
    }
  };

  const countries = form.countries
    .split(/[,\s]+/)
    .map((c) => c.trim().toUpperCase())
    .filter(Boolean);
  const budget = Number(form.budget);
  const linkOk = /^https:\/\/[^\s/]+\.[^\s/]+/.test(form.link.trim());
  const startIso = fromLocalInput(form.start);
  const startOk = !form.start || (startIso !== null && new Date(startIso).getTime() > now);
  const budgetOk = perCampaign ? campaignBudgets.every((b) => Number(b) > 0) : budget > 0;
  const valid = linkOk && budgetOk && countries.length > 0 && startOk;
  const missing = [
    !linkOk && t("link"),
    !budgetOk && t("budget", { currency: "" }).trim(),
    !countries.length && t("countries"),
    !startOk && t("start.label"),
  ].filter(
    (m): m is string => Boolean(m),
  );
  const publishing = state?.status === "publishing";
  const published = state && state.status !== "none";

  const planMode: BudgetMode = state?.budget_mode && state.status !== "none" && !again ? state.budget_mode : form.mode;

  return (
    <>
    <MetaUploadPlan
      batchId={batchId}
      urls={urls}
      refreshKey={`${refreshKey}|${state?.status ?? ""}|${nonce}`}
      mode={planMode}
      onPlan={onPlan}
    />
    <section className="flex flex-col gap-3 rounded-xl border bg-muted/30 p-4" aria-label={t("title")}>
      <div>
        <h3 className="flex items-center gap-2 font-semibold">
          <Rocket className="size-4" aria-hidden />
          {t("title")}
        </h3>
        <p className="text-sm text-muted-foreground">{t("hint")}</p>
        {account.account_name && (
          <p className="text-xs text-muted-foreground">
            {t("account", { name: account.account_name, currency: account.currency ?? "" })}
          </p>
        )}
        {account.account_active === false && <p className="text-xs text-destructive">{t("inactive")}</p>}
        {account.error && <p className="text-xs text-destructive">{account.error}</p>}
      </div>

      {published && state && (
        <div className="flex flex-col gap-2 text-sm" aria-live="polite">
          <p>
            {publishing && (
              <span className="mr-2 inline-block size-3 animate-spin rounded-full border-2 border-primary border-t-transparent align-middle" aria-hidden />
            )}
            {t(`status.${state.status}`, { uploaded: state.uploaded, total: state.total, failed: state.failed })}
            {state.skipped > 0 && <span className="text-muted-foreground"> · {t("skipped", { count: state.skipped })}</span>}
          </p>
          {state.budget_mode && (
            <p className="text-xs text-muted-foreground">
              {state.structure === "3x1x5"
                ? t("budgetMode.summarySplit", { campaigns: state.campaigns, total: state.total })
                : t("budgetMode.summary", { mode: t(`budgetMode.${state.budget_mode}.name`), adsets: state.adsets })}
            </p>
          )}
          {state.error && state.status !== "done" && <p className="text-destructive">{state.error}</p>}
          {state.status === "done" && <p className="text-muted-foreground">{t("paused")}</p>}
          {state.video_totals && (
            <p className="text-xs text-muted-foreground">
              {t("videoTotals", { ...state.video_totals, currency: account.currency ?? "" })}
            </p>
          )}
          {state.active_ads > 0 && <p className="font-medium text-amber-600">{t("active", { count: state.active_ads })}</p>}
          {(state.rejections ?? []).length > 0 && (
            <div className="flex flex-col gap-2 rounded-lg border border-destructive/40 bg-destructive/5 p-3">
              <p className="flex items-center gap-2 font-medium text-destructive">
                <ShieldAlert className="size-4" aria-hidden />
                {t("rejected", { count: state.rejections!.length })}
              </p>
              <ul className="flex flex-col gap-2 text-xs">
                {state.rejections!.map((r) => (
                  <li key={r.id}>
                    <span className="font-medium">{r.name}</span>
                    <span className="text-muted-foreground"> · {t(`reviewStatus.${r.status === "WITH_ISSUES" ? "WITH_ISSUES" : "DISAPPROVED"}`)}</span>
                    {r.reasons.map((reason) => (
                      <p key={reason.policy} className="text-muted-foreground">
                        <span className="font-medium text-foreground">{reason.policy}:</span> {reason.detail}
                      </p>
                    ))}
                  </li>
                ))}
              </ul>
              <p className="text-xs text-muted-foreground">{t("rejectedHint")}</p>
            </div>
          )}
          {state.campaign_id && (state.status === "done" || state.status === "partial") && (
            <div className="flex flex-wrap items-end gap-3 rounded-lg border p-3">
              {state.start_time && (
                <p className="w-full text-xs">
                  {t("start.current", { date: new Date(state.start_time).toLocaleString() })}
                </p>
              )}
              {state.structure === "3x1x5" && state.campaigns > 0 ? (
                <>
                  {fitBudgets(newBudgets, state.campaigns, "").map((value, i) => (
                    <div key={i} className="flex flex-col gap-1">
                      <Label htmlFor={`meta-edit-budget-${i}`} className="text-xs">
                        {t("perCampaign.campaign", { n: i + 1 })}
                      </Label>
                      <Input
                        id={`meta-edit-budget-${i}`}
                        type="number"
                        min={1}
                        max={1000}
                        step="0.01"
                        className="w-28"
                        placeholder={state.campaign_budgets?.[i] != null ? String(state.campaign_budgets[i]) : ""}
                        value={value}
                        onChange={(e) => {
                          const next = fitBudgets(newBudgets, state.campaigns, "");
                          next[i] = e.target.value;
                          setNewBudgets(next);
                        }}
                      />
                    </div>
                  ))}
                  <ConfirmButton
                    size="sm"
                    label={t("applyBudget")}
                    confirmLabel={t("applyBudgetConfirm")}
                    disabled={!newBudgets.some((b) => Number(b) > 0)}
                    onConfirm={() =>
                      void run(async () => {
                        // Lo que no se tocó conserva su presupuesto actual.
                        const current = state.campaign_budgets ?? [];
                        const amounts = fitBudgets(newBudgets, state.campaigns, "").map((b, i) =>
                          Number(b) > 0 ? Number(b) : (current[i] ?? 0),
                        );
                        if (amounts.some((a) => !(a > 0))) throw new Error(t("perCampaign.missing"));
                        await api.adsMetaEdit(batchId, { campaign_budgets: amounts });
                        setNewBudgets([]);
                      })
                    }
                  />
                </>
              ) : (
              <>
              <div className="flex flex-col gap-1">
                <Label htmlFor="meta-new-budget">{t("editBudget", { currency: account.currency ?? "" })}</Label>
                <Input
                  id="meta-new-budget"
                  type="number"
                  min={1}
                  max={1000}
                  step="0.01"
                  className="w-32"
                  placeholder={state.daily_budget != null ? String(state.daily_budget) : ""}
                  value={newBudget}
                  onChange={(e) => setNewBudget(e.target.value)}
                />
              </div>
              <ConfirmButton
                size="sm"
                label={t("applyBudget")}
                confirmLabel={t("applyBudgetConfirm")}
                disabled={!(Number(newBudget) > 0) || Number(newBudget) === state.daily_budget}
                onConfirm={() => void run(async () => {
                  await api.adsMetaEdit(batchId, { daily_budget: Number(newBudget) });
                  setNewBudget("");
                })}
              />
              </>
              )}
              <div className="flex w-full flex-wrap items-end gap-3">
                <div className="flex flex-col gap-1">
                  <Label htmlFor="meta-new-start">{t("start.edit")}</Label>
                  <Input
                    id="meta-new-start"
                    type="datetime-local"
                    value={newStart}
                    onChange={(e) => setNewStart(e.target.value)}
                  />
                </div>
                <ConfirmButton
                  size="sm"
                  label={t("start.apply")}
                  confirmLabel={t("start.applyConfirm")}
                  disabled={!fromLocalInput(newStart) || new Date(fromLocalInput(newStart)!).getTime() <= now}
                  onConfirm={() =>
                    void run(async () => {
                      await api.adsMetaEdit(batchId, { start_time: fromLocalInput(newStart)! });
                      setNewStart("");
                    })
                  }
                />
              </div>
              <ConfirmButton
                size="sm"
                icon={<Pause aria-hidden />}
                label={t("pauseAll")}
                confirmLabel={t("pauseAllConfirm")}
                onConfirm={() => void run(() => api.adsMetaEdit(batchId, { pause: true }))}
              />
              <p className="w-full text-xs text-muted-foreground">
                {state.paused_at
                  ? t("pausedAt", { date: new Date(state.paused_at).toLocaleString() })
                  : t("editHint")}
              </p>
            </div>
          )}
          <div className="flex flex-wrap items-center gap-3">
            <Button
              variant="outline"
              size="sm"
              disabled={publishing || !state.campaign_id}
              onClick={() => void run(() => api.adsMetaSync(batchId))}
            >
              <RefreshCw aria-hidden />
              {t("sync")}
            </Button>
            {state.status === "done" && !again && (
              <Button variant="ghost" size="sm" onClick={() => setAgain(true)}>
                <Rocket aria-hidden />
                {t("newCampaign")}
              </Button>
            )}
            {state.synced_at && (
              <span className="text-xs text-muted-foreground">
                {t("syncedAt", { date: new Date(state.synced_at).toLocaleString() })}
              </span>
            )}
          </div>
        </div>
      )}

      {(!published || again || state?.status === "partial" || state?.status === "error") && (
        <div className="flex flex-col gap-3">
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="flex flex-col gap-1 sm:col-span-2">
              <Label htmlFor="meta-link">{t("link")}</Label>
              <Input
                id="meta-link"
                type="url"
                inputMode="url"
                placeholder="https://"
                value={form.link}
                onChange={(e) => setForm({ ...form, link: e.target.value })}
              />
              <p className="text-xs text-muted-foreground">{t("linkHint")}</p>
            </div>
            <div className="flex flex-col gap-1">
              <Label htmlFor="meta-objective">{t("objective")}</Label>
              <select
                id="meta-objective"
                value={form.objective}
                onChange={(e) => setForm({ ...form, objective: e.target.value })}
                className={SELECT_CLASS}
              >
                <option value="traffic">{t("traffic")}</option>
                {account.sales_available && <option value="sales">{t("sales")}</option>}
              </select>
            </div>
            {perCampaign ? (
              <fieldset className="flex flex-col gap-2 sm:col-span-2">
                <legend className="text-sm font-medium">{t("perCampaign.label", { currency: account.currency ?? "" })}</legend>
                <div className="grid gap-2 sm:grid-cols-3">
                  {campaignBudgets.map((value, i) => (
                    <div key={i} className="flex flex-col gap-1">
                      <Label htmlFor={`meta-budget-${i}`} className="text-xs text-muted-foreground">
                        {t("perCampaign.campaign", { n: i + 1 })}
                      </Label>
                      <Input
                        id={`meta-budget-${i}`}
                        type="number"
                        min={1}
                        max={1000}
                        step="0.5"
                        value={value}
                        onChange={(e) => {
                          const next = [...campaignBudgets];
                          next[i] = e.target.value;
                          setForm({ ...form, budgets: next });
                        }}
                      />
                    </div>
                  ))}
                </div>
                <p className="text-xs text-muted-foreground">
                  {t("perCampaign.total", {
                    total: campaignBudgets.reduce((sum, b) => sum + (Number(b) || 0), 0),
                    currency: account.currency ?? "",
                  })}
                </p>
              </fieldset>
            ) : (
              <div className="flex flex-col gap-1">
                <Label htmlFor="meta-budget">{t("budget", { currency: account.currency ?? "" })}</Label>
                <Input
                  id="meta-budget"
                  type="number"
                  min={1}
                  step="0.5"
                  value={form.budget}
                  onChange={(e) => setForm({ ...form, budget: e.target.value })}
                />
                <p className="text-xs text-muted-foreground">{t(`budgetHint.${form.mode}`)}</p>
              </div>
            )}
            <div className="flex flex-col gap-1">
              <Label htmlFor="meta-start">{t("start.label")}</Label>
              <Input
                id="meta-start"
                type="datetime-local"
                value={form.start}
                onChange={(e) => setForm({ ...form, start: e.target.value })}
              />
              <p className={`text-xs ${startOk ? "text-muted-foreground" : "text-destructive"}`}>
                {startOk ? t("start.hint") : t("start.past")}
              </p>
            </div>
            <div className="flex flex-col gap-1">
              <Label htmlFor="meta-cta">{t("cta.label")}</Label>
              <select
                id="meta-cta"
                value={form.cta}
                onChange={(e) => setForm({ ...form, cta: e.target.value as CampaignCta })}
                className={SELECT_CLASS}
              >
                {CAMPAIGN_CTAS.map((c) => (
                  <option key={c} value={c}>
                    {t(`cta.${c}`)}
                  </option>
                ))}
              </select>
              <p className="text-xs text-muted-foreground">{t("cta.hint")}</p>
            </div>
            <div className="flex flex-col gap-2 sm:col-span-2">
              <span className="text-sm font-medium">{t("budgetMode.label")}</span>
              <div role="radiogroup" aria-label={t("budgetMode.label")} className="grid gap-2 sm:grid-cols-2">
                {BUDGET_MODES.map((mode) => {
                  const selected = form.mode === mode;
                  return (
                    <button
                      key={mode}
                      type="button"
                      role="radio"
                      aria-checked={selected}
                      onClick={() => setForm({ ...form, mode })}
                      className={`flex flex-col gap-1 rounded-lg border p-3 text-left text-sm transition-colors focus-visible:ring-2 focus-visible:ring-ring ${
                        selected ? "border-primary ring-2 ring-primary" : "hover:border-foreground/40"
                      }`}
                    >
                      <span className="flex flex-wrap items-center gap-2 font-medium">
                        {t(`budgetMode.${mode}.name`)}
                        {mode === "cbo" && (
                          <span className="rounded-full bg-primary px-2 py-0.5 text-[11px] font-semibold text-primary-foreground">
                            {t("budgetMode.recommended")}
                          </span>
                        )}
                      </span>
                      <span className="text-xs text-muted-foreground">{t(`budgetMode.${mode}.hint`)}</span>
                    </button>
                  );
                })}
              </div>
            </div>
            <div className="flex flex-col gap-1 sm:col-span-2">
              <Label htmlFor="meta-countries">{t("countries")}</Label>
              <Input
                id="meta-countries"
                value={form.countries}
                onChange={(e) => setForm({ ...form, countries: e.target.value })}
              />
              <p className="text-xs text-muted-foreground">{t("countriesHint")}</p>
            </div>
          </div>
          {error && <ErrorBox message={error} />}
          {conflict && (
            <div role="alert" className="flex flex-col gap-3 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-sm">
              <p>{conflict.length ? t("conflict.text", { changed: conflict.join(", ") }) : t("conflict.verify")}</p>
              <div className="flex flex-wrap items-center gap-3">
                <ConfirmButton
                  size="sm"
                  label={t("conflict.newCampaign")}
                  confirmLabel={t("confirm")}
                  onConfirm={() => void publish(true)}
                  icon={<Rocket aria-hidden />}
                />
                <span className="text-xs text-muted-foreground">{t("conflict.hint")}</span>
              </div>
            </div>
          )}
          <div className="flex flex-col gap-1">
            <div>
              <ConfirmButton
                label={again ? t("newCampaign") : state?.status === "partial" || state?.status === "error" ? t("retry") : t("publish")}
                confirmLabel={t("confirm")}
                onConfirm={() => void publish(again)}
                disabled={!valid || publishing}
                icon={<Rocket aria-hidden />}
              />
            </div>
            {!valid && <p className="text-xs text-amber-600">{t("missing", { fields: missing.join(", ") })}</p>}
          </div>
        </div>
      )}
      {published && error && <ErrorBox message={error} />}
    </section>
    </>
  );
}

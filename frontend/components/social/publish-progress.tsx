"use client";

import { CheckCircle2, CircleDashed, ExternalLink, Loader2, XCircle } from "lucide-react";
import { useTranslations } from "next-intl";
import { networkStates, overallPercent, type PublishProgress, type SocialPostRow } from "@/lib/social";

const ICONS = { done: CheckCircle2, failed: XCircle, running: Loader2, waiting: CircleDashed } as const;
const TONES = { done: "text-success", failed: "text-destructive", running: "text-brand", waiting: "text-muted-foreground" } as const;

/** Mientras se publica: porcentaje total, la etapa en curso y cómo va cada red. */
export function PublishProgressPanel({ post, progress }: { post: SocialPostRow; progress: PublishProgress | null }) {
  const t = useTranslations("social.progress");
  const tn = useTranslations("social.networks");
  const percent = overallPercent(post, progress);
  const step = progress?.step;
  const reel = post.kind === "reel";
  const stepText = !step
    ? t("starting")
    : step === "upload"
      ? reel
        ? t("steps.uploadVideo")
        : t("steps.upload", { done: Math.min((progress?.done ?? 0) + 1, progress?.total ?? 1), total: progress?.total ?? 1 })
      : t(`steps.${step}`);
  return (
    <section className="flex flex-col gap-3 rounded-xl border border-primary/30 bg-primary/5 p-3" aria-live="polite">
      <div className="flex items-baseline justify-between gap-3">
        <p className="text-sm font-semibold">{t("title")}</p>
        <span className="font-heading text-2xl font-semibold tabular-nums">{percent}%</span>
      </div>
      <div
        className="h-2.5 w-full overflow-hidden rounded-full bg-muted"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
        aria-label={t("title")}
      >
        <div className="h-full rounded-full bg-primary transition-[width] duration-700 ease-out" style={{ width: `${percent}%` }} />
      </div>
      <p className="text-xs text-muted-foreground">
        {progress?.network ? `${tn(progress.network)}: ` : ""}
        {stepText}
      </p>
      <ul className="flex flex-col gap-1.5 text-sm">
        {networkStates(post, progress).map(({ network, state, percent: p }) => {
          const Icon = ICONS[state];
          return (
            <li key={network} className="flex items-center gap-2">
              <Icon className={`size-4 shrink-0 ${TONES[state]} ${state === "running" ? "animate-spin" : ""}`} aria-hidden />
              <span className="font-medium">{tn(network)}</span>
              <span className="text-xs text-muted-foreground">
                {state === "running" ? t("networkRunning", { percent: p }) : t(`state.${state}`)}
              </span>
            </li>
          );
        })}
      </ul>
      <p className="text-xs text-muted-foreground">{reel ? t("hintReel") : t("hint")}</p>
    </section>
  );
}

/** Al terminar: qué se publicó en cada red (cuántas imágenes o el reel, con su enlace) y, si algo
 *  falló, en qué etapa y por qué. */
export function PublishSummary({ post }: { post: SocialPostRow }) {
  const t = useTranslations("social.progress");
  const tn = useTranslations("social.networks");
  const tk = useTranslations("social.kinds");
  const rows = networkStates(post, null).filter((r) => r.state === "done" || r.state === "failed");
  if (!rows.length) return null;
  const allOk = rows.every((r) => r.state === "done");
  return (
    <section
      className={`flex flex-col gap-2 rounded-xl border p-3 ${allOk ? "border-success/40 bg-success/5" : "border-destructive/40 bg-destructive/5"}`}
    >
      <p className="flex items-center gap-2 text-sm font-semibold">
        {allOk ? <CheckCircle2 className="size-4 text-success" aria-hidden /> : <XCircle className="size-4 text-destructive" aria-hidden />}
        {allOk ? t("doneAll") : rows.some((r) => r.state === "done") ? t("donePartial") : t("doneNone")}
      </p>
      <ul className="flex flex-col gap-2 text-sm">
        {rows.map(({ network, state }) => {
          const entry = post.published[network] ?? {};
          if (state === "done") {
            const what =
              post.kind === "reel"
                ? t("whatReel")
                : post.kind === "carousel"
                  ? t("whatCarousel", { count: entry.items ?? 0 })
                  : t("whatImage");
            return (
              <li key={network} className="flex flex-col gap-0.5">
                <span className="flex flex-wrap items-center gap-x-2">
                  <CheckCircle2 className="size-4 text-success" aria-hidden />
                  <span className="font-medium">{tn(network)}</span>
                  <span className="text-muted-foreground">{what}</span>
                </span>
                <span className="flex flex-wrap items-center gap-x-3 pl-6 text-xs text-muted-foreground">
                  {entry.at && <span>{t("at", { when: new Date(entry.at).toLocaleString() })}</span>}
                  {entry.permalink && (
                    <a href={entry.permalink} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 font-medium text-foreground underline">
                      {t("open", { network: tn(network) })}
                      <ExternalLink className="size-3" aria-hidden />
                    </a>
                  )}
                </span>
              </li>
            );
          }
          return (
            <li key={network} className="flex flex-col gap-0.5">
              <span className="flex flex-wrap items-center gap-x-2">
                <XCircle className="size-4 text-destructive" aria-hidden />
                <span className="font-medium">{tn(network)}</span>
                <span className="text-destructive">
                  {t("failedAt", { step: t(`stepNames.${entry.step ?? "connect"}`), kind: tk(post.kind) })}
                </span>
              </span>
              {entry.error && <span className="pl-6 text-xs break-words text-muted-foreground">{entry.error}</span>}
            </li>
          );
        })}
      </ul>
      {!allOk && <p className="text-xs text-muted-foreground">{t("retryHint")}</p>}
    </section>
  );
}

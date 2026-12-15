"use client";

import { CheckCircle2, Clapperboard, Image as ImageIcon, RefreshCw, Upload } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import type { BudgetMode, MetaPlan, MetaPlanItem } from "@/lib/ads";
import { api } from "@/lib/api";

/**
 * Qué va a Meta antes de subir. En CBO (3-1-5): las 3 campañas con sus anuncios (cada mensaje de
 * imagen con sus formatos juntos, o un video), las piezas de reserva y las que no se suben. En ABO:
 * lo que se sube, lo que ya está y lo que no. Es el mismo reparto que aplica el backend al publicar.
 */
export function MetaUploadPlan({
  batchId,
  urls,
  refreshKey,
  mode,
  onPlan,
}: {
  batchId: string;
  urls: Record<string, string>;
  refreshKey: string;
  mode: BudgetMode;
  /** Avisa el plan cargado (el formulario pide un presupuesto por campaña). */
  onPlan?: (plan: MetaPlan | null) => void;
}) {
  const t = useTranslations("ads.metaPlan");
  const [plan, setPlan] = useState<MetaPlan | null>(null);
  const [nonce, setNonce] = useState(0);

  useEffect(() => {
    onPlan?.(plan);
  }, [plan, onPlan]);

  useEffect(() => {
    let alive = true;
    api.adsMetaPlan(batchId, mode).then(
      (p) => alive && setPlan(p),
      () => alive && setPlan(null),
    );
    return () => {
      alive = false;
    };
  }, [batchId, refreshKey, nonce, mode]);

  if (!plan) return null;
  const split = plan.structure === "split";
  const active = plan.items.filter((i) => i.action !== "skipped");
  const images = active.filter((i) => i.kind === "image").length;
  const videos = active.filter((i) => i.kind === "video").length;
  const reserve = plan.items.filter((i) => i.reason === "reserve");
  const skipped = plan.items.filter((i) => i.action === "skipped" && i.reason !== "reserve");
  const missing = Math.max(plan.target - active.length, 0);

  return (
    <section className="flex flex-col gap-3 rounded-xl border p-4" aria-label={t("title")}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="flex items-center gap-2 font-semibold">
            <Upload className="size-4" aria-hidden />
            {t("title")}
          </h3>
          <p className="text-sm text-muted-foreground">
            {active.length === 0
              ? t("nothing")
              : split
                ? t("summarySplit", { campaigns: plan.campaigns, ads: active.length, images, videos })
                : t("summary", { images, videos, angles: plan.angles.length })}
          </p>
          {split && missing > 0 && active.length > 0 && <p className="text-sm text-amber-600">{t("missing", { count: missing, target: plan.target })}</p>}
          {split && videos === 0 && active.length > 0 && <p className="text-sm text-amber-600">{t("noVideos")}</p>}
        </div>
        <button
          type="button"
          onClick={() => setNonce((n) => n + 1)}
          className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline"
        >
          <RefreshCw className="size-3" aria-hidden />
          {t("refresh")}
        </button>
      </div>

      {split ? (
        Array.from({ length: plan.campaigns }, (_, i) => i + 1).map((n) => {
          const list = plan.items.filter((i) => i.campaign === n);
          const done = list.length > 0 && list.every((i) => i.action === "uploaded");
          return (
            <Group
              key={n}
              title={t("campaign", { n, count: list.length })}
              badge={done ? t("groups.uploaded") : undefined}
              items={list}
              urls={urls}
              open
            />
          );
        })
      ) : (
        <>
          <Group title={t("groups.upload")} items={plan.items.filter((i) => i.action === "upload")} urls={urls} open />
          <Group title={t("groups.uploaded")} items={plan.items.filter((i) => i.action === "uploaded")} urls={urls} />
        </>
      )}
      {split && <Group title={t("groups.reserve")} hint={t("reserveHint")} items={reserve} urls={urls} />}
      <Group title={t("groups.skipped")} items={skipped} urls={urls} />
    </section>
  );
}

function Group({
  title,
  hint,
  badge,
  items,
  urls,
  open = false,
}: {
  title: string;
  hint?: string;
  badge?: string;
  items: MetaPlanItem[];
  urls: Record<string, string>;
  open?: boolean;
}) {
  const t = useTranslations("ads.metaPlan");
  const tan = useTranslations("ads.angleNames");
  if (!items.length) return null;
  return (
    <details open={open} className="rounded-lg border">
      <summary className="flex cursor-pointer items-center justify-between gap-2 px-3 py-2 text-sm font-semibold">
        <span className="flex items-center gap-2">
          {title}
          {badge && (
            <span className="flex items-center gap-1 text-xs font-normal text-primary">
              <CheckCircle2 className="size-3.5" aria-hidden />
              {badge}
            </span>
          )}
        </span>
        <span className="rounded-full bg-muted px-2 text-xs">{items.length}</span>
      </summary>
      {hint && <p className="px-3 pb-2 text-xs text-muted-foreground">{hint}</p>}
      <ul className="grid gap-2 px-3 pb-3 sm:grid-cols-2">
        {items.map((item) => {
          const thumb = item.thumb_id ? urls[item.thumb_id] : undefined;
          return (
            <li key={item.id} className="flex min-w-0 items-center gap-3 rounded-lg bg-muted/40 p-2">
              {thumb ? (
                // eslint-disable-next-line @next/next/no-img-element -- miniatura firmada de Supabase Storage
                <img src={thumb} alt="" className="size-12 shrink-0 rounded object-cover" loading="lazy" />
              ) : (
                <span className="grid size-12 shrink-0 place-items-center rounded bg-muted" aria-hidden>
                  {item.kind === "video" ? <Clapperboard className="size-5" /> : <ImageIcon className="size-5" />}
                </span>
              )}
              <span className="flex min-w-0 flex-col text-xs">
                <span className="font-medium">
                  {t(`kind.${item.kind}`)} · {item.angle ? tan(item.angle) : ""}
                </span>
                <span className="text-muted-foreground">
                  {item.ratios.map((r) => r.replace("x", ":")).join(" + ")}
                  {item.ads > 1 && ` · ${t("ads", { count: item.ads })}`}
                </span>
                <span className="truncate text-muted-foreground">{item.name}</span>
                {item.action === "uploaded" && <span className="text-primary">{t("groups.uploaded")}</span>}
                {item.reason && item.reason !== "reserve" && <span className="text-amber-600">{t(`reasons.${item.reason}`)}</span>}
              </span>
            </li>
          );
        })}
      </ul>
    </details>
  );
}

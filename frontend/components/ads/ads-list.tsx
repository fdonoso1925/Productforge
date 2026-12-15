"use client";

import { BarChart3, Images, Megaphone, Plus, SearchX, Trophy } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { EmptyState } from "@/components/ui/empty-state";
import { StatusBadge } from "@/components/ui/status-badge";
import { Input } from "@/components/ui/input";
import { ImagesStatus } from "./images-status";
import { ErrorBox, Loading } from "@/components/wizard/step-nav";
import { Link } from "@/i18n/navigation";
import type { BatchRow } from "@/lib/ads";
import { normalizeSearch } from "@/lib/ads";
import { createClient } from "@/lib/supabase/client";
import { buttonVariants } from "@/components/ui/button";
import { SiteLink } from "@/components/campaigns/site-link";

type Row = Pick<BatchRow, "id" | "niche" | "market" | "status" | "brief" | "ratios" | "picks" | "created_at" | "meta">;

export function AdsList() {
  const t = useTranslations("ads");
  const tc = useTranslations("common");
  const tm = useTranslations("markets");
  const [rows, setRows] = useState<Row[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [market, setMarket] = useState("");
  const [status, setStatus] = useState("");

  useEffect(() => {
    let alive = true;
    // Lectura directa con RLS: solo se ven los lotes propios.
    void createClient()
      .from("ad_batches")
      .select("id, niche, market, status, brief, ratios, picks, created_at, meta")
      .order("created_at", { ascending: false })
      .limit(100)
      .then(({ data, error: failure }) => {
        if (!alive) return;
        if (failure) setError(failure.message);
        else setRows((data ?? []) as Row[]);
      });
    return () => {
      alive = false;
    };
  }, []);

  const needle = normalizeSearch(q);
  const shown = rows?.filter(
    (b) =>
      (!market || b.market === market) &&
      (!status || b.status === status) &&
      (!needle || normalizeSearch(`${b.brief.product_name} ${b.niche}`).includes(needle)),
  );

  return (
    <main className="mx-auto flex w-full max-w-6xl flex-1 flex-col gap-6 px-5 py-7 md:px-10 md:py-10">
      <header className="flex flex-col gap-4 md:flex-row md:items-end md:justify-between">
        <div>
          <h1 className="text-[28px] leading-tight font-semibold md:text-[32px]">{t("list.title")}</h1>
          <p className="text-sm text-muted-foreground">{t("list.hint")}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link
            href="/results?tab=profit"
            className={buttonVariants({ variant: "ghost" })}
          >
            <BarChart3 className="size-4" aria-hidden />
            {t("list.dashboard")}
          </Link>
          <Link
            href="/results?tab=learning"
            className={buttonVariants({ variant: "ghost" })}
          >
            <Trophy className="size-4" aria-hidden />
            {t("list.insights")}
          </Link>
          <Link
            href="/ads/new"
            className={buttonVariants()}
          >
            <Plus className="size-4" aria-hidden />
            {t("list.new")}
          </Link>
        </div>
      </header>
      <ImagesStatus />
      <div className="glass grid grid-cols-1 gap-3 rounded-2xl p-3 sm:grid-cols-3">
        <Input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("list.search")} aria-label={t("list.search")} />
        <select
          value={market}
          onChange={(e) => setMarket(e.target.value)}
          className="h-11 w-full min-w-0 cursor-pointer rounded-xl border border-input bg-background/40 px-3 text-sm font-medium transition-colors hover:border-primary/40"
          aria-label={t("list.market")}
        >
          <option value="">{t("list.allMarkets")}</option>
          <option value="es-LATAM">{tm("es-LATAM")}</option>
          <option value="pt-BR">{tm("pt-BR")}</option>
        </select>
        <select
          value={status}
          onChange={(e) => setStatus(e.target.value)}
          className="h-11 w-full min-w-0 cursor-pointer rounded-xl border border-input bg-background/40 px-3 text-sm font-medium transition-colors hover:border-primary/40"
          aria-label={t("list.status")}
        >
          <option value="">{t("list.allStatuses")}</option>
          {["planning", "review", "rendering", "ready", "error"].map((s) => (
            <option key={s} value={s}>
              {t(`status.${s}`)}
            </option>
          ))}
        </select>
      </div>
      {error && <ErrorBox message={error} />}
      {!rows && !error && <Loading text={tc("loading")} />}
      {rows && rows.length === 0 && (
        <EmptyState
          icon={Megaphone}
          title={t("list.empty")}
          action={
            <Link href="/ads/new" className={buttonVariants()}>
              <Plus aria-hidden />
              {t("list.new")}
            </Link>
          }
        />
      )}
      {rows && rows.length > 0 && shown?.length === 0 && (
        <EmptyState icon={SearchX} title={t("list.noMatches")} />
      )}
      <ul className="grid grid-cols-1 gap-3 md:grid-cols-2">
        {shown?.map((b) => (
          <li key={b.id}>
            <Link
              href={`/ads/${b.id}`}
              className="glass group flex h-full min-w-0 items-start gap-4 rounded-2xl p-4 transition-[border-color,transform] duration-200 hover:-translate-y-0.5 hover:border-primary/45"
            >
              <span className="grid size-11 shrink-0 place-items-center rounded-xl bg-primary/12 text-brand" aria-hidden>
                <Images className="size-5" />
              </span>
              <span className="flex min-w-0 flex-1 flex-col gap-1.5">
                <span className="flex items-start justify-between gap-2">
                  <span className="line-clamp-2 font-heading font-semibold group-hover:text-brand">{b.brief.product_name}</span>
                  <StatusBadge status={b.status}>{t(`status.${b.status}`)}</StatusBadge>
                </span>
                <span className="truncate text-xs text-muted-foreground">
                  {tm(b.market)} · {b.niche} · {new Date(b.created_at).toLocaleDateString()}
                </span>
                <span className="text-xs text-muted-foreground">
                  {t("list.drafts", { count: b.picks.reduce((n, p) => n + p.count, 0) })} · {b.ratios.length} {t("list.formats")}
                </span>
                {b.meta?.link_url && <SiteLink url={b.meta.link_url} title={t("list.site")} asLink={false} />}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </main>
  );
}

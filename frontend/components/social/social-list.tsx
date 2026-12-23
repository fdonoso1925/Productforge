"use client";

import { Plus, Share2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { buttonVariants } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { StatusBadge } from "@/components/ui/status-badge";
import { ErrorBox, Loading } from "@/components/wizard/step-nav";
import { Link } from "@/i18n/navigation";
import { KINDS, type SocialSetRow } from "@/lib/social";
import { createClient } from "@/lib/supabase/client";
import { SocialStatusCard } from "./social-status";

type Row = Pick<SocialSetRow, "id" | "title" | "market" | "status" | "counts" | "created_at">;

/** Conjuntos de publicaciones (uno por cada vez que se pidieron publicaciones de un producto). */
export function SocialList() {
  const t = useTranslations("social");
  const tc = useTranslations("common");
  const tm = useTranslations("markets");
  const [rows, setRows] = useState<Row[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    // Lectura directa con RLS: solo se ven los conjuntos propios.
    void createClient()
      .from("social_sets")
      .select("id, title, market, status, counts, created_at")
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

  const summary = (counts: Row["counts"]) =>
    KINDS.filter((k) => counts?.[k])
      .map((k) => t(`kindsCount.${k}`, { count: counts[k] }))
      .join(" · ");

  return (
    <main className="mx-auto flex w-full max-w-6xl flex-1 flex-col gap-6 px-5 py-7 md:px-10 md:py-10">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-[28px] leading-tight font-semibold md:text-[32px]">{t("list.title")}</h1>
          <p className="text-sm text-muted-foreground">{t("list.hint")}</p>
        </div>
        <Link href="/social/new" className={buttonVariants()}>
          <Plus className="size-4" aria-hidden />
          {t("list.new")}
        </Link>
      </header>
      <div className="flex flex-col gap-2">
        <SocialStatusCard market="pt-BR" />
        <SocialStatusCard market="es-LATAM" />
      </div>
      {error && <ErrorBox message={error} />}
      {!rows && !error && <Loading text={tc("loading")} />}
      {rows && rows.length === 0 && (
        <EmptyState
          icon={Share2}
          title={t("list.empty")}
          action={
            <Link href="/social/new" className={buttonVariants()}>
              <Plus aria-hidden />
              {t("list.new")}
            </Link>
          }
        />
      )}
      <ul className="grid grid-cols-1 gap-3 md:grid-cols-2">
        {rows?.map((r) => (
          <li key={r.id}>
            <Link
              href={`/social/${r.id}`}
              className="glass group block h-full rounded-2xl transition-[border-color,transform] duration-200 hover:-translate-y-0.5 hover:border-primary/45"
            >
              <div className="flex flex-wrap items-center justify-between gap-3 p-4">
                <span className="flex min-w-0 items-center gap-3">
                  <span className="grid size-11 shrink-0 place-items-center rounded-xl bg-primary/12 text-brand" aria-hidden>
                    <Share2 className="size-5" />
                  </span>
                  <span className="flex min-w-0 flex-col">
                    <span className="truncate font-semibold">{r.title}</span>
                    <span className="text-xs text-muted-foreground">
                      {tm(r.market)} · {new Date(r.created_at).toLocaleDateString()} · {summary(r.counts)}
                    </span>
                  </span>
                </span>
                <StatusBadge status={r.status}>{t(`setStatus.${r.status}`)}</StatusBadge>
              </div>
            </Link>
          </li>
        ))}
      </ul>
    </main>
  );
}

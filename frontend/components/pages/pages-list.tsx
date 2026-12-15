"use client";

import { FileText, Plus } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { EmptyState } from "@/components/ui/empty-state";
import { StatusBadge } from "@/components/ui/status-badge";
import { ErrorBox, Loading } from "@/components/wizard/step-nav";
import { Link } from "@/i18n/navigation";
import type { PageRow } from "@/lib/pages";
import { createClient } from "@/lib/supabase/client";
import { buttonVariants } from "@/components/ui/button";

type Row = Pick<PageRow, "id" | "title" | "market" | "status" | "similarity" | "reference" | "created_at">;

export function PagesList() {
  const t = useTranslations("pages");
  const tc = useTranslations("common");
  const tm = useTranslations("markets");
  const [rows, setRows] = useState<Row[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    // Lectura directa con RLS: solo se ven las páginas propias.
    void createClient()
      .from("sales_pages")
      .select("id, title, market, status, similarity, reference, created_at")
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

  return (
    <main className="mx-auto flex w-full max-w-6xl flex-1 flex-col gap-6 px-5 py-7 md:px-10 md:py-10">
      <header className="flex items-center justify-between gap-4">
        <div>
          <h1 className="text-[28px] leading-tight font-semibold md:text-[32px]">{t("list.title")}</h1>
          <p className="text-sm text-muted-foreground">{t("list.hint")}</p>
        </div>
        <Link
          href="/pages/new"
          className={buttonVariants()}
        >
          <Plus className="size-4" aria-hidden />
          {t("list.new")}
        </Link>
      </header>
      {error && <ErrorBox message={error} />}
      {!rows && !error && <Loading text={tc("loading")} />}
      {rows && rows.length === 0 && (
        <EmptyState
          icon={FileText}
          title={t("list.empty")}
          action={
            <Link href="/pages/new" className={buttonVariants()}>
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
              href={`/pages/${r.id}`}
              className="glass group block h-full rounded-2xl transition-[border-color,transform] duration-200 hover:-translate-y-0.5 hover:border-primary/45"
            >
              <div>
                <div className="flex flex-wrap items-center justify-between gap-3 p-4">
                  <span className="flex min-w-0 items-center gap-3">
                    <span className="grid size-11 shrink-0 place-items-center rounded-xl bg-primary/12 text-brand" aria-hidden>
                      <FileText className="size-5" />
                    </span>
                    <span className="flex min-w-0 flex-col">
                      <span className="truncate font-semibold">{r.title}</span>
                      <span className="text-xs text-muted-foreground">
                        {tm(r.market)} · {new Date(r.created_at).toLocaleDateString()}
                        {r.reference ? ` · ${t("list.modeled")}` : ""}
                      </span>
                    </span>
                  </span>
                  <span className="flex items-center gap-2">
                    {r.similarity && r.similarity.level !== "ok" && (
                      <Badge variant={r.similarity.level === "block" ? "destructive" : "warning"}>
                        {t(`similarity.${r.similarity.level}`)}
                      </Badge>
                    )}
                    <StatusBadge status={r.status}>{t(`status.${r.status}`)}</StatusBadge>
                  </span>
                </div>
              </div>
            </Link>
          </li>
        ))}
      </ul>
    </main>
  );
}

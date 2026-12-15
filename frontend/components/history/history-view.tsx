"use client";

import { Menu } from "@base-ui/react/menu";
import {
  ExternalLink,
  FileText,
  GitBranch,
  LayoutGrid,
  Megaphone,
  MoreVertical,
  PackagePlus,
  Plus,
  Rows3,
  Search,
  SearchX,
  X,
} from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { ErrorBox } from "@/components/wizard/step-nav";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge } from "@/components/ui/status-badge";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Link } from "@/i18n/navigation";
import { dateRange, EMPTY_FILTERS, type HistoryFilters, hasFilters, sanitizeSearch } from "@/lib/filters";
import { CardImagesProvider, ProductCover } from "@/components/library/product-cover";
import { FORMAT_ICONS } from "@/lib/formats";
import { canAdvertise } from "@/lib/library";
import { createClient } from "@/lib/supabase/client";
import { FORMATS, type HistoryRow } from "@/lib/types";
import { useTemplateNames } from "@/lib/template-names";

const PAGE_SIZE = 20;
const COLUMNS = "id, title, niche, market, main_format, template_id, status, parent_product_id, created_at";
const DEBOUNCE_MS = 250;

type Result = { key: string } & ({ rows: HistoryRow[]; count: number } | { error: string });

// Lectura directa a Supabase: RLS garantiza que solo aparecen los paquetes del usuario.
async function query(filters: HistoryFilters, limit: number) {
  let request = createClient()
    .from("products")
    .select(COLUMNS, { count: "exact" })
    .order("created_at", { ascending: false })
    .range(0, limit - 1);
  if (filters.market) request = request.eq("market", filters.market);
  if (filters.format) request = request.eq("main_format", filters.format);
  if (filters.niche) request = request.eq("niche", filters.niche);
  const { gte, lt } = dateRange(filters.from, filters.to);
  if (gte) request = request.gte("created_at", gte);
  if (lt) request = request.lt("created_at", lt);
  const q = sanitizeSearch(filters.q);
  if (q) request = request.or(`title.ilike.%${q}%,niche.ilike.%${q}%`);
  const { data, count, error } = await request;
  if (error) throw new Error(error.message);
  return { rows: (data ?? []) as HistoryRow[], count: count ?? 0 };
}

export function HistoryView({ initialQuery = "" }: { initialQuery?: string }) {
  const t = useTranslations("history");
  const tf = useTranslations("formats");
  const tm = useTranslations("markets");
  const [filters, setFilters] = useState<HistoryFilters>(() => ({ ...EMPTY_FILTERS, q: initialQuery }));
  const [view, setView] = useState<"grid" | "table">("grid");
  const [attempt, setAttempt] = useState(0);
  const [limit, setLimit] = useState(PAGE_SIZE);
  const [result, setResult] = useState<Result | null>(null);
  const [niches, setNiches] = useState<string[]>([]);

  const set = (patch: Partial<HistoryFilters>) => {
    setFilters((f) => ({ ...f, ...patch }));
    setLimit(PAGE_SIZE);
  };

  // Nichos disponibles para el filtro (los que el usuario realmente usó).
  useEffect(() => {
    createClient()
      .from("products")
      .select("niche")
      .limit(500)
      .then(({ data }) => setNiches([...new Set((data ?? []).map((r) => r.niche as string))].sort()));
  }, []);

  // El resultado lleva la clave de la consulta que lo produjo: si no coincide con la actual,
  // la pantalla está cargando (sin setState sincrónico dentro del efecto).
  const key = JSON.stringify([filters, limit, attempt]);
  useEffect(() => {
    let alive = true;
    const timer = setTimeout(() => {
      query(filters, limit).then(
        (r) => alive && setResult({ key, ...r }),
        (e) => alive && setResult({ key, error: e instanceof Error ? e.message : String(e) }),
      );
    }, DEBOUNCE_MS);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `key` ya resume filters y limit
  }, [key]);

  const loading = result?.key !== key;
  const ready = result && "rows" in result ? result : null;
  const active = [filters.niche, filters.market, filters.format, filters.from, filters.to].filter(Boolean).length;

  return (
    <main className="mx-auto flex w-full min-w-0 max-w-6xl flex-1 flex-col gap-6 px-5 py-7 md:px-10 md:py-10">
      <header className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-[28px] leading-tight font-semibold md:text-[32px]">{t("title")}</h1>
          <p className="mt-1 text-[15px] text-muted-foreground">{t("subtitle")}</p>
        </div>
        <Link href="/new" className={buttonVariants({ className: "shrink-0" })}>
          <Plus aria-hidden />
          {t("emptyNew")}
        </Link>
      </header>

      <section aria-label={t("search")} className="glass flex flex-col gap-3 rounded-2xl p-3 md:p-4">
        <div className="flex gap-2">
          <div className="relative min-w-0 flex-1">
            <Search className="pointer-events-none absolute top-1/2 left-3.5 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
            <Input
              type="search"
              maxLength={80}
              aria-label={t("search")}
              placeholder={t("searchPlaceholder")}
              value={filters.q}
              onChange={(e) => set({ q: e.target.value })}
              className="pl-10"
            />
          </div>
          <div role="group" aria-label={t("view")} className="flex shrink-0 rounded-xl border bg-muted/50 p-1">
            {(["grid", "table"] as const).map((mode) => {
              const Icon = mode === "grid" ? LayoutGrid : Rows3;
              return (
                <button
                  key={mode}
                  type="button"
                  onClick={() => setView(mode)}
                  aria-pressed={view === mode}
                  aria-label={t(mode === "grid" ? "viewGrid" : "viewTable")}
                  title={t(mode === "grid" ? "viewGrid" : "viewTable")}
                  className={`grid size-9 place-items-center rounded-lg transition-colors duration-150 ${
                    view === mode ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground"
                  }`}
                >
                  <Icon className="size-4" aria-hidden />
                </button>
              );
            })}
          </div>
        </div>
        <div className="grid grid-cols-2 gap-2.5 md:grid-cols-5">
          <Field label={t("niche")}>
            <Select value={filters.niche} onChange={(niche) => set({ niche })} all={t("all")}>
              {niches.map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={t("market")}>
            <Select value={filters.market} onChange={(market) => set({ market: market as HistoryFilters["market"] })} all={t("all")}>
              <option value="pt-BR">{tm("pt-BR")}</option>
              <option value="es-LATAM">{tm("es-LATAM")}</option>
            </Select>
          </Field>
          <Field label={t("format")}>
            <Select value={filters.format} onChange={(format) => set({ format: format as HistoryFilters["format"] })} all={t("all")}>
              {FORMATS.map((f) => (
                <option key={f} value={f}>
                  {tf(`${f}.name`)}
                </option>
              ))}
            </Select>
          </Field>
          <Field label={t("from")}>
            <Input type="date" className="h-10" value={filters.from} max={filters.to || undefined} onChange={(e) => set({ from: e.target.value })} />
          </Field>
          <Field label={t("to")}>
            <Input type="date" className="h-10" value={filters.to} min={filters.from || undefined} onChange={(e) => set({ to: e.target.value })} />
          </Field>
        </div>
        {hasFilters(filters) && (
          <div className="flex items-center justify-between gap-2 text-sm text-muted-foreground">
            <span>{active > 0 ? t("activeFilters", { count: active }) : null}</span>
            <Button variant="ghost" size="sm" onClick={() => set(EMPTY_FILTERS)}>
              <X aria-hidden />
              {t("clear")}
            </Button>
          </div>
        )}
      </section>

      {result && "error" in result && result.error && <ErrorBox message={result.error} onRetry={() => setAttempt((n) => n + 1)} />}
      {loading && !ready && <ListSkeleton view={view} />}

      {ready && (
        <div className={`flex flex-col gap-3 transition-opacity duration-200 ${loading ? "opacity-60" : ""}`} aria-busy={loading}>
          <p className="text-sm text-muted-foreground" aria-live="polite">
            {t("results", { count: ready.count })}
          </p>
          {ready.rows.length === 0 ? (
            <EmptyState
              icon={hasFilters(filters) ? SearchX : PackagePlus}
              title={t("empty")}
              description={hasFilters(filters) ? t("emptyFiltered") : undefined}
              action={
                hasFilters(filters) ? (
                  <Button variant="outline" onClick={() => set(EMPTY_FILTERS)}>
                    {t("clear")}
                  </Button>
                ) : (
                  <Link href="/new" className={buttonVariants()}>
                    <Plus aria-hidden />
                    {t("emptyNew")}
                  </Link>
                )
              }
            />
          ) : (
            <CardImagesProvider ids={ready.rows.map((row) => row.id)}>
              {view === "grid" ? (
                <ul className="grid grid-cols-2 gap-3.5 md:grid-cols-3 md:gap-5 xl:grid-cols-4">
                  {ready.rows.map((row) => (
                    <ProductCard key={row.id} row={row} />
                  ))}
                </ul>
              ) : (
                <div className="glass overflow-hidden rounded-2xl">
                  <table className="w-full text-sm">
                    <thead className="hidden border-b bg-muted/40 text-left text-xs text-muted-foreground md:table-header-group">
                      <tr>
                        <th scope="col" className="px-4 py-2.5 font-medium">{t("colProduct")}</th>
                        <th scope="col" className="px-3 py-2.5 font-medium">{t("format")}</th>
                        <th scope="col" className="px-3 py-2.5 font-medium">{t("market")}</th>
                        <th scope="col" className="px-3 py-2.5 font-medium">{t("colStatus")}</th>
                        <th scope="col" className="px-3 py-2.5 font-medium">{t("colDate")}</th>
                        <th scope="col" className="w-12 px-3 py-2.5"><span className="sr-only">{t("actions")}</span></th>
                      </tr>
                    </thead>
                    <tbody className="divide-y">
                      {ready.rows.map((row) => (
                        <ProductRow key={row.id} row={row} />
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </CardImagesProvider>
          )}
          {ready.rows.length < ready.count && (
            <Button variant="outline" className="self-center" onClick={() => setLimit((n) => n + PAGE_SIZE)}>
              {t("loadMore")}
            </Button>
          )}
        </div>
      )}
    </main>
  );
}

function ListSkeleton({ view }: { view: "grid" | "table" }) {
  if (view === "table")
    return (
      <div className="flex flex-col gap-2" aria-hidden>
        {[0, 1, 2, 3, 4].map((i) => (
          <Skeleton key={i} className="h-16 rounded-xl" />
        ))}
      </div>
    );
  return (
    <div className="grid grid-cols-2 gap-3.5 md:grid-cols-3 md:gap-5 xl:grid-cols-4" aria-hidden>
      {[0, 1, 2, 3, 4, 5, 6, 7].map((i) => (
        <div key={i} className="flex flex-col gap-3 rounded-2xl border bg-card p-3">
          <Skeleton className="aspect-[3/4] w-full rounded-xl" />
          <Skeleton className="h-4 w-3/4" />
          <Skeleton className="h-3 w-1/2" />
        </div>
      ))}
    </div>
  );
}

function useRowInfo(row: HistoryRow) {
  const locale = useLocale();
  return {
    title: row.title ?? row.niche,
    date: new Intl.DateTimeFormat(locale === "pt" ? "pt-BR" : "es", { dateStyle: "medium" }).format(new Date(row.created_at)),
    Icon: FORMAT_ICONS[row.main_format],
  };
}

/** Menú de 3 puntos: abrir, crear anuncios y página de ventas (solo navegación, nada destructivo). */
function RowMenu({ row }: { row: HistoryRow }) {
  const t = useTranslations("history");
  const item = "flex cursor-pointer items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm outline-none data-highlighted:bg-muted [&_svg]:size-4 [&_svg]:text-muted-foreground";
  return (
    <Menu.Root>
      <Menu.Trigger
        aria-label={t("actionsFor", { name: row.title ?? row.niche })}
        className="grid size-8 place-items-center rounded-lg text-muted-foreground transition-colors hover:bg-muted hover:text-foreground data-popup-open:bg-muted"
      >
        <MoreVertical className="size-4" aria-hidden />
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Positioner align="end" sideOffset={6} className="z-[60]">
          <Menu.Popup className="w-52 origin-[var(--transform-origin)] rounded-xl border bg-popover p-1.5 text-popover-foreground shadow-pop outline-none transition-[scale,opacity] duration-150 data-ending-style:scale-95 data-ending-style:opacity-0 data-starting-style:scale-95 data-starting-style:opacity-0">
            <Menu.LinkItem render={<Link href={`/products/${row.id}`} />} className={item}>
              <ExternalLink aria-hidden />
              {t("open")}
            </Menu.LinkItem>
            {canAdvertise(row.status) && (
              <>
                <Menu.LinkItem render={<Link href={`/ads/new?product=${row.id}`} />} className={item}>
                  <Megaphone aria-hidden />
                  {t("createAds")}
                </Menu.LinkItem>
                <Menu.LinkItem render={<Link href={`/pages/new?product=${row.id}`} />} className={item}>
                  <FileText aria-hidden />
                  {t("createPage")}
                </Menu.LinkItem>
              </>
            )}
          </Menu.Popup>
        </Menu.Positioner>
      </Menu.Portal>
    </Menu.Root>
  );
}

function ProductCard({ row }: { row: HistoryRow }) {
  const t = useTranslations("history");
  const tf = useTranslations("formats");
  const tm = useTranslations("markets");
  const { title, date } = useRowInfo(row);
  return (
    <li className="glass group relative flex flex-col gap-3 rounded-2xl p-2.5 transition-[border-color,transform,box-shadow] duration-200 hover:-translate-y-0.5 hover:border-primary/45 hover:shadow-pop md:p-3">
      <Link href={`/products/${row.id}`} aria-label={title} className="block overflow-hidden rounded-xl">
        <ProductCover seed={row.id} title={title} className="transition-transform duration-500 group-hover:scale-[1.03]" />
      </Link>
      <div className="absolute top-4 right-4 rounded-lg bg-popover/90 backdrop-blur md:top-5 md:right-5">
        <RowMenu row={row} />
      </div>
      <div className="flex flex-col gap-1.5 px-1">
        <div className="flex flex-wrap items-center gap-1.5">
          <StatusBadge status={row.status}>{t(`status.${row.status}`)}</StatusBadge>
          {row.parent_product_id && (
            <Badge variant="neutral">
              <GitBranch aria-hidden />
              {t("derived")}
            </Badge>
          )}
        </div>
        <Link href={`/products/${row.id}`} className="line-clamp-2 font-heading text-[15px] leading-snug font-semibold hover:text-brand">
          {title}
        </Link>
        <p className="truncate text-xs text-muted-foreground">
          {tf(`${row.main_format}.name`)} · {tm(row.market)} · {date}
        </p>
      </div>
    </li>
  );
}

function ProductRow({ row }: { row: HistoryRow }) {
  const templateName = useTemplateNames();
  const t = useTranslations("history");
  const tf = useTranslations("formats");
  const tm = useTranslations("markets");
  const { title, date, Icon } = useRowInfo(row);
  return (
    <tr className="transition-colors hover:bg-muted/40">
      <td className="px-3 py-2.5 md:px-4">
        <Link href={`/products/${row.id}`} className="flex min-w-0 items-center gap-3">
          <ProductCover seed={row.id} title={title} size="sm" className="w-10 shrink-0 rounded-md p-0 [&>span]:hidden" />
          <span className="flex min-w-0 flex-col gap-0.5">
            <span className="line-clamp-1 font-semibold hover:text-brand">{title}</span>
            <span className="flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
              <span className="truncate">{row.niche}</span>
              <span className="hidden sm:inline">· {templateName(row.template_id)}</span>
              {row.parent_product_id && (
                <span className="flex items-center gap-1">
                  <GitBranch className="size-3" aria-hidden />
                  {t("derived")}
                </span>
              )}
            </span>
            <span className="flex flex-wrap items-center gap-1.5 pt-1 md:hidden">
              <StatusBadge status={row.status}>{t(`status.${row.status}`)}</StatusBadge>
              <span className="text-xs text-muted-foreground">{date}</span>
            </span>
          </span>
        </Link>
      </td>
      <td className="hidden px-3 py-2.5 md:table-cell">
        <span className="flex items-center gap-1.5 text-muted-foreground">
          <Icon className="size-3.5" aria-hidden />
          {tf(`${row.main_format}.name`)}
        </span>
      </td>
      <td className="hidden px-3 py-2.5 text-muted-foreground md:table-cell">{tm(row.market)}</td>
      <td className="hidden px-3 py-2.5 md:table-cell">
        <StatusBadge status={row.status}>{t(`status.${row.status}`)}</StatusBadge>
      </td>
      <td className="hidden px-3 py-2.5 whitespace-nowrap text-muted-foreground md:table-cell">{date}</td>
      <td className="px-3 py-2.5 text-right">
        <RowMenu row={row} />
      </td>
    </tr>
  );
}

function Field({ label, className, children }: { label: string; className?: string; children: React.ReactNode }) {
  return (
    <div className={`flex min-w-0 flex-col gap-1.5 ${className ?? ""}`}>
      <Label className="text-xs font-medium text-muted-foreground">{label}</Label>
      {children}
    </div>
  );
}

function Select({
  value,
  onChange,
  all,
  children,
}: {
  value: string;
  onChange: (value: string) => void;
  all: string;
  children: React.ReactNode;
}) {
  return (
    <select
      className="h-10 w-full min-w-0 cursor-pointer rounded-xl border border-input bg-background/40 px-3 text-sm font-medium transition-colors hover:border-primary/40 focus-visible:border-ring"
      value={value}
      onChange={(e) => onChange(e.target.value)}
    >
      <option value="">{all}</option>
      {children}
    </select>
  );
}

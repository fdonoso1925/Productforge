import { canAdvertise, itemProgress, libraryPage, readPages } from "@/lib/library";
import { ArrowRight, DollarSign, FileText, Megaphone, Package, PackagePlus, Plus, ShoppingBag, Sparkles } from "lucide-react";
import { getFormatter, getTranslations, setRequestLocale } from "next-intl/server";
import { CardImagesProvider, ProductCover } from "@/components/library/product-cover";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Progress } from "@/components/ui/progress";
import { StatusBadge } from "@/components/ui/status-badge";
import { Link } from "@/i18n/navigation";
import { createClient } from "@/lib/supabase/server";
import { PAID } from "@/lib/hotmart";
import type { HistoryRow } from "@/lib/types";
import { BackendStatus } from "./backend-status";

type RecentRow = Pick<HistoryRow, "id" | "title" | "niche" | "market" | "main_format" | "status" | "created_at">;
const STATUSES = ["ready", "outline_ready", "generating", "error", "draft"] as const;
const MARKETS = ["es-LATAM", "pt-BR"] as const;
type Chip = { key: string; label: string; n: number; href: string; active: boolean };

export default async function HomePage({ params, searchParams }: PageProps<"/[locale]">) {
  const { locale } = await params;
  setRequestLocale(locale);
  const tw = await getTranslations("workflow");
  const { f, m, page: requested } = await searchParams;
  const t = await getTranslations("home");
  const ts = await getTranslations("shell");
  const th = await getTranslations("history");
  const tf = await getTranslations("formats");
  const tm = await getTranslations("markets");
  const format = await getFormatter();
  const supabase = await createClient();
  const { data } = await supabase.auth.getClaims();
  const email = String(data?.claims?.email ?? "");
  // Saludo con nombre y apellido: «francisco.donoso.herrera@…» → «Francisco Donoso».
  const words = (email.split("@")[0] || email).split(/[._\-+\d]+/).filter(Boolean).slice(0, 2);
  const name = (words.length ? words : [email]).map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(" ");

  // Lecturas directas con RLS: solo se cuentan y suman cosas del propio usuario.
  const [all, batches, sales] = await Promise.all([
    readPages<RecentRow>((start, end) => supabase.from("products")
      .select("id, title, niche, market, main_format, status, created_at", { count: "exact" })
      .order("created_at", { ascending: false }).order("id").range(start, end)),
    supabase.from("ad_batches").select("id", { count: "exact", head: true }),
    readPages<{ net_usd: number | null }>((start, end) => supabase.from("hotmart_sales")
      .select("net_usd", { count: "exact" }).in("status", [...PAID])
      .order("id").range(start, end)),
  ]);
  if (!all) return <main className="p-8" role="alert">{tw("failed")}</main>;
  const purchases = sales?.length;
  const revenue = sales?.every((r) => typeof r.net_usd === "number")
    ? sales.reduce((sum, r) => sum + (r.net_usd ?? 0), 0) : undefined;
  const number = (n: number) => format.number(n, { maximumFractionDigits: 0 });

  // Dos filtros que se combinan: idioma (mercado) y estado. Cada chip conserva el otro filtro.
  const market = MARKETS.find((x) => x === m);
  const filter = STATUSES.find((s) => s === f);
  const href = (status?: string, mk?: string, page = 1) => {
    const q = new URLSearchParams();
    if (page > 1) q.set("page", String(page));
    if (mk) q.set("m", mk);
    if (status) q.set("f", status);
    return q.size ? `/?${q}` : "/";
  };
  const inMarket = market ? all.filter((r) => r.market === market) : all;
  const filtered = filter ? inMarket.filter((r) => r.status === filter) : inMarket;
  const { page, pages, rows } = libraryPage(filtered, requested);
  const counts = Object.fromEntries(STATUSES.map((s) => [s, inMarket.filter((r) => r.status === s).length]));
  const marketChips: Chip[] = [
    { key: "all", label: t("allLanguages"), n: all.length, href: href(filter), active: !market },
    ...MARKETS.map((mk) => ({
      key: mk,
      label: tm(mk),
      n: all.filter((r) => r.market === mk).length,
      href: href(filter, mk),
      active: market === mk,
    })),
  ];
  const chips: Chip[] = [
    { key: "all", label: t("filterAll"), n: inMarket.length, href: href(undefined, market), active: !filter },
    ...STATUSES.filter((s) => counts[s] > 0 || filter === s).map((s) => ({
      key: s,
      label: th(`status.${s}`),
      n: counts[s],
      href: href(s, market),
      active: filter === s,
    })),
  ];
  // «Continuar»: lo último que quedó a medias (sin generar, generando o con errores); si no, lo último.
  const pending = all.find((r) => r.status !== "ready") ?? all[0];
  const job = pending?.status === "generating"
    ? await supabase.from("jobs").select("progress").eq("product_id", pending.id)
      .neq("kind", "upload").order("created_at", { ascending: false }).limit(1).maybeSingle()
    : null;
  const progress = itemProgress(job?.data?.progress);
  const metrics = [
    {
      label: t("revenue"),
      icon: DollarSign,
      value: revenue !== undefined ? format.number(revenue, { style: "currency", currency: "USD" }) : "—",
    },
    { label: t("products"), icon: Package, value: number(all.length) },
    { label: t("ads"), icon: Megaphone, value: batches.count === null ? "—" : number(batches.count) },
    { label: t("purchases"), icon: ShoppingBag, value: purchases !== undefined ? number(purchases) : "—" },
  ];
  const create = [
    { href: "/new", icon: PackagePlus, title: ts("createPackage"), hint: ts("createPackageHint") },
    { href: "/pages/new", icon: FileText, title: ts("createPage"), hint: ts("createPageHint") },
    { href: "/ads/new", icon: Megaphone, title: ts("createAds"), hint: ts("createAdsHint") },
  ];

  return (
    <CardImagesProvider ids={[...new Set([...(pending ? [pending.id] : []), ...rows.map((r) => r.id)])]}>
    <main className="mx-auto flex w-full min-w-0 max-w-6xl flex-1 flex-col gap-10 px-5 py-7 md:px-10 md:py-10">
      <section className="flex flex-col gap-5 md:flex-row md:items-end md:justify-between">
        <div className="min-w-0">
          <p className="flex items-center gap-1.5 text-sm font-medium text-brand">
            <Sparkles className="size-4" aria-hidden />
            {t("library", { count: all.length })}
          </p>
          <h1 className="mt-2 text-[28px] leading-tight font-semibold break-words md:text-[32px]">
            {t("greeting", { name })}
          </h1>
          <p className="mt-1.5 max-w-xl text-[15px] leading-relaxed text-muted-foreground">{t("tagline")}</p>
        </div>
        <Link href="/new" className={buttonVariants({ size: "lg", className: "shrink-0" })}>
          <Plus aria-hidden />
          {ts("newProduct")}
        </Link>
      </section>

      <section aria-label={t("metrics")}>
        <dl className="grid grid-cols-2 gap-3 md:grid-cols-4 md:gap-4">
          {metrics.map((m) => (
            <div key={m.label} className="glass flex items-start gap-3 rounded-2xl p-4 md:p-5">
              <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-primary/12 text-brand" aria-hidden>
                <m.icon className="size-5" />
              </span>
              <div className="flex min-w-0 flex-col">
                <dd className="order-1 truncate font-heading text-xl font-semibold tabular-nums md:text-2xl">{m.value}</dd>
                <dt className="order-2 text-[13px] leading-snug text-muted-foreground">{m.label}</dt>
              </div>
            </div>
          ))}
        </dl>
      </section>

      <section aria-labelledby="create-new" className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,400px)]">
        <div className="flex flex-col gap-3">
          <h2 id="create-new" className="text-lg font-semibold">{t("createNew")}</h2>
          <ul className="grid gap-3 sm:grid-cols-3">
            {create.map((c) => (
              <li key={c.href}>
                <Link
                  href={c.href}
                  className="group glass flex h-full flex-col gap-3 rounded-2xl p-4 transition-[border-color,transform] duration-200 hover:-translate-y-0.5 hover:border-primary/50"
                >
                  <span className="grid size-10 place-items-center rounded-xl bg-gradient-primary text-white shadow-glow" aria-hidden>
                    <c.icon className="size-5" />
                  </span>
                  <span className="flex flex-col gap-1">
                    <span className="flex items-center gap-1 font-semibold">
                      {c.title}
                      <ArrowRight className="size-3.5 -translate-x-1 opacity-0 transition-all duration-200 group-hover:translate-x-0 group-hover:opacity-100" aria-hidden />
                    </span>
                    <span className="text-[13px] leading-snug text-muted-foreground">{c.hint}</span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </div>

        {pending && (
          <div className="flex flex-col gap-3">
            <h2 className="text-lg font-semibold">{t("continueTitle")}</h2>
            <div className="glass flex flex-1 gap-4 rounded-2xl p-4">
              <ProductCover seed={pending.id} title={pending.title ?? pending.niche} size="sm" className="w-20 shrink-0 md:w-24" />
              <div className="flex min-w-0 flex-1 flex-col justify-center gap-2">
                <StatusBadge status={pending.status}>{th(`status.${pending.status}`)}</StatusBadge>
                <p className="line-clamp-2 font-heading font-semibold">{pending.title ?? pending.niche}</p>
                <p className="truncate text-[13px] text-muted-foreground">
                  {tf(`${pending.main_format}.name`)} · {tm(pending.market)}
                </p>
                {progress && (
                  <div className="flex flex-col gap-1.5 text-xs text-muted-foreground">
                    {tw("pieces", { done: progress.done, total: progress.total })}
                    <Progress value={progress.percent} className="gap-0" />
                  </div>
                )}
                <Link href={`/products/${pending.id}`} className={buttonVariants({ variant: "outline", size: "sm", className: "self-start" })}>
                  {pending.status === "error" ? tw("review") : pending.status === "generating"
                    ? tw("track") : pending.status === "ready" ? tw("open") : t("continueCta")}
                  <ArrowRight aria-hidden />
                </Link>
              </div>
            </div>
          </div>
        )}
      </section>

      {(!sales || batches.error) && <p role="alert" className="text-sm text-destructive">{tw("failed")}</p>}
      <section aria-labelledby="shelf" className="flex flex-col gap-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 id="shelf" className="text-lg font-semibold">{t("title")}</h2>
          <Link href="/history" className="text-sm font-semibold text-brand hover:underline">
            {t("history")}
          </Link>
        </div>
        <div className="flex flex-col gap-2.5 md:flex-row md:items-center md:justify-between">
        {[
          { label: t("filterLanguage"), list: marketChips },
          { label: t("filters"), list: chips },
        ].map((group) => (
        <nav key={group.label} aria-label={group.label} className="-mx-5 flex gap-1.5 overflow-x-auto px-5 pb-1 md:mx-0 md:flex-wrap md:px-0 md:pb-0">
          {group.list.map((c) => (
            <Link
              key={c.key}
              href={c.href}
              aria-current={c.active ? "true" : undefined}
              className={`flex h-8 shrink-0 items-center gap-1.5 rounded-full border px-3 text-[13px] font-medium transition-colors duration-150 ${
                c.active
                  ? "border-primary/50 bg-primary/15 text-foreground"
                  : "border-border bg-card text-muted-foreground hover:border-primary/40 hover:text-foreground"
              }`}
            >
              {c.label}
              <span className={`rounded-full px-1.5 text-[11px] tabular-nums ${c.active ? "bg-primary/25 text-brand" : "bg-muted"}`}>
                {c.n}
              </span>
            </Link>
          ))}
        </nav>
        ))}
        </div>

        {rows.length === 0 ? (
          all.length === 0 ? (
            <EmptyState
              icon={PackagePlus}
              title={t("empty")}
              description={t("emptyHint")}
              action={
                <Link href="/new" className={buttonVariants()}>
                  <Plus aria-hidden />
                  {ts("newProduct")}
                </Link>
              }
            />
          ) : (
            <EmptyState icon={Package} title={t("noResults")} description={t("noResultsHint")} />
          )
        ) : (
          <ul className="grid grid-cols-2 gap-3.5 md:grid-cols-3 md:gap-5 xl:grid-cols-4">
            {rows.map((row) => (
              <li
                key={row.id}
                className="glass group relative flex flex-col gap-3 rounded-2xl p-2.5 transition-[border-color,transform,box-shadow] duration-200 hover:-translate-y-0.5 hover:border-primary/45 hover:shadow-pop md:p-3"
              >
                <Link href={`/products/${row.id}`} aria-label={row.title ?? row.niche} className="block overflow-hidden rounded-xl">
                  <ProductCover seed={row.id} title={row.title ?? row.niche} className="transition-transform duration-500 group-hover:scale-[1.03]" />
                </Link>
                <div className="flex flex-col gap-1.5 px-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <StatusBadge status={row.status}>{th(`status.${row.status}`)}</StatusBadge>
                    <Badge variant="neutral" className="max-w-full truncate">
                      {tf(`${row.main_format}.name`)}
                    </Badge>
                  </div>
                  <p className="line-clamp-2 font-heading text-[15px] leading-snug font-semibold">{row.title ?? row.niche}</p>
                  <p className="truncate text-xs text-muted-foreground">
                    {tm(row.market)} · {format.dateTime(new Date(row.created_at), { dateStyle: "medium" })}
                  </p>
                </div>
                <div className="mt-auto flex gap-2">
                  <Link href={`/products/${row.id}`} className={buttonVariants({ variant: "secondary", size: "sm", className: "flex-1" })}>
                    {t("view")}
                  </Link>
                  {canAdvertise(row.status) && <Link
                    href={`/ads/new?product=${row.id}`}
                    aria-label={t("createAds")}
                    title={t("createAds")}
                    className={buttonVariants({ variant: "outline", size: "icon-sm" })}
                  >
                    <Megaphone aria-hidden />
                  </Link>}
                </div>
              </li>
            ))}
          </ul>
        )}
        {pages > 1 && (
          <nav className="flex flex-wrap items-center justify-center gap-4 text-sm">
            {page > 1 && <Link className={buttonVariants({ variant: "outline", size: "sm" })} href={href(filter, market, page - 1)}>{tw("previous")}</Link>}
            <span className="text-muted-foreground">{tw("page", { page, pages })}</span>
            {page < pages && <Link className={buttonVariants({ variant: "outline", size: "sm" })} href={href(filter, market, page + 1)}>{tw("following")}</Link>}
          </nav>
        )}
      </section>

      <BackendStatus
        labels={{
          checking: t("backendChecking"),
          ok: t("backendOk"),
          error: t.raw("backendError") as string,
        }}
      />
    </main>
    </CardImagesProvider>
  );
}

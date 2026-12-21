"use client";

import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  Circle,
  Download,
  ExternalLink,
  Eye,
  FileArchive,
  Languages,
  Loader2,
  Palette,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  WandSparkles,
  XCircle,
} from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useCallback, useEffect, useState } from "react";
import { ErrorBox } from "@/components/wizard/step-nav";
import { Badge } from "@/components/ui/badge";
import { StatusBadge as StateBadge } from "@/components/ui/status-badge";
import { Skeleton } from "@/components/ui/skeleton";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { ApiError, type PieceReviewRecord, api } from "@/lib/api";
import { FORMAT_ICONS } from "@/lib/formats";
import { createClient } from "@/lib/supabase/client";
import type { FileRow, ItemRow, JobRow, ProductRow } from "@/lib/types";
import { AdsOffer } from "./ads-offer";
import { PageOffer } from "./page-offer";
import { CommercialCard } from "./commercial-card";
import { ConfirmButton } from "./confirm-button";
import { DriveStatus } from "./drive-status";
import { DetailHero } from "@/components/library/detail-hero";
import { DuplicatePanel, otherMarket } from "./duplicate-panel";
import { BumpsHotmartPanel } from "./bumps-hotmart-panel";
import { CheckoutBannerPanel } from "./checkout-banner-panel";
import { HotmartImagePanel } from "./hotmart-image-panel";
import { MockupsPanel } from "./mockups-panel";
import { RemodelPanel } from "./remodel-panel";
import { VersionsCard } from "./versions-card";
import { useTemplateNames } from "@/lib/template-names";
import { TabBar } from "@/components/ui/tab-bar";

const POLL_MS = 2500;

type Data = { product: ProductRow; items: ItemRow[]; files: FileRow[]; job: JobRow | null };

type ProductTab = "files" | "sell" | "versions";

export function ProductView({
  productId,
  offerAds = false,
  offerPage = false,
}: {
  productId: string;
  offerAds?: boolean;
  offerPage?: boolean;
}) {
  const t = useTranslations("product");
  const ta = useTranslations("product.actions");
  const tc = useTranslations("common");
  const tm = useTranslations("markets");
  const td = useTranslations("detail");
  const tf = useTranslations("formats");
  const templateName = useTemplateNames();
  const th = useTranslations("history.status");
  const tr = useTranslations("roles");
  const locale = useLocale();
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [panel, setPanel] = useState<"remodel" | "duplicate" | null>(null);
  // Pestañas del paquete: lo primero que se ve son los archivos; si se llega desde el asistente
  // con la oferta de página o anuncios marcada, se abre «Vender».
  const [tab, setTab] = useState<ProductTab>(offerPage || offerAds ? "sell" : "files");
  const [actionError, setActionError] = useState<string | null>(null);
  // Sube al encolar un job (regenerar una pieza) para reanudar el polling.
  const [nonce, setNonce] = useState(0);
  // Imagen elegida para la tarjeta del producto (undefined = aún sin consultar; null = sin imagen).
  const [cardImage, setCardImage] = useState<string | null | undefined>(undefined);
  const [reviews, setReviews] = useState<Record<string, PieceReviewRecord>>({});

  useEffect(() => {
    let alive = true;
    api
      .productCardImages([productId])
      .then((r) => alive && setCardImage(r.urls[productId] ?? null))
      .catch(() => alive && setCardImage(null));
    return () => {
      alive = false;
    };
  }, [productId]);

  // Lecturas directas a Supabase: RLS garantiza que solo vemos lo nuestro.
  const fetchAll = useCallback(async (): Promise<Data | null> => {
    const supabase = createClient();
    const [product, items, files, jobs] = await Promise.all([
      supabase.from("products").select("*").eq("id", productId).single(),
      supabase.from("product_items").select("id, role, format, title, status, order").eq("product_id", productId),
      supabase.from("files").select("id, product_item_id, file_type, storage_path, size").eq("product_id", productId),
      supabase
        .from("jobs")
        .select("id, status, progress, error, created_at")
        .eq("product_id", productId)
        .neq("kind", "upload") // la copia a Drive no es una generación: no tapa los resultados
        .order("created_at", { ascending: false })
        .limit(1),
    ]);
    const failure = product.error ?? items.error ?? files.error ?? jobs.error;
    if (failure) throw new Error(failure.message);
    return {
      product: product.data as ProductRow,
      items: sortItems((items.data ?? []) as ItemRow[]),
      files: (files.data ?? []) as FileRow[],
      job: ((jobs.data ?? [])[0] as JobRow) ?? null,
    };
  }, [productId]);

  const readyKey = data?.product.status === "ready" ? `${data.product.id}|${data.product.updated_at ?? ""}` : null;
  useEffect(() => {
    if (!readyKey) return;
    let alive = true;
    api
      .pieceReviews(productId)
      .then((r) => alive && setReviews(r))
      .catch(() => undefined); // accesorio: sin revisiones, la pantalla sigue igual
    return () => {
      alive = false;
    };
  }, [productId, readyKey]);

  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    const tick = async () => {
      try {
        const next = await fetchAll();
        if (!alive || !next) return;
        setData(next);
        setError(null);
        const active = next.job && ["queued", "running"].includes(next.job.status);
        if (active || next.product.status === "generating") timer = setTimeout(tick, POLL_MS);
      } catch (e) {
        if (alive) {
          setError(e instanceof Error ? e.message : String(e));
          timer = setTimeout(tick, POLL_MS * 2);
        }
      }
    };
    void tick();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [fetchAll, nonce]);

  if (!data)
    return (
      <Shell>
        {error ? (
          <ErrorBox message={error} onRetry={() => setNonce((n) => n + 1)} />
        ) : (
          <div className="flex flex-col gap-6" aria-busy="true">
            <span role="status" className="sr-only">{tc("loading")}</span>
            <div className="flex gap-5">
              <Skeleton className="aspect-[3/4] w-28 rounded-xl" />
              <div className="flex flex-1 flex-col gap-3 pt-2">
                <Skeleton className="h-5 w-40" />
                <Skeleton className="h-8 w-3/4" />
                <Skeleton className="h-4 w-1/2" />
              </div>
            </div>
            <Skeleton className="h-11 w-80 max-w-full" />
            <div className="grid gap-3 md:grid-cols-2">
              {[0, 1, 2, 3].map((i) => (
                <Skeleton key={i} className="h-36 rounded-2xl" />
              ))}
            </div>
          </div>
        )}
      </Shell>
    );

  const { product, items, files, job } = data;
  const running = product.status === "generating" || (job && ["queued", "running"].includes(job.status));
  const zip = files.find((f) => f.file_type === "zip");
  const settled = !running && files.length > 0 && (product.status === "ready" || product.status === "error");
  // Paquete que nunca llegó a generarse (se quedó en «sin generar», o la generación cayó antes de
  // producir archivos): se puede retomar con el outline ya guardado, sin volver al asistente.
  const pending = items.filter((i) => i.status !== "ready").length;
  const resumeKind: "start" | "failed" | "partial" | null =
    running || !product.outline
      ? null
      : files.length === 0 && product.status === "outline_ready"
        ? "start"
        : files.length === 0 && product.status === "error"
          ? "failed"
          : product.status === "error" && pending > 0
            ? "partial"
            : null;

  const resume = async () => {
    setActionError(null);
    try {
      await api.generate(product.id);
      setNonce((n) => n + 1);
    } catch (e) {
      setActionError(e instanceof ApiError ? e.message : String(e));
    }
  };

  const regenerate = async (item: ItemRow) => {
    setActionError(null);
    try {
      await api.regenerateItem(product.id, item.id);
      setNonce((n) => n + 1);
    } catch (e) {
      setActionError(e instanceof ApiError ? e.message : String(e));
    }
  };

  // Cabecera de detalle: portada, qué incluye y las acciones principales (todo lo demás sigue debajo).
  const pieces = product.outline ? [product.outline.main, ...product.outline.order_bumps, ...product.outline.bonuses] : [];
  const formats = [...new Set(items.map((i) => tf(`${i.format}.name`)))];
  const heroTitle = product.title ?? product.niche;
  const hero = (
    <DetailHero
      backHref="/history"
      backLabel={td("backHistory")}
      cover={{ seed: product.id, title: heroTitle, label: tf(`${product.main_format}.name`), image: cardImage }}
      chips={
        <>
          <Badge variant="secondary">{tm(product.market)}</Badge>
          <StateBadge status={product.status}>{product.status === "ready" ? td("ready") : th(product.status)}</StateBadge>
          <span className="text-xs text-muted-foreground">{templateName(product.template_id)} · {product.niche}</span>
        </>
      }
      title={heroTitle}
      description={product.commercial?.short_description ?? product.outline?.main.promise}
      stats={[
        { value: String(items.length || pieces.length), label: td("pieces") },
        ...(formats.length ? [{ value: formats.slice(0, 3).join(" + "), label: td("formats") }] : []),
        {
          value: new Intl.DateTimeFormat(locale === "pt" ? "pt-BR" : "es", { dateStyle: "medium" }).format(new Date(product.updated_at)),
          label: td("updated"),
        },
      ]}
      includes={settled ? undefined : { title: td("includes"), items: (pieces.length ? pieces.map((p) => p.title) : items.map((i) => i.title)).slice(0, 8) }}
      actions={
        settled ? (
          <>
            {zip && <DownloadButton file={zip} label={t("downloadZip")} primary />}
            <Button
              variant={panel === "remodel" ? "secondary" : "outline"}
              onClick={() => {
                setPanel(panel === "remodel" ? null : "remodel");
                setTab("versions");
              }}
            >
              <Palette aria-hidden />
              {ta("remodel")}
            </Button>
            <Button
              variant={panel === "duplicate" ? "secondary" : "outline"}
              onClick={() => {
                setPanel(panel === "duplicate" ? null : "duplicate");
                setTab("versions");
              }}
            >
              <Languages aria-hidden />
              {ta("duplicate", { market: tm(otherMarket(product.market)) })}
            </Button>
          </>
        ) : undefined
      }
    />
  );

  return (
    <Shell hero={hero}>
      {running && job && <ProgressPanel job={job} items={items} />}
      {!running && job?.status === "error" && <ErrorBox message={t("failed", { error: job.error ?? "?" })} />}
      {!running && product.status === "error" && job?.status === "done" && (
        <p className="rounded-lg bg-warning/10 p-3 text-sm">{t("partial")}</p>
      )}
      {actionError && <ErrorBox message={actionError} />}

      {resumeKind && product.outline && (
        <ResumePanel outline={product.outline} kind={resumeKind} pending={pending} onResume={() => void resume()} />
      )}

      {settled ? (
        <>
          <TabBar
            id="product"
            label={td("tabsLabel")}
            active={tab}
            onChange={setTab}
            items={[
              { key: "files", label: td("tabs.files"), badge: String(items.length) },
              { key: "sell", label: td("tabs.sell") },
              { key: "versions", label: td("tabs.versions") },
            ]}
          />
          <div role="tabpanel" id="product-panel" aria-labelledby={`product-tab-${tab}`} className="flex flex-col gap-6">
            {tab === "files" && (
              <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_320px]">
                <div className="flex min-w-0 flex-col gap-6">
                  {(["main", "order_bump", "bonus"] as const).map((role) => {
                    const group = items.filter((i) => i.role === role);
                    if (!group.length) return null;
                    return (
                      <section key={role} className="flex flex-col gap-3" aria-label={tr(role)}>
                        <h2 className="flex items-center gap-2 text-sm font-semibold text-muted-foreground">
                          {tr(role)}
                          <span className="rounded-full bg-muted px-1.5 text-xs tabular-nums">{group.length}</span>
                        </h2>
                        {role === "main" ? (
                          <div className="grid gap-3">
                            {group.map((item) => (
                              <ItemFiles
                                key={item.id}
                                item={item}
                                featured
                                files={files.filter((f) => f.product_item_id === item.id)}
                                onRegenerate={() => regenerate(item)}
                                review={reviews[item.id]}
                              />
                            ))}
                          </div>
                        ) : (
                          <ItemTable
                            items={group}
                            files={files}
                            reviews={reviews}
                            onRegenerate={regenerate}
                          />
                        )}
                      </section>
                    );
                  })}
                  {product.commercial && (
                    <CommercialCard
                      sheet={product.commercial}
                      files={files.filter((f) => !f.product_item_id && f.file_type !== "zip")}
                    />
                  )}
                </div>
                <QualityPanel
                  items={items}
                  reviews={reviews}
                  onAdjust={() => {
                    setPanel("remodel");
                    setTab("versions");
                  }}
                  onVersions={() => setTab("versions")}
                />
              </div>
            )}
            {tab === "sell" && (
              <>
                {product.status === "ready" && <PageOffer productId={product.id} emphasis={offerPage} />}
                {product.status === "ready" && <AdsOffer productId={product.id} emphasis={offerAds} />}
                {product.outline && <HotmartImagePanel productId={product.id} cardImage={cardImage ?? null} onCardImage={setCardImage} />}
                {product.outline && <CheckoutBannerPanel productId={product.id} />}
                {product.outline && <BumpsHotmartPanel productId={product.id} />}
                {product.outline && <MockupsPanel productId={product.id} />}
              </>
            )}
            {tab === "versions" && (
              <>
                {panel === "remodel" && <RemodelPanel product={product} items={items} onClose={() => setPanel(null)} />}
                {panel === "duplicate" && <DuplicatePanel product={product} onClose={() => setPanel(null)} />}
                <VersionsCard
                  currentId={product.id}
                  rootId={product.root_product_id ?? product.id}
                  refreshKey={`${product.status}|${product.updated_at ?? ""}`}
                />
                <DriveStatus productId={product.id} refreshKey={`${product.status}|${product.updated_at ?? ""}`} />
              </>
            )}
          </div>
        </>
      ) : (
        <VersionsCard
          currentId={product.id}
          rootId={product.root_product_id ?? product.id}
          refreshKey={`${product.status}|${product.updated_at ?? ""}`}
        />
      )}
    </Shell>
  );
}

/** Un paquete con outline pero sin archivos: se retoma con un clic (usa IA, por eso pide confirmar). */
function ResumePanel({
  outline,
  kind,
  pending,
  onResume,
}: {
  outline: NonNullable<ProductRow["outline"]>;
  kind: "start" | "failed" | "partial";
  pending: number;
  onResume: () => void;
}) {
  const t = useTranslations("product.resume");
  const tf = useTranslations("formats");
  const pieces = [outline.main, ...outline.order_bumps, ...outline.bonuses];
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t(`title.${kind}`)}</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <p className="text-sm text-muted-foreground">{t(`hint.${kind}`, { count: pending })}</p>
        <ul className="flex flex-col gap-1 text-sm">
          {(kind === "partial" ? [] : pieces).map((p) => (
            <li key={`${p.role}-${p.title}`} className="flex flex-wrap gap-x-2">
              <span className="font-medium">{p.title}</span>
              <span className="text-muted-foreground">· {tf(`${p.format}.name`)}</span>
            </li>
          ))}
        </ul>
        <div>
          <ConfirmButton
            size="default"
            label={t(`action.${kind}`)}
            confirmLabel={t("confirm")}
            onConfirm={onResume}
            icon={<RefreshCw aria-hidden />}
          />
        </div>
      </CardContent>
    </Card>
  );
}

function Shell({ hero, children }: { hero?: React.ReactNode; children: React.ReactNode }) {
  return (
    <main className="mx-auto flex w-full min-w-0 max-w-6xl flex-1 flex-col gap-6 px-5 py-7 md:px-10 md:py-8">
      {hero}
      {children}
    </main>
  );
}

const STAGE_PROGRESS: Record<string, number> = { adapting: 0, items: 0, commercial: 5, zip: 10, done: 15 };

/**
 * Pantalla de generación: animación, barra con degradado, cada pieza se marca al terminar, tiempo
 * estimado (a partir de lo que ya tardaron las piezas listas) y el aviso de que se puede salir.
 */
function ProgressPanel({ job, items }: { job: JobRow; items: ItemRow[] }) {
  const t = useTranslations("product");
  const tg = useTranslations("product.generation");
  const p = job.progress ?? {};
  const stage = p.stage ?? "items";
  const total = p.total || items.length || 1;
  const done = p.done ?? 0;
  // Las piezas son ~85 % del trabajo; ficha comercial y ZIP, el resto.
  const value = Math.round((done / total) * 85 + (STAGE_PROGRESS[stage] ?? 0));
  // El reloj se lee en un intervalo, no durante el render.
  const [now, setNow] = useState<number | null>(null);
  useEffect(() => {
    const tick = () => setNow(Date.now());
    const first = setTimeout(tick, 0);
    const timer = setInterval(tick, 15_000);
    return () => {
      clearTimeout(first);
      clearInterval(timer);
    };
  }, []);
  const elapsed = now ? Math.max(0, now - new Date(job.created_at).getTime()) : 0;
  const minutesLeft = done > 0 && done < total ? Math.max(1, Math.round(((elapsed / done) * (total - done)) / 60_000)) : null;

  return (
    <section className="glass relative overflow-hidden rounded-2xl p-5 md:p-7" aria-live="polite">
      <div aria-hidden className="pointer-events-none absolute -top-24 -right-24 size-72 rounded-full bg-primary/20 blur-3xl" />
      <div className="relative flex flex-col gap-6 md:flex-row md:items-center">
        <div className="relative grid size-20 shrink-0 place-items-center" aria-hidden>
          <span className="animate-orbit absolute inset-0 rounded-full border-2 border-transparent border-t-primary border-r-[var(--info)]" />
          <span className="absolute inset-2 rounded-full bg-primary/10" />
          <span className="relative grid size-11 place-items-center rounded-xl bg-gradient-primary text-white shadow-glow">
            <Sparkles className="size-5" />
          </span>
        </div>
        <div className="flex min-w-0 flex-1 flex-col gap-3">
          <div>
            <h2 className="font-heading text-xl font-semibold">{t("generating")}</h2>
            <p className="text-sm text-muted-foreground">{t(`stages.${stage}`)}</p>
          </div>
          <div className="flex flex-col gap-1.5">
            <Progress value={value} className="gap-0" />
            <div className="flex justify-between text-xs text-muted-foreground">
              <span className="tabular-nums">{value}%</span>
              <span>{minutesLeft ? tg("eta", { minutes: minutesLeft }) : tg("etaUnknown")}</span>
            </div>
          </div>
        </div>
      </div>
      <ul className="relative mt-6 grid gap-2 sm:grid-cols-2">
        {items.map((item) => {
          const status = p.items?.[item.id] ?? item.status;
          const Icon = status === "ready" ? CheckCircle2 : status === "error" ? XCircle : status === "generating" ? Loader2 : Circle;
          return (
            <li
              key={item.id}
              className={`flex min-w-0 items-center gap-3 rounded-xl border px-3 py-2.5 text-sm transition-colors duration-300 ${
                status === "ready" ? "border-success/30 bg-success/8" : status === "generating" ? "border-primary/40 bg-primary/8" : "bg-card"
              }`}
            >
              <Icon
                aria-hidden
                className={`size-4 shrink-0 ${
                  status === "ready" ? "text-success" : status === "error" ? "text-destructive" : status === "generating" ? "animate-spin text-brand" : "text-muted-foreground"
                }`}
              />
              <ItemLabel item={item} />
              <span className="sr-only">{status}</span>
            </li>
          );
        })}
      </ul>
      <p className="relative mt-5 flex items-center gap-2 rounded-xl bg-muted/60 px-3.5 py-2.5 text-sm text-muted-foreground">
        <ShieldCheck className="size-4 shrink-0 text-success" aria-hidden />
        {tg("leave")}
      </p>
    </section>
  );
}

function ItemLabel({ item }: { item: ItemRow }) {
  const tr = useTranslations("roles");
  const Icon = FORMAT_ICONS[item.format];
  return (
    <span className="flex min-w-0 items-center gap-2">
      <Icon className="size-4 shrink-0 text-muted-foreground" aria-hidden />
      <span className="truncate">{item.title}</span>
      <span className="shrink-0 text-xs text-muted-foreground">· {tr(item.role)}</span>
    </span>
  );
}

function StatusBadge({ status }: { status: ItemRow["status"] }) {
  const t = useTranslations("product.itemStatus");
  return <StateBadge status={status}>{t(status)}</StateBadge>;
}

function ItemFiles({
  item,
  files,
  onRegenerate,
  review,
  featured = false,
}: {
  item: ItemRow;
  files: FileRow[];
  onRegenerate: () => void;
  review?: PieceReviewRecord;
  featured?: boolean;
}) {
  const ta = useTranslations("product.actions");
  const tf = useTranslations("formats");
  const Icon = FORMAT_ICONS[item.format];
  const pdf = files.find((f) => f.file_type === "pdf");
  return (
    <article className={`glass flex min-w-0 flex-col gap-4 rounded-2xl p-4 transition-colors duration-200 hover:border-primary/35 ${featured ? "md:p-5" : ""}`}>
      <div className="flex min-w-0 items-start gap-3.5">
        <span
          className={`grid shrink-0 place-items-center rounded-xl ${featured ? "size-12 bg-gradient-primary text-white shadow-glow" : "size-10 bg-primary/12 text-brand"}`}
          aria-hidden
        >
          <Icon className={featured ? "size-6" : "size-5"} />
        </span>
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <h3 className={`font-heading leading-snug font-semibold ${featured ? "text-lg" : "text-[15px]"}`}>{item.title}</h3>
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <span>{tf(`${item.format}.name`)}</span>
            {item.status !== "ready" && <StatusBadge status={item.status} />}
            {review && <ScoreChip review={review} />}
          </div>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {pdf && <PreviewButton file={pdf} title={item.title} />}
        <FileButtons files={files} />
        <span className="ml-auto">
          <ConfirmButton
            label={ta("regenerate")}
            confirmLabel={ta("regenerateConfirm")}
            onConfirm={onRegenerate}
            icon={<RefreshCw aria-hidden />}
          />
        </span>
      </div>
      {review && <ReviewNote review={review} />}
    </article>
  );
}

/**
 * Order bumps y bonus como tabla: una fila por pieza (nombre, formato, estado y nota) con sus
 * archivos y acciones a la derecha. Se arma según el ancho de la columna (container query), así
 * en pantallas angostas o junto al panel de calidad cada fila se apila en vez de apretarse.
 */
function ItemTable({
  items,
  files,
  reviews,
  onRegenerate,
}: {
  items: ItemRow[];
  files: FileRow[];
  reviews: Record<string, PieceReviewRecord>;
  onRegenerate: (item: ItemRow) => void;
}) {
  const t = useTranslations("product.table");
  const ta = useTranslations("product.actions");
  const tf = useTranslations("formats");
  const cols = "@2xl:grid-cols-[minmax(0,2fr)_minmax(0,0.7fr)_minmax(0,0.8fr)_minmax(0,1.6fr)]";
  return (
    <div className="glass @container rounded-2xl" role="table">
      <div
        role="row"
        className={`hidden gap-4 rounded-t-2xl border-b bg-muted/40 px-4 py-2.5 text-xs font-semibold tracking-wide text-muted-foreground uppercase @2xl:grid ${cols}`}
      >
        <span role="columnheader">{t("piece")}</span>
        <span role="columnheader">{t("format")}</span>
        <span role="columnheader">{t("status")}</span>
        <span role="columnheader" className="text-right">
          {t("files")}
        </span>
      </div>
      {items.map((item, index) => {
        const Icon = FORMAT_ICONS[item.format];
        const own = files.filter((f) => f.product_item_id === item.id);
        const pdf = own.find((f) => f.file_type === "pdf");
        const review = reviews[item.id];
        return (
          <div
            key={item.id}
            role="row"
            className={`grid grid-cols-1 gap-x-4 gap-y-3 px-4 py-3.5 transition-colors hover:bg-foreground/[0.03] @2xl:items-center ${cols} ${
              index > 0 ? "border-t" : ""
            }`}
          >
            <div role="cell" className="flex min-w-0 items-start gap-3">
              <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-primary/12 text-brand" aria-hidden>
                <Icon className="size-4" />
              </span>
              <div className="flex min-w-0 flex-col gap-0.5">
                <span className="text-xs font-semibold text-muted-foreground tabular-nums">#{index + 1}</span>
                <h3 className="text-[15px] leading-snug font-semibold">{item.title}</h3>
              </div>
            </div>
            <span role="cell" className="text-sm text-muted-foreground">
              <span className="@2xl:hidden">{t("format")}: </span>
              {tf(`${item.format}.name`)}
            </span>
            <span role="cell" className="flex flex-wrap items-center gap-2 text-xs">
              <StatusBadge status={item.status} />
              {review && <ScoreChip review={review} />}
            </span>
            <div role="cell" className="flex flex-wrap items-center gap-2 @2xl:justify-end">
              {pdf && <PreviewButton file={pdf} title={item.title} />}
              <FileButtons files={own} />
              <ConfirmButton
                label={ta("regenerate")}
                confirmLabel={ta("regenerateConfirm")}
                onConfirm={() => onRegenerate(item)}
                icon={<RefreshCw aria-hidden />}
              />
            </div>
            {review && (
              <div role="cell" className="col-span-full">
                <ReviewNote review={review} />
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

/**
 * Botones de descarga de una pieza en orden (PDF, XLSX, DOCX… y los CSV numerados). Si hay más de
 * dos CSV (uno por pestaña de la planilla) van juntos en un menú «CSV (n)» para no inflar la fila.
 */
function FileButtons({ files }: { files: FileRow[] }) {
  const tv = useTranslations("product.viewer");
  const sorted = [...files].sort(
    (a, b) =>
      Number(a.file_type !== "pdf") - Number(b.file_type !== "pdf") ||
      Number(a.file_type === "csv") - Number(b.file_type === "csv") ||
      a.file_type.localeCompare(b.file_type) ||
      a.storage_path.localeCompare(b.storage_path, undefined, { numeric: true }),
  );
  const csv = sorted.filter((f) => f.file_type === "csv");
  const grouped = csv.length > 2;
  return (
    <>
      {sorted
        .filter((f) => !grouped || f.file_type !== "csv")
        .map((f) => (
          <DownloadButton key={f.id} file={f} label={fileLabel(f, files)} />
        ))}
      {grouped && (
        <details className="group relative">
          <summary className="inline-flex h-8 cursor-pointer list-none items-center gap-1.5 rounded-lg border bg-background px-2.5 text-sm font-medium marker:hidden hover:bg-muted">
            <Download className="size-4" aria-hidden />
            {tv("csvGroup", { count: csv.length })}
            <ChevronDown className="size-3.5 transition-transform group-open:rotate-180" aria-hidden />
          </summary>
          <div className="absolute right-0 z-20 mt-1 flex w-max flex-col gap-1 rounded-xl border bg-popover p-1.5 shadow-lg">
            {csv.map((f) => (
              <DownloadButton key={f.id} file={f} label={fileLabel(f, files)} />
            ))}
          </div>
        </details>
      )}
    </>
  );
}

function finalReview(review: PieceReviewRecord) {
  return review.rewritten && review.second ? review.second : review.first;
}

function ScoreChip({ review }: { review: PieceReviewRecord }) {
  const t = useTranslations("product.quality");
  const score = finalReview(review).score;
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-semibold ${
        score >= 8 ? "bg-success/12 text-success" : score >= 6 ? "bg-warning/12 text-warning" : "bg-destructive/12 text-destructive"
      }`}
    >
      <ShieldCheck className="size-3" aria-hidden />
      {t("chip", { score })}
    </span>
  );
}

/** Lo que vio el editor jefe en la pieza terminada (y si la reescribió para mejorarla). */
function ReviewNote({ review }: { review: PieceReviewRecord }) {
  const t = useTranslations("product.review");
  const final = finalReview(review);
  return (
    <details className="group rounded-xl border bg-muted/40 px-3.5 py-2.5 text-sm">
      <summary className="cursor-pointer list-none font-medium marker:hidden">
        <span className="flex items-center gap-2">
          <WandSparkles className="size-4 text-brand" aria-hidden />
          {review.rewritten
            ? t("rewritten", { from: review.first.score, to: final.score })
            : t("score", { score: final.score })}
        </span>
      </summary>
      {final.issues.length > 0 ? (
        <ul className="mt-2 list-disc pl-6 text-muted-foreground">
          {final.issues.map((issue) => (
            <li key={issue}>{issue}</li>
          ))}
        </ul>
      ) : (
        <p className="mt-2 pl-6 text-muted-foreground">{t("noIssues")}</p>
      )}
    </details>
  );
}

/**
 * Panel derecho del visor: checklist de calidad (la nota del editor jefe de cada pieza), y atajos
 * para ajustar el paquete (remodelar) o ver sus versiones.
 */
function QualityPanel({
  items,
  reviews,
  onAdjust,
  onVersions,
}: {
  items: ItemRow[];
  reviews: Record<string, PieceReviewRecord>;
  onAdjust: () => void;
  onVersions: () => void;
}) {
  const t = useTranslations("product.quality");
  const reviewed = items.filter((i) => reviews[i.id]);
  const checks = [
    { ok: items.every((i) => i.status === "ready"), label: t("allReady", { count: items.filter((i) => i.status === "ready").length, total: items.length }) },
    ...reviewed.map((i) => {
      const score = finalReview(reviews[i.id]).score;
      return { ok: score >= 7, label: t("pieceScore", { title: i.title, score }) };
    }),
  ];
  return (
    <aside className="flex flex-col gap-4 lg:sticky lg:top-20" aria-label={t("title")}>
      <div className="glass rounded-2xl p-5">
        <p className="flex items-center gap-2 font-heading text-sm font-semibold">
          <ShieldCheck className="size-4 text-brand" aria-hidden />
          {t("title")}
        </p>
        <ul className="mt-4 flex flex-col gap-2.5">
          {checks.map((c) => (
            <li key={c.label} className="flex items-start gap-2.5 text-sm">
              {c.ok ? (
                <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-success" aria-hidden />
              ) : (
                <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
              )}
              <span className="min-w-0 leading-snug">{c.label}</span>
            </li>
          ))}
        </ul>
        {reviewed.length === 0 && <p className="mt-3 text-xs text-muted-foreground">{t("noReviews")}</p>}
      </div>
      <div className="glass flex flex-col gap-3 rounded-2xl p-5">
        <p className="font-heading text-sm font-semibold">{t("adjustTitle")}</p>
        <p className="text-sm leading-relaxed text-muted-foreground">{t("adjustHint")}</p>
        <div className="flex flex-col gap-2">
          <Button variant="outline" onClick={onAdjust} className="justify-start">
            <Palette aria-hidden />
            {t("adjust")}
          </Button>
          <Button variant="ghost" onClick={onVersions} className="justify-start">
            <RefreshCw aria-hidden />
            {t("versions")}
          </Button>
        </div>
      </div>
    </aside>
  );
}

/** Vista previa del PDF en un modal (URL firmada de Storage), con salida a una pestaña nueva. */
function PreviewButton({ file, title }: { file: FileRow; title: string }) {
  const t = useTranslations("product.viewer");
  const [url, setUrl] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const open = async () => {
    setPending(true);
    try {
      setUrl((await api.downloadUrl(file.id)).url);
    } finally {
      setPending(false);
    }
  };
  return (
    <>
      <Button size="sm" onClick={() => void open()} loading={pending}>
        {!pending && <Eye aria-hidden />}
        {t("preview")}
      </Button>
      {url && (
        <div className="fixed inset-0 z-[80] flex flex-col bg-black/70 p-3 backdrop-blur-sm md:p-8" role="dialog" aria-modal="true" aria-label={title} onKeyDown={(e) => e.key === "Escape" && setUrl(null)}>
          <div className="mx-auto flex w-full max-w-5xl items-center justify-between gap-3 pb-3 text-white">
            <p className="truncate font-semibold">{title}</p>
            <div className="flex shrink-0 gap-2">
              <a
                href={url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-white/15 px-3 text-sm font-semibold hover:bg-white/25"
              >
                <ExternalLink className="size-4" aria-hidden />
                {t("newTab")}
              </a>
              <button
                type="button"
                autoFocus
                onClick={() => setUrl(null)}
                className="inline-flex h-9 items-center rounded-lg bg-white/15 px-3 text-sm font-semibold hover:bg-white/25"
              >
                {t("close")}
              </button>
            </div>
          </div>
          <iframe src={url} title={title} className="mx-auto w-full max-w-5xl flex-1 rounded-xl bg-white" />
        </div>
      )}
    </>
  );
}

export function DownloadButton({ file, label, primary }: { file: FileRow; label: string; primary?: boolean }) {
  const [pending, setPending] = useState(false);
  const download = async () => {
    setPending(true);
    try {
      const { url } = await api.downloadUrl(file.id);
      const name = file.storage_path.split("/").pop() ?? "archivo";
      // URL firmada externa (Supabase Storage); un <a> temporal fuerza la descarga.
      const link = document.createElement("a");
      link.href = `${url}&download=${encodeURIComponent(name)}`;
      link.click();
    } finally {
      setPending(false);
    }
  };
  const Icon = primary ? FileArchive : Download;
  return (
    <Button
      variant={primary ? "default" : "outline"}
      size={primary ? "default" : "sm"}
      onClick={download}
      loading={pending}
      title={file.storage_path.split("/").pop()}
    >
      {!pending && <Icon aria-hidden />}
      {label}
    </Button>
  );
}

/** "PDF", "XLSX"… y, si hay varios del mismo tipo (un CSV por pestaña), "CSV 1", "CSV 2"… */
function fileLabel(file: FileRow, siblings: FileRow[]): string {
  const same = siblings.filter((f) => f.file_type === file.file_type);
  const type = file.file_type.toUpperCase();
  if (same.length < 2) return type;
  const sorted = [...same].sort((a, b) => a.storage_path.localeCompare(b.storage_path, undefined, { numeric: true }));
  return `${type} ${sorted.findIndex((f) => f.id === file.id) + 1}`;
}

const ROLE_ORDER = { main: 0, order_bump: 1, bonus: 2 } as const;

function sortItems(items: ItemRow[]): ItemRow[] {
  return [...items].sort((a, b) => ROLE_ORDER[a.role] - ROLE_ORDER[b.role] || a.order - b.order);
}

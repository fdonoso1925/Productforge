"use client";

import { Download, FileArchive, Languages, Palette, RefreshCw } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useCallback, useEffect, useState } from "react";
import { ErrorBox, Loading } from "@/components/wizard/step-nav";
import { Badge } from "@/components/ui/badge";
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

  if (!data) return <Shell>{error ? <ErrorBox message={error} /> : <Loading text={tc("loading")} />}</Shell>;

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
          <Badge variant={product.status === "error" ? "destructive" : product.status === "ready" ? "default" : "outline"}>
            {product.status === "ready" ? td("ready") : th(product.status)}
          </Badge>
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
      includes={{ title: td("includes"), items: (pieces.length ? pieces.map((p) => p.title) : items.map((i) => i.title)).slice(0, 8) }}
      actions={
        settled ? (
          <>
            {zip && <DownloadButton file={zip} label={t("downloadZip")} primary />}
            <Button
              variant={panel === "remodel" ? "default" : "outline"}
              size="lg"
              onClick={() => {
                setPanel(panel === "remodel" ? null : "remodel");
                setTab("versions");
              }}
            >
              <Palette aria-hidden />
              {ta("remodel")}
            </Button>
            <Button
              variant={panel === "duplicate" ? "default" : "outline"}
              size="lg"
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
        <p className="rounded-lg bg-amber-500/10 p-3 text-sm">{t("partial")}</p>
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
              <>
                <div className="grid gap-3">
                  {items.map((item) => (
                    <ItemFiles
                      key={item.id}
                      item={item}
                      files={files.filter((f) => f.product_item_id === item.id)}
                      onRegenerate={() => regenerate(item)}
                      review={reviews[item.id]}
                    />
                  ))}
                </div>
                {product.commercial && (
                  <CommercialCard
                    sheet={product.commercial}
                    files={files.filter((f) => !f.product_item_id && f.file_type !== "zip")}
                  />
                )}
              </>
            )}
            {tab === "sell" && (
              <>
                {product.status === "ready" && <PageOffer productId={product.id} emphasis={offerPage} />}
                {product.status === "ready" && <AdsOffer productId={product.id} emphasis={offerAds} />}
                {product.outline && <HotmartImagePanel productId={product.id} cardImage={cardImage ?? null} onCardImage={setCardImage} />}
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
    <main className="mx-auto flex w-full min-w-0 max-w-6xl flex-1 flex-col gap-6 px-5 py-4 md:px-10 md:py-10">
      {hero}
      {children}
    </main>
  );
}

const STAGE_PROGRESS: Record<string, number> = { adapting: 0, items: 0, commercial: 5, zip: 10, done: 15 };

function ProgressPanel({ job, items }: { job: JobRow; items: ItemRow[] }) {
  const t = useTranslations("product");
  const p = job.progress ?? {};
  const stage = p.stage ?? "items";
  const total = p.total || items.length || 1;
  // Las piezas son ~85 % del trabajo; ficha comercial y ZIP, el resto.
  const value = Math.round(((p.done ?? 0) / total) * 85 + (STAGE_PROGRESS[stage] ?? 0));

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("generating")}</CardTitle>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="flex flex-col gap-2">
          <div className="flex justify-between text-sm">
            <span>{t(`stages.${stage}`)}</span>
            <span className="tabular-nums">{value}%</span>
          </div>
          <Progress value={value} />
        </div>
        <ul className="flex flex-col gap-2">
          {items.map((item) => {
            const status = p.items?.[item.id] ?? item.status;
            return (
              <li key={item.id} className="flex items-center justify-between gap-3 text-sm">
                <ItemLabel item={item} />
                <StatusBadge status={status} />
              </li>
            );
          })}
        </ul>
      </CardContent>
    </Card>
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
  const variant = status === "ready" ? "default" : status === "error" ? "destructive" : "secondary";
  return (
    <Badge variant={variant} className={status === "generating" ? "animate-pulse" : undefined}>
      {t(status)}
    </Badge>
  );
}

function ItemFiles({
  item,
  files,
  onRegenerate,
  review,
}: {
  item: ItemRow;
  files: FileRow[];
  onRegenerate: () => void;
  review?: PieceReviewRecord;
}) {
  const ta = useTranslations("product.actions");
  return (
    <div className="flex min-w-0 flex-col gap-3 rounded-xl border p-4">
      <div className="flex min-w-0 items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-3">
          <ItemLabel item={item} />
          {item.status === "error" && <StatusBadge status="error" />}
        </div>
        <ConfirmButton
          label={ta("regenerate")}
          confirmLabel={ta("regenerateConfirm")}
          onConfirm={onRegenerate}
          icon={<RefreshCw aria-hidden />}
        />
      </div>
      <div className="flex flex-wrap gap-2">
        {files.map((f) => (
          <DownloadButton key={f.id} file={f} label={fileLabel(f, files)} />
        ))}
      </div>
      {review && <ReviewNote review={review} />}
    </div>
  );
}

/** Lo que vio el editor jefe en la pieza terminada (y si la reescribió para mejorarla). */
function ReviewNote({ review }: { review: PieceReviewRecord }) {
  const t = useTranslations("product.review");
  const final = review.rewritten && review.second ? review.second : review.first;
  return (
    <details className="rounded-lg bg-muted/40 p-3 text-sm">
      <summary className="cursor-pointer font-medium">
        {review.rewritten
          ? t("rewritten", { from: review.first.score, to: final.score })
          : t("score", { score: final.score })}
      </summary>
      {final.issues.length > 0 ? (
        <ul className="mt-2 list-disc pl-5 text-muted-foreground">
          {final.issues.map((issue) => (
            <li key={issue}>{issue}</li>
          ))}
        </ul>
      ) : (
        <p className="mt-2 text-muted-foreground">{t("noIssues")}</p>
      )}
    </details>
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
      size={primary ? "lg" : "sm"}
      onClick={download}
      disabled={pending}
      title={file.storage_path.split("/").pop()}
    >
      <Icon aria-hidden />
      {label}
    </Button>
  );
}

/** "PDF", "XLSX"… y, si hay varios del mismo tipo (un CSV por pestaña), "CSV 1", "CSV 2"… */
function fileLabel(file: FileRow, siblings: FileRow[]): string {
  const same = siblings.filter((f) => f.file_type === file.file_type);
  const type = file.file_type.toUpperCase();
  if (same.length < 2) return type;
  const sorted = [...same].sort((a, b) => a.storage_path.localeCompare(b.storage_path));
  return `${type} ${sorted.findIndex((f) => f.id === file.id) + 1}`;
}

const ROLE_ORDER = { main: 0, order_bump: 1, bonus: 2 } as const;

function sortItems(items: ItemRow[]): ItemRow[] {
  return [...items].sort((a, b) => ROLE_ORDER[a.role] - ROLE_ORDER[b.role] || a.order - b.order);
}

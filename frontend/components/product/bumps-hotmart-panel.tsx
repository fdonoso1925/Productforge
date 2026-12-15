"use client";

import { PreviewThumb } from "@/components/ui/image-preview";
import { Check, Copy, Download, PackagePlus } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { ErrorBox } from "@/components/wizard/step-nav";
import { ApiError, api, type BumpHotmart } from "@/lib/api";

const VARIANTS = ["title", "clean"] as const;
const MIN_CHARS = 200; // lo que exige Hotmart para la descripción de un producto

/**
 * Cada order bump se registra en Hotmart como un producto aparte: aquí está lo que hace falta para
 * cada uno (nombre, descripción de más de 200 caracteres armada sin IA con el contenido del
 * paquete, e imagen cuadrada con su propia portada).
 */
export function BumpsHotmartPanel({ productId }: { productId: string }) {
  const t = useTranslations("product.bumpsHotmart");
  const [bumps, setBumps] = useState<BumpHotmart[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    api
      .bumpsHotmart(productId)
      .then((r) => alive && setBumps(r.bumps))
      .catch((e) => alive && setError(e instanceof ApiError ? e.message : String(e)));
    return () => {
      alive = false;
    };
  }, [productId]);

  if (!error && (!bumps || bumps.length === 0)) return null;

  return (
    <section className="glass flex flex-col gap-4 rounded-2xl p-4" aria-label={t("title")}>
      <div className="flex max-w-2xl flex-col gap-1">
        <h2 className="flex items-center gap-2 font-semibold">
          <PackagePlus className="size-4" aria-hidden />
          {t("title")}
        </h2>
        <p className="text-sm text-muted-foreground">{t("hint")}</p>
      </div>
      {error && <ErrorBox message={error} />}
      {bumps?.map((bump) => (
        <BumpCard
          key={bump.order}
          productId={productId}
          bump={bump}
          onImages={(urls) =>
            setBumps((all) => all?.map((b) => (b.order === bump.order ? { ...b, image_urls: urls } : b)) ?? all)
          }
        />
      ))}
    </section>
  );
}

function formatPrice(price: number, currency: string | null, locale: string): string {
  if (currency && /^[A-Z]{3}$/.test(currency)) {
    try {
      return new Intl.NumberFormat(locale === "pt" ? "pt-BR" : "es", { style: "currency", currency }).format(price);
    } catch {
      // moneda que el navegador no conoce: se muestra tal cual
    }
  }
  return currency ? `${currency} ${price}` : String(price);
}

function BumpCard({
  productId,
  bump,
  onImages,
}: {
  productId: string;
  bump: BumpHotmart;
  onImages: (urls: Record<string, string>) => void;
}) {
  const t = useTranslations("product.bumpsHotmart");
  const ti = useTranslations("product.hotmartImage");
  const locale = useLocale();
  const [copied, setCopied] = useState<"title" | "description" | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const hasImages = Object.keys(bump.image_urls).length > 0;

  const copy = async (what: "title" | "description") => {
    await navigator.clipboard.writeText(what === "title" ? bump.title : bump.description).catch(() => undefined);
    setCopied(what);
    setTimeout(() => setCopied(null), 1500);
  };

  const make = async () => {
    setBusy(true);
    setError(null);
    try {
      onImages((await api.bumpHotmartImage(productId, bump.order)).urls);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <article className="flex flex-col gap-3 rounded-xl bg-foreground/5 p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-1">
          <span className="text-xs font-semibold tracking-[0.12em] text-lavender uppercase">
            {t("bump", { n: bump.order + 1 })}
            {bump.price != null && ` · ${t("price", { price: formatPrice(bump.price, bump.currency, locale) })}`}
          </span>
          <h3 className="font-heading text-base font-semibold">{bump.title}</h3>
        </div>
        <Button size="sm" variant="outline" onClick={() => void copy("title")}>
          {copied === "title" ? <Check aria-hidden /> : <Copy aria-hidden />}
          {copied === "title" ? t("copied") : t("copyName")}
        </Button>
      </div>

      <div className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-sm font-medium">{t("description")}</span>
          <span className="flex items-center gap-3">
            <span
              className={bump.description.length >= MIN_CHARS ? "text-xs text-muted-foreground" : "text-xs text-destructive"}
            >
              {t("chars", { count: bump.description.length, min: MIN_CHARS })}
            </span>
            <Button size="sm" variant="outline" onClick={() => void copy("description")}>
              {copied === "description" ? <Check aria-hidden /> : <Copy aria-hidden />}
              {copied === "description" ? t("copied") : t("copyDescription")}
            </Button>
          </span>
        </div>
        <p className="max-h-56 overflow-y-auto rounded-lg border border-border bg-black/20 p-3 text-sm whitespace-pre-line">
          {bump.description}
        </p>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="flex flex-col">
          <span className="text-sm font-medium">{t("image")}</span>
          <span className="text-xs text-muted-foreground">{t("imageSpecs")}</span>
        </span>
        <Button size="sm" variant={hasImages ? "outline" : "default"} onClick={() => void make()} disabled={busy}>
          {busy ? ti("making") : hasImages ? ti("remake") : t("makeImage")}
        </Button>
      </div>
      {error && <ErrorBox message={error} />}
      {hasImages && (
        <ul className="grid grid-cols-2 gap-3 md:max-w-xl">
          {VARIANTS.filter((v) => bump.image_urls[v]).map((variant, index, shown) => (
            <li key={variant} className="flex flex-col gap-2">
              <PreviewThumb
                items={shown.map((v) => ({
                  src: bump.image_urls[v]!,
                  alt: `${bump.title} · ${ti(`variants.${v}`)}`,
                  download: `order-bump-${bump.order + 1}-${v}.jpg`,
                }))}
                index={index}
                imgClassName="aspect-square object-cover"
              />
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-medium">{ti(`variants.${variant}`)}</span>
                <a
                  href={bump.image_urls[variant]}
                  download={`order-bump-${bump.order + 1}-${variant}.jpg`}
                  target="_blank"
                  rel="noreferrer"
                  aria-label={ti("download", { variant: ti(`variants.${variant}`) })}
                  className="inline-flex size-8 items-center justify-center rounded-lg border hover:bg-foreground/10"
                >
                  <Download className="size-4" aria-hidden />
                </a>
              </div>
            </li>
          ))}
        </ul>
      )}
    </article>
  );
}

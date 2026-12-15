"use client";

import { PreviewThumb } from "@/components/ui/image-preview";
import { Download, ImageOff, PanelTop, Store } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { ErrorBox } from "@/components/wizard/step-nav";
import { ApiError, api } from "@/lib/api";

const VARIANTS = ["title", "clean"] as const;

/**
 * Imagen del producto para Hotmart: cuadrada (1200×1200, JPEG), con el pack de la portada real y
 * los colores de la plantilla, con el nombre del producto o sin él. Se dibuja al pedirla, sin IA.
 */
export function HotmartImagePanel({
  productId,
  cardImage,
  onCardImage,
}: {
  productId: string;
  /** URL de la imagen que hoy usa la tarjeta del producto (null = la tarjeta dibujada). */
  cardImage: string | null;
  onCardImage: (url: string | null) => void;
}) {
  const t = useTranslations("product.hotmartImage");
  const [urls, setUrls] = useState<Record<string, string> | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [cardBusy, setCardBusy] = useState<string | null>(null);
  const [cardVariant, setCardVariant] = useState<string | null>(null);

  // Lo ya creado se muestra al abrir la pestaña (sin redibujar nada).
  useEffect(() => {
    let alive = true;
    api
      .savedHotmartImage(productId)
      .then((r) => alive && Object.keys(r.urls).length > 0 && setUrls((now) => now ?? r.urls))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [productId]);

  const applyToCard = async (variant: (typeof VARIANTS)[number] | null) => {
    setCardBusy(variant ?? "clear");
    setError(null);
    try {
      const { url } = variant
        ? await api.setProductCardImage(productId, variant)
        : await api.clearProductCardImage(productId);
      onCardImage(url);
      setCardVariant(variant);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setCardBusy(null);
    }
  };

  const make = async () => {
    setBusy(true);
    setError(null);
    try {
      setUrls((await api.productHotmartImage(productId)).urls);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="glass flex flex-col gap-4 rounded-2xl p-4" aria-label={t("title")}>
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex max-w-xl flex-col gap-1">
          <h2 className="flex items-center gap-2 font-semibold">
            <Store className="size-4" aria-hidden />
            {t("title")}
          </h2>
          <p className="text-sm text-muted-foreground">{t("hint")}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {cardImage && (
            <Button variant="ghost" onClick={() => void applyToCard(null)} disabled={cardBusy !== null}>
              <ImageOff aria-hidden />
              {cardBusy === "clear" ? t("card.saving") : t("card.clear")}
            </Button>
          )}
          <Button variant={urls ? "outline" : "default"} onClick={() => void make()} disabled={busy}>
            {busy ? t("making") : urls ? t("remake") : t("cta")}
          </Button>
        </div>
      </div>
      {cardImage && !urls && <p className="text-xs text-muted-foreground">{t("card.inUse")}</p>}
      {error && <ErrorBox message={error} />}
      {urls && (
        <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {VARIANTS.filter((variant) => urls[variant]).map((variant, index, shown) => (
            <li key={variant} className="flex flex-col gap-2 rounded-xl bg-foreground/5 p-3">
              <PreviewThumb
                items={shown.map((v) => ({ src: urls[v]!, alt: t(`variants.${v}`), download: `hotmart-${v}.jpg` }))}
                index={index}
                imgClassName="aspect-square object-cover"
              />
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-sm font-medium">{t(`variants.${variant}`)}</span>
                <span className="flex items-center gap-2">
                <Button
                  size="sm"
                  variant={cardImage && cardVariant === variant ? "default" : "outline"}
                  onClick={() => void applyToCard(variant)}
                  disabled={cardBusy !== null}
                >
                  <PanelTop aria-hidden />
                  {cardBusy === variant
                    ? t("card.saving")
                    : cardImage && cardVariant === variant
                      ? t("card.used")
                      : t("card.use")}
                </Button>
                <a
                  href={urls[variant]}
                  download={`hotmart-${variant}.jpg`}
                  target="_blank"
                  rel="noreferrer"
                  aria-label={t("download", { variant: t(`variants.${variant}`) })}
                  className="inline-flex size-8 items-center justify-center rounded-lg border hover:bg-foreground/10"
                >
                  <Download className="size-4" aria-hidden />
                </a>
                </span>
              </div>
            </li>
          ))}
        </ul>
      )}
      {urls && <p className="text-xs text-muted-foreground">{t("specs")}</p>}
    </section>
  );
}

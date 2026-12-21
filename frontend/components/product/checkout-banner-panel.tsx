"use client";

import { Download, PanelsTopLeft } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { PreviewThumb } from "@/components/ui/image-preview";
import { ErrorBox } from "@/components/wizard/step-nav";
import { ApiError, api } from "@/lib/api";

const VARIANTS = ["desktop", "mobile"] as const;

/**
 * Banner para el encabezado del checkout de Hotmart (computador 1920×640 y celular 1080×540, JPEG):
 * la portada real en el pack sobre una foto del tema, con el nombre, la promesa y los bonus. Se
 * dibuja al pedirlo, sin IA.
 */
export function CheckoutBannerPanel({ productId }: { productId: string }) {
  const t = useTranslations("product.checkoutBanner");
  const [urls, setUrls] = useState<Record<string, string> | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Lo ya creado se muestra al abrir la pestaña (sin redibujar nada).
  useEffect(() => {
    let alive = true;
    api
      .savedCheckoutBanner(productId)
      .then((r) => alive && Object.keys(r.urls).length > 0 && setUrls((now) => now ?? r.urls))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [productId]);

  const make = async () => {
    setBusy(true);
    setError(null);
    try {
      setUrls((await api.productCheckoutBanner(productId)).urls);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const shown = urls ? VARIANTS.filter((v) => urls[v]) : [];

  return (
    <section className="glass flex flex-col gap-4 rounded-2xl p-4" aria-label={t("title")}>
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex max-w-xl flex-col gap-1">
          <h2 className="flex items-center gap-2 font-semibold">
            <PanelsTopLeft className="size-4" aria-hidden />
            {t("title")}
          </h2>
          <p className="text-sm text-muted-foreground">{t("hint")}</p>
        </div>
        <Button variant={urls ? "outline" : "default"} onClick={() => void make()} disabled={busy}>
          {busy ? t("making") : urls ? t("remake") : t("cta")}
        </Button>
      </div>
      {error && <ErrorBox message={error} />}
      {urls && shown.length > 0 && (
        <ul className="flex flex-col gap-3">
          {shown.map((variant, index) => (
            <li
              key={variant}
              className={`flex flex-col gap-2 rounded-xl bg-foreground/5 p-3 ${variant === "mobile" ? "sm:max-w-md" : ""}`}
            >
              <PreviewThumb
                items={shown.map((v) => ({ src: urls[v]!, alt: t(`variants.${v}`), download: `banner-checkout-${v}.jpg` }))}
                index={index}
                imgClassName={variant === "desktop" ? "aspect-[3/1] object-cover" : "aspect-[2/1] object-cover"}
              />
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-medium">{t(`variants.${variant}`)}</span>
                <a
                  href={urls[variant]}
                  download={`banner-checkout-${variant}.jpg`}
                  target="_blank"
                  rel="noreferrer"
                  aria-label={t("download", { variant: t(`variants.${variant}`) })}
                  className="inline-flex size-8 items-center justify-center rounded-lg border hover:bg-foreground/10"
                >
                  <Download className="size-4" aria-hidden />
                </a>
              </div>
            </li>
          ))}
        </ul>
      )}
      {urls && <p className="text-xs text-muted-foreground">{t("specs")}</p>}
    </section>
  );
}

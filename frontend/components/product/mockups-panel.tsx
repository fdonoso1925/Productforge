"use client";

import { PreviewThumb } from "@/components/ui/image-preview";
import { Download, Images } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { ErrorBox } from "@/components/wizard/step-nav";
import { ApiError, api } from "@/lib/api";

const KINDS = ["book", "tablet", "phone", "bundle"] as const;

/**
 * Mockups de la portada (libro, tablet, celular y pack) como PNG transparentes para anuncios,
 * redes o la página de ventas. Se dibujan al pedirlos, con la portada real del producto.
 */
export function MockupsPanel({ productId }: { productId: string }) {
  const t = useTranslations("product.mockups");
  const [urls, setUrls] = useState<Record<string, string> | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Lo ya creado se muestra al abrir la pestaña (sin redibujar nada).
  useEffect(() => {
    let alive = true;
    api
      .savedMockups(productId)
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
      setUrls((await api.productMockups(productId)).urls);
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
            <Images className="size-4" aria-hidden />
            {t("title")}
          </h2>
          <p className="text-sm text-muted-foreground">{t("hint")}</p>
        </div>
        <Button variant={urls ? "outline" : "default"} onClick={() => void make()} disabled={busy}>
          {busy ? t("making") : urls ? t("remake") : t("cta")}
        </Button>
      </div>
      {error && <ErrorBox message={error} />}
      {urls && (
        <ul className="grid grid-cols-2 gap-3 md:grid-cols-4">
          {KINDS.filter((kind) => urls[kind]).map((kind, index, shown) => (
            <li key={kind} className="flex flex-col gap-2 rounded-xl bg-foreground/5 p-3">
              <PreviewThumb
                items={shown.map((k) => ({ src: urls[k]!, alt: t(`kinds.${k}`), download: `mockup-${k}.png` }))}
                index={index}
                imgClassName="aspect-square object-contain"
                checkered
              />
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-medium">{t(`kinds.${kind}`)}</span>
                <a
                  href={urls[kind]}
                  download={`mockup-${kind}.png`}
                  target="_blank"
                  rel="noreferrer"
                  aria-label={t("download", { kind: t(`kinds.${kind}`) })}
                  className="inline-flex size-8 items-center justify-center rounded-lg border hover:bg-foreground/10"
                >
                  <Download className="size-4" aria-hidden />
                </a>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

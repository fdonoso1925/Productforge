"use client";

import { Megaphone } from "lucide-react";
import { useTranslations } from "next-intl";
import { Link } from "@/i18n/navigation";

/**
 * Ofrece crear los anuncios de Meta del paquete recién hecho, con distintos ángulos de venta.
 * `emphasis` = el usuario lo pidió al crear el paquete: se muestra como siguiente paso.
 */
export function AdsOffer({ productId, emphasis }: { productId: string; emphasis: boolean }) {
  const t = useTranslations("product.ads");
  return (
    <section
      className={`flex flex-wrap items-center justify-between gap-4 rounded-2xl bg-card p-4 ${
        emphasis ? "border-primary bg-primary/5 ring-1 ring-primary/30" : "bg-muted/20"
      }`}
      aria-label={t("title")}
    >
      <div className="flex max-w-xl flex-col gap-1">
        <h2 className="flex items-center gap-2 font-semibold">
          <Megaphone className="size-4" aria-hidden />
          {emphasis ? t("titleNext") : t("title")}
        </h2>
        <p className="text-sm text-muted-foreground">{t("hint")}</p>
      </div>
      <Link
        href={`/ads/new?product=${productId}`}
        className={`inline-flex h-9 items-center gap-2 rounded-lg px-4 text-sm font-medium ${
          emphasis ? "bg-gradient-primary text-white shadow-glow hover:brightness-110" : "border bg-card hover:border-primary/50"
        }`}
      >
        {t("cta")}
      </Link>
    </section>
  );
}

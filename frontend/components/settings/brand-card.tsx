"use client";

import { BadgeCheck, ImageUp, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ErrorBox } from "@/components/wizard/step-nav";
import { ApiError, api, type BrandSettings } from "@/lib/api";

const NAME_MAX = 60;

/** Logo y nombre de la marca: la app los estampa chicos en la esquina más despejada de las imágenes. */
export function BrandCard() {
  const t = useTranslations("settings.brand");
  const [brand, setBrand] = useState<BrandSettings | null>(null);
  const [name, setName] = useState("");
  const [watermark, setWatermark] = useState(true);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const file = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let alive = true;
    api
      .brand()
      .then((b) => {
        if (!alive) return;
        setBrand(b);
        setName(b.name);
        setWatermark(b.watermark);
      })
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);

  const run = async (action: () => Promise<BrandSettings>) => {
    setBusy(true);
    setError(null);
    setSaved(false);
    try {
      const next = await action();
      setBrand(next);
      setSaved(true);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const changed = brand !== null && (name.trim() !== brand.name || watermark !== brand.watermark);

  return (
    <section className="glass flex flex-col gap-5 rounded-2xl p-5 md:p-6" aria-labelledby="brand-title">
      <div className="flex items-start gap-3">
        <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-primary/12 text-brand" aria-hidden>
          <BadgeCheck className="size-5" />
        </span>
        <div className="min-w-0">
          <h2 id="brand-title" className="font-heading text-lg font-semibold">{t("title")}</h2>
          <p className="text-sm text-muted-foreground">{t("hint")}</p>
        </div>
      </div>

      <div className="grid gap-5 md:grid-cols-[1fr_auto]">
        <div className="flex flex-col gap-4">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="brand-name">{t("name")}</Label>
            <Input
              id="brand-name"
              value={name}
              maxLength={NAME_MAX}
              placeholder={t("namePlaceholder")}
              onChange={(e) => {
                setName(e.target.value);
                setSaved(false);
              }}
            />
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              className="size-4 accent-[var(--primary)]"
              checked={watermark}
              onChange={(e) => {
                setWatermark(e.target.checked);
                setSaved(false);
              }}
            />
            {t("watermark")}
          </label>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              onClick={() => void run(() => api.saveBrand({ name: name.trim(), watermark }))}
              disabled={busy || !changed}
            >
              {t("save")}
            </Button>
            {saved && !changed && <span className="text-sm text-muted-foreground">{t("saved")}</span>}
          </div>
          <p className="text-xs text-muted-foreground">{t("appliesNext")}</p>
        </div>

        <div className="flex flex-col gap-2">
          <span className="text-sm font-medium">{t("logo")}</span>
          <div className="grid size-36 place-items-center overflow-hidden rounded-xl border bg-foreground/5 p-3">
            {brand?.logo_url ? (
              // eslint-disable-next-line @next/next/no-img-element -- URL firmada de Storage
              <img src={brand.logo_url} alt={t("logo")} className="max-h-full max-w-full object-contain" />
            ) : (
              <ImageUp className="size-8 text-muted-foreground" aria-hidden />
            )}
          </div>
          <input
            ref={file}
            type="file"
            accept="image/png,image/jpeg,image/webp"
            className="sr-only"
            aria-label={t("upload")}
            onChange={(e) => {
              const picked = e.target.files?.[0];
              e.target.value = "";
              if (picked) void run(() => api.uploadBrandLogo(picked));
            }}
          />
          <div className="flex gap-2">
            <Button variant="outline" size="sm" disabled={busy} onClick={() => file.current?.click()}>
              {busy ? t("uploading") : brand?.logo_url ? t("replace") : t("upload")}
            </Button>
            {brand?.logo_url && (
              <Button
                variant="ghost"
                size="sm"
                disabled={busy}
                aria-label={t("remove")}
                onClick={() => void run(() => api.deleteBrandLogo())}
              >
                <Trash2 className="size-4" aria-hidden />
              </Button>
            )}
          </div>
          <p className="max-w-36 text-xs text-muted-foreground">{t("logoHint")}</p>
        </div>
      </div>
      {error && <ErrorBox message={error} />}
    </section>
  );
}

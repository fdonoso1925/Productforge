"use client";

import { BadgeCheck, ImageUp, Trash2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ErrorBox } from "@/components/wizard/step-nav";
import { ApiError, api, type BrandSettings, type WatermarkStyle } from "@/lib/api";
import { cn } from "cn";

const NAME_MAX = 60;

/** Logo y nombre de la marca: la app los estampa chicos en la esquina más despejada de las imágenes. */
export function BrandCard() {
  const t = useTranslations("settings.brand");
  const [brand, setBrand] = useState<BrandSettings | null>(null);
  const [name, setName] = useState("");
  const [watermark, setWatermark] = useState(true);
  const [style, setStyle] = useState<WatermarkStyle>("color");
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    api
      .brand()
      .then((b) => {
        if (!alive) return;
        setBrand(b);
        setName(b.name);
        setWatermark(b.watermark);
        setStyle(b.style ?? "color");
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

  const changed =
    brand !== null &&
    (name.trim() !== brand.name || watermark !== brand.watermark || style !== (brand.style ?? "color"));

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
          <fieldset className="flex flex-col gap-2" disabled={!watermark}>
            <legend className="mb-1.5 text-sm font-medium">{t("style")}</legend>
            <div role="radiogroup" aria-label={t("style")} className="grid gap-2 sm:grid-cols-2">
              {(["color", "mono"] as const).map((option) => (
                <button
                  key={option}
                  type="button"
                  role="radio"
                  aria-checked={style === option}
                  onClick={() => {
                    setStyle(option);
                    setSaved(false);
                  }}
                  className={cn(
                    "flex flex-col gap-2 rounded-xl border p-3 text-left transition-colors disabled:opacity-50",
                    style === option ? "border-primary bg-primary/8" : "hover:bg-foreground/5",
                  )}
                >
                  <MarkSample
                    style={option}
                    name={name.trim() || t("title")}
                    logo={(option === "mono" ? brand?.alt_logo_url : null) ?? brand?.logo_url ?? null}
                  />
                  <span className="text-sm font-medium">{t(option === "color" ? "styleColor" : "styleMono")}</span>
                  <span className="text-xs text-muted-foreground">
                    {t(option === "color" ? "styleColorHint" : "styleMonoHint")}
                  </span>
                </button>
              ))}
            </div>
          </fieldset>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              onClick={() => void run(() => api.saveBrand({ name: name.trim(), watermark, style }))}
              disabled={busy || !changed}
            >
              {t("save")}
            </Button>
            {saved && !changed && <span className="text-sm text-muted-foreground">{t("saved")}</span>}
          </div>
          <p className="text-xs text-muted-foreground">{t("appliesNext")}</p>
        </div>

        <div className="flex gap-4">
          <LogoSlot
            label={t("logo")}
            hint={t("logoHint")}
            url={brand?.logo_url ?? null}
            busy={busy}
            onUpload={(f) => void run(() => api.uploadBrandLogo(f))}
            onRemove={() => void run(() => api.deleteBrandLogo())}
          />
          <LogoSlot
            label={t("altLogo")}
            hint={t("altLogoHint")}
            url={brand?.alt_logo_url ?? null}
            busy={busy}
            onUpload={(f) => void run(() => api.uploadBrandAltLogo(f))}
            onRemove={() => void run(() => api.deleteBrandAltLogo())}
          />
        </div>
      </div>
      {error && <ErrorBox message={error} />}
    </section>
  );
}

/** Muestra aproximada de cada estilo sobre una «foto» (degradado), como se estampa en las imágenes. */
function MarkSample({ style, name, logo }: { style: WatermarkStyle; name: string; logo: string | null }) {
  const mono = style === "mono";
  return (
    <div
      aria-hidden
      className="flex h-16 items-end justify-end rounded-lg bg-gradient-to-br from-amber-700 via-orange-800 to-stone-700 p-2"
    >
      <span
        className={cn(
          "flex items-center gap-1.5 text-xs font-bold text-white",
          mono ? "opacity-60 drop-shadow-[1px_1px_2px_rgba(0,0,0,0.35)]" : "rounded-full bg-black/40 py-1 pr-2.5 pl-1",
        )}
      >
        {logo && (
          // eslint-disable-next-line @next/next/no-img-element -- URL firmada de Storage
          <img
            src={logo}
            alt=""
            className={cn("size-5 object-contain", mono && "brightness-0 invert")}
          />
        )}
        <span className="max-w-32 truncate">{name}</span>
      </span>
    </div>
  );
}

/** Un espacio de imagen de la marca: vista previa, subir o cambiar, y quitar. */
function LogoSlot({
  label,
  hint,
  url,
  busy,
  onUpload,
  onRemove,
}: {
  label: string;
  hint: string;
  url: string | null;
  busy: boolean;
  onUpload: (file: File) => void;
  onRemove: () => void;
}) {
  const t = useTranslations("settings.brand");
  const file = useRef<HTMLInputElement>(null);
  return (
    <div className="flex w-36 flex-col gap-2">
      <span className="text-sm font-medium">{label}</span>
      <div className="grid size-36 place-items-center overflow-hidden rounded-xl border bg-foreground/5 p-3">
        {url ? (
          // eslint-disable-next-line @next/next/no-img-element -- URL firmada de Storage
          <img src={url} alt={label} className="max-h-full max-w-full object-contain" />
        ) : (
          <ImageUp className="size-8 text-muted-foreground" aria-hidden />
        )}
      </div>
      <input
        ref={file}
        type="file"
        accept="image/png,image/jpeg,image/webp"
        className="sr-only"
        aria-label={`${label}: ${t("upload")}`}
        onChange={(e) => {
          const picked = e.target.files?.[0];
          e.target.value = "";
          if (picked) onUpload(picked);
        }}
      />
      <div className="flex gap-2">
        <Button variant="outline" size="sm" disabled={busy} onClick={() => file.current?.click()}>
          {busy ? t("uploading") : url ? t("replace") : t("upload")}
        </Button>
        {url && (
          <Button variant="ghost" size="sm" disabled={busy} aria-label={`${label}: ${t("remove")}`} onClick={onRemove}>
            <Trash2 className="size-4" aria-hidden />
          </Button>
        )}
      </div>
      <p className="text-xs text-muted-foreground">{hint}</p>
    </div>
  );
}

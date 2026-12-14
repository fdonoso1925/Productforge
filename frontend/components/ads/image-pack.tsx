"use client";

import { Check, Copy, Download, ExternalLink, ImagePlus, Undo2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { ErrorBox, Loading } from "@/components/wizard/step-nav";
import { ApiError, type ImagePack, type ImagePackItem, api } from "@/lib/api";

/** Imágenes para crear por tu cuenta: búsqueda en Pixabay y prompt de calidad (Gemini, ChatGPT,
 * Midjourney) por anuncio y formato. La imagen que consigas se sube y se usa de fondo. */
export function ImagePackPanel({ batchId, onChanged }: { batchId: string; onChanged: () => void }) {
  const t = useTranslations("ads.images");
  const tc = useTranslations("common");
  const [pack, setPack] = useState<ImagePack | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [nonce, setNonce] = useState(0);

  useEffect(() => {
    let alive = true;
    api
      .adsImagePrompts(batchId)
      .then((p) => alive && setPack(p))
      .catch((e) => alive && setError(e instanceof ApiError ? e.message : String(e)));
    return () => {
      alive = false;
    };
  }, [batchId, nonce]);

  if (error) return <ErrorBox message={error} />;
  if (!pack) return <Loading text={tc("loading")} />;

  const download = () => {
    const blob = new Blob([pack.text], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "prompts-imagenes.txt";
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="flex flex-col gap-4 rounded-xl border p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="text-sm">
          <p className="font-medium">{t("title")}</p>
          <p className="text-muted-foreground">{t("hint")}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <CopyButton text={pack.text} label={t("copyAll")} />
          <Button variant="outline" onClick={download}>
            <Download aria-hidden />
            {t("download")}
          </Button>
        </div>
      </div>
      <ol className="flex flex-col gap-4">
        {pack.items.map((item) => (
          <PackItem
            key={item.group_id}
            item={item}
            onChanged={() => {
              setNonce((n) => n + 1);
              onChanged();
            }}
          />
        ))}
      </ol>
    </div>
  );
}

function PackItem({ item, onChanged }: { item: ImagePackItem; onChanged: () => void }) {
  const t = useTranslations("ads.images");
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const creativeId = Object.values(item.creative_ids)[0];

  const setImage = async (file: File | null) => {
    setBusy(true);
    setError(null);
    try {
      const imageId = file ? (await api.uploadCoverImage(file)).image_id : null;
      await api.adsSetImage(creativeId, imageId);
      onChanged();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  };

  return (
    <li className="flex flex-col gap-3 rounded-lg bg-muted/40 p-3 text-sm">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="font-medium">
          {item.number}. {item.headline}
        </p>
        {item.own_image && <span className="text-xs text-primary">{t("ownImage")}</span>}
      </div>
      <p className="text-muted-foreground">
        <strong>{t("scene")}:</strong> {item.scene}
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-medium">{t("pixabay")}:</span>
        {item.pixabay.map((p) => (
          <a
            key={p.keyword}
            href={p.url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs hover:bg-muted"
          >
            {p.keyword}
            <ExternalLink className="size-3" aria-hidden />
          </a>
        ))}
      </div>
      {Object.entries(item.prompts).map(([ratio, prompt]) => (
        <details key={ratio} className="rounded-md border bg-background p-2">
          <summary className="cursor-pointer text-xs font-medium">
            {t("prompt", { ratio: ratio.replace("x", ":") })}
          </summary>
          <pre className="mt-2 whitespace-pre-wrap break-words font-sans text-xs text-muted-foreground">{prompt}</pre>
          <div className="mt-2">
            <CopyButton text={prompt} label={t("copyPrompt")} small />
          </div>
        </details>
      ))}
      <div className="flex flex-wrap gap-2">
        <input
          ref={input}
          type="file"
          accept="image/jpeg,image/png,image/webp"
          className="hidden"
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) void setImage(file);
          }}
        />
        <Button size="sm" onClick={() => input.current?.click()} disabled={busy}>
          <ImagePlus aria-hidden />
          {busy ? t("uploading") : item.own_image ? t("replace") : t("upload")}
        </Button>
        {item.own_image && (
          <Button size="sm" variant="outline" onClick={() => void setImage(null)} disabled={busy}>
            <Undo2 aria-hidden />
            {t("useAuto")}
          </Button>
        )}
      </div>
      <p className="text-xs text-muted-foreground">{t("uploadHint")}</p>
      {error && <ErrorBox message={error} />}
    </li>
  );
}

function CopyButton({ text, label, small = false }: { text: string; label: string; small?: boolean }) {
  const t = useTranslations("ads.images");
  const [done, setDone] = useState(false);
  return (
    <Button
      variant="outline"
      size={small ? "sm" : "default"}
      onClick={() => {
        void navigator.clipboard.writeText(text).then(() => {
          setDone(true);
          setTimeout(() => setDone(false), 1500);
        });
      }}
    >
      {done ? <Check aria-hidden /> : <Copy aria-hidden />}
      {done ? t("copied") : label}
    </Button>
  );
}

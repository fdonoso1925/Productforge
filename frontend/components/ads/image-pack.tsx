"use client";

import { Check, Copy, Download, ExternalLink, ImagePlus, Images, Undo2, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { ErrorBox, Loading } from "@/components/wizard/step-nav";
import { ApiError, type ImagePack, type ImagePackItem, api } from "@/lib/api";
import { ALL, type Assignment, assignFiles, targets } from "@/lib/image-match";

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
      <BulkUpload
        batchId={batchId}
        items={pack.items}
        onDone={() => {
          setNonce((n) => n + 1);
          onChanged();
        }}
      />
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

/** Carga masiva sola (botón «Subir mis imágenes» del lote), sin abrir los prompts. */
export function BulkUploadPanel({ batchId, onChanged }: { batchId: string; onChanged: () => void }) {
  const tc = useTranslations("common");
  const [pack, setPack] = useState<ImagePack | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    api
      .adsImagePrompts(batchId)
      .then((p) => alive && setPack(p))
      .catch((e) => alive && setError(e instanceof ApiError ? e.message : String(e)));
    return () => {
      alive = false;
    };
  }, [batchId]);

  if (error) return <ErrorBox message={error} />;
  if (!pack) return <Loading text={tc("loading")} />;
  return <BulkUpload batchId={batchId} items={pack.items} onDone={onChanged} />;
}

type Picked = { file: File; preview: string; assignment: Assignment };

async function dimensions(file: File): Promise<{ width: number; height: number }> {
  try {
    const bitmap = await createImageBitmap(file);
    const out = { width: bitmap.width, height: bitmap.height };
    bitmap.close();
    return out;
  } catch {
    return { width: 1, height: 1 };
  }
}

/** Carga masiva: eliges todas las imágenes generadas con los prompts de una vez, la app las
 * asigna por el número (y el formato) del nombre del archivo, revisas y se suben juntas. */
type Mode = "replace" | "new";

function BulkUpload({ batchId, items, onDone }: { batchId: string; items: ImagePackItem[]; onDone: () => void }) {
  const t = useTranslations("ads.images.bulk");
  const input = useRef<HTMLInputElement>(null);
  const [picked, setPicked] = useState<Picked[]>([]);
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<{ count: number; mode: Mode } | null>(null);
  const [mode, setMode] = useState<Mode>("new");

  const clear = () => {
    picked.forEach((p) => URL.revokeObjectURL(p.preview));
    setPicked([]);
  };

  const choose = async (list: FileList | null) => {
    if (!list?.length) return;
    clear();
    setError(null);
    setDone(null);
    const files = Array.from(list);
    const info = await Promise.all(files.map(async (f) => ({ name: f.name, ...(await dimensions(f)) })));
    const targetsList = items.map((i) => ({ number: i.number, ratios: Object.keys(i.creative_ids) }));
    const assignments = assignFiles(info, targetsList);
    setPicked(files.map((file, i) => ({ file, preview: URL.createObjectURL(file), assignment: assignments[i] })));
    if (input.current) input.current.value = "";
  };

  const update = (index: number, change: Partial<Assignment>) =>
    setPicked((list) => list.map((p, i) => (i === index ? { ...p, assignment: { ...p.assignment, ...change } } : p)));

  const ids = Object.fromEntries(items.map((i) => [i.number, i.creative_ids]));
  const plan = targets(
    picked.map((p) => p.assignment),
    ids,
  );
  const used = [...new Set(plan.values())];

  const upload = async () => {
    setError(null);
    setProgress({ done: 0, total: used.length });
    try {
      const imageIds = new Map<number, string>();
      for (const [n, index] of used.entries()) {
        imageIds.set(index, (await api.uploadCoverImage(picked[index].file)).image_id);
        setProgress({ done: n + 1, total: used.length });
      }
      await api.adsSetImages(
        batchId,
        [...plan.entries()].map(([creativeId, index]) => ({ creative_id: creativeId, image_id: imageIds.get(index)! })),
        mode,
      );
      setDone({ count: plan.size, mode });
      clear();
      onDone();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setProgress(null);
    }
  };

  const busy = progress !== null;
  return (
    <div className="flex flex-col gap-3 rounded-lg border border-dashed p-3 text-sm">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="font-medium">{t("title")}</p>
          <p className="text-xs text-muted-foreground">{t("hint")}</p>
        </div>
        <input
          ref={input}
          type="file"
          multiple
          accept="image/jpeg,image/png,image/webp"
          className="hidden"
          onChange={(e) => void choose(e.target.files)}
        />
        <Button onClick={() => input.current?.click()} disabled={busy}>
          <Images aria-hidden />
          {t("choose")}
        </Button>
      </div>
      {picked.length > 0 && (
        <>
          <fieldset className="flex flex-col gap-1.5" disabled={busy}>
            <legend className="mb-1 text-xs font-medium">{t("mode.label")}</legend>
            {(["new", "replace"] as const).map((m) => (
              <label key={m} className="flex items-start gap-2 text-xs">
                <input
                  type="radio"
                  name={`bulk-mode-${batchId}`}
                  value={m}
                  checked={mode === m}
                  onChange={() => setMode(m)}
                  className="mt-0.5"
                />
                <span>
                  <span className="font-medium">{t(`mode.${m}`)}</span>
                  <span className="block text-muted-foreground">{t(`mode.${m}Hint`)}</span>
                </span>
              </label>
            ))}
          </fieldset>
          <ul className="flex flex-col gap-2">
            {picked.map((p, index) => {
              const item = items.find((i) => i.number === p.assignment.item);
              const ratios = item ? Object.keys(item.creative_ids) : [];
              return (
                <li key={p.preview} className="flex flex-wrap items-center gap-3 rounded-md bg-muted/40 p-2">
                  {/* eslint-disable-next-line @next/next/no-img-element -- vista previa local (blob:) */}
                  <img src={p.preview} alt="" className="size-14 rounded object-cover" />
                  <span className="min-w-0 flex-1 truncate text-xs" title={p.file.name}>
                    {p.file.name}
                  </span>
                  <select
                    aria-label={t("ad")}
                    className="h-8 max-w-56 rounded-md border bg-background px-2 text-xs"
                    value={p.assignment.item ?? ""}
                    disabled={busy}
                    onChange={(e) => update(index, { item: e.target.value ? Number(e.target.value) : null, ratio: ALL })}
                  >
                    <option value="">{t("skip")}</option>
                    {items.map((i) => (
                      <option key={i.number} value={i.number}>
                        {i.number}. {i.headline.slice(0, 40)}
                      </option>
                    ))}
                  </select>
                  <select
                    aria-label={t("format")}
                    className="h-8 rounded-md border bg-background px-2 text-xs"
                    value={p.assignment.ratio}
                    disabled={busy || !item}
                    onChange={(e) => update(index, { ratio: e.target.value })}
                  >
                    <option value={ALL}>{t("allFormats")}</option>
                    {ratios.map((r) => (
                      <option key={r} value={r}>
                        {r.replace("x", ":")}
                      </option>
                    ))}
                  </select>
                  <Button
                    size="icon-sm"
                    variant="ghost"
                    aria-label={t("remove")}
                    disabled={busy}
                    onClick={() => {
                      URL.revokeObjectURL(p.preview);
                      setPicked((list) => list.filter((_, i) => i !== index));
                    }}
                  >
                    <X aria-hidden />
                  </Button>
                </li>
              );
            })}
          </ul>
          <div className="flex flex-wrap items-center gap-2">
            <Button onClick={() => void upload()} disabled={busy || plan.size === 0}>
              <ImagePlus aria-hidden />
              {busy
                ? t("uploading", { done: progress.done, total: progress.total })
                : t(mode === "new" ? "uploadNew" : "upload", { images: used.length, ads: plan.size })}
            </Button>
            <Button variant="outline" onClick={clear} disabled={busy}>
              {t("cancel")}
            </Button>
          </div>
        </>
      )}
      {done !== null && (
        <p className="text-xs text-brand">{t(done.mode === "new" ? "doneNew" : "done", { count: done.count })}</p>
      )}
      {error && <ErrorBox message={error} />}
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
        {item.own_image && <span className="text-xs text-brand">{t("ownImage")}</span>}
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

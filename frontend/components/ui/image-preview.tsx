"use client";

import { ChevronLeft, ChevronRight, Download, Maximize2, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { useCallback, useEffect, useRef, useState } from "react";
import { cn } from "cn";

export type PreviewItem = {
  src: string;
  alt: string;
  /** Nombre del archivo al descargar. */
  download?: string;
};

/**
 * Miniatura que se abre en grande al hacer clic. Las miniaturas de un mismo grupo (`items`)
 * comparten la vista previa y se recorren con las flechas (botones o teclado); Esc o un clic
 * fuera de la imagen la cierran. Usa el `<dialog>` nativo: foco atrapado y accesible sin
 * librerías.
 */
export function PreviewThumb({
  items,
  index,
  className,
  imgClassName,
  checkered = false,
}: {
  items: PreviewItem[];
  index: number;
  className?: string;
  imgClassName?: string;
  /** Fondo a cuadros para ver la transparencia (mockups PNG). */
  checkered?: boolean;
}) {
  const t = useTranslations("common.preview");
  const [open, setOpen] = useState(false);
  const item = items[index];
  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-label={t("open", { name: item.alt })}
        className={cn(
          "group relative block w-full cursor-zoom-in overflow-hidden rounded-lg focus-visible:ring-2 focus-visible:ring-primary focus-visible:outline-none",
          className,
        )}
      >
        {/* eslint-disable-next-line @next/next/no-img-element -- URL firmada de Storage, cambia cada vez */}
        <img src={item.src} alt={item.alt} className={cn("w-full", imgClassName)} />
        <span className="absolute right-2 bottom-2 grid size-8 place-items-center rounded-lg bg-black/55 text-white opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100">
          <Maximize2 className="size-4" aria-hidden />
        </span>
      </button>
      {open && <PreviewDialog items={items} start={index} checkered={checkered} onClose={() => setOpen(false)} />}
    </>
  );
}

function PreviewDialog({
  items,
  start,
  checkered,
  onClose,
}: {
  items: PreviewItem[];
  start: number;
  checkered: boolean;
  onClose: () => void;
}) {
  const t = useTranslations("common.preview");
  const ref = useRef<HTMLDialogElement>(null);
  const [current, setCurrent] = useState(start);
  const item = items[current];
  const many = items.length > 1;

  const move = useCallback(
    (step: number) => setCurrent((i) => (i + step + items.length) % items.length),
    [items.length],
  );

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    dialog.showModal();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "ArrowRight") move(1);
      if (e.key === "ArrowLeft") move(-1);
    };
    dialog.addEventListener("keydown", onKey);
    return () => dialog.removeEventListener("keydown", onKey);
  }, [move]);

  return (
    <dialog
      ref={ref}
      onClose={onClose}
      onClick={(e) => e.target === e.currentTarget && ref.current?.close()}
      aria-label={item.alt}
      className="m-auto max-h-[94vh] max-w-[94vw] overflow-visible bg-transparent p-0 backdrop:bg-black/80 backdrop:backdrop-blur-sm"
    >
      <div className="flex flex-col items-center gap-3">
        <div className="flex w-full items-center justify-between gap-3 text-white">
          <span className="truncate text-sm font-medium">
            {item.alt}
            {many && <span className="ml-2 text-white/60">{t("position", { n: current + 1, total: items.length })}</span>}
          </span>
          <span className="flex items-center gap-2">
            <a
              href={item.src}
              download={item.download}
              target="_blank"
              rel="noreferrer"
              aria-label={t("download")}
              className="grid size-9 place-items-center rounded-lg bg-white/10 hover:bg-white/20"
            >
              <Download className="size-4" aria-hidden />
            </a>
            <button
              type="button"
              onClick={() => ref.current?.close()}
              aria-label={t("close")}
              className="grid size-9 place-items-center rounded-lg bg-white/10 hover:bg-white/20"
              autoFocus
            >
              <X className="size-4" aria-hidden />
            </button>
          </span>
        </div>
        <div className="relative flex items-center">
          {/* eslint-disable-next-line @next/next/no-img-element -- URL firmada de Storage, cambia cada vez */}
          <img
            src={item.src}
            alt={item.alt}
            className={cn(
              "max-h-[82vh] max-w-[90vw] rounded-lg object-contain shadow-2xl",
              checkered &&
                "bg-[conic-gradient(#ddd_25%,#fff_0_50%,#ddd_0_75%,#fff_0)] bg-[length:24px_24px]",
            )}
          />
          {many && (
            <>
              <button
                type="button"
                onClick={() => move(-1)}
                aria-label={t("previous")}
                className="absolute left-2 grid size-10 place-items-center rounded-full bg-black/55 text-white hover:bg-black/75"
              >
                <ChevronLeft className="size-5" aria-hidden />
              </button>
              <button
                type="button"
                onClick={() => move(1)}
                aria-label={t("next")}
                className="absolute right-2 grid size-10 place-items-center rounded-full bg-black/55 text-white hover:bg-black/75"
              >
                <ChevronRight className="size-5" aria-hidden />
              </button>
            </>
          )}
        </div>
      </div>
    </dialog>
  );
}

"use client";

import { AlertCircle, ArrowLeft, ArrowRight, CloudCheck, RotateCcw } from "lucide-react";
import { useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";

/**
 * Barra inferior fija de los asistentes: Atrás · indicador de autoguardado · Siguiente. `saved` es
 * el texto del borrador local (si el asistente guarda uno); sin él, el centro queda vacío.
 */
export function StepNav({
  onBack,
  onNext,
  nextDisabled,
  nextLabel,
  pending,
  saved,
}: {
  onBack?: () => void;
  onNext: () => void;
  nextDisabled?: boolean;
  nextLabel?: string;
  pending?: boolean;
  saved?: string;
}) {
  const t = useTranslations("common");
  return (
    <div className="sticky bottom-0 z-20 -mx-5 mt-2 border-t bg-background/85 px-5 py-3 backdrop-blur-xl md:-mx-10 md:px-10">
      <div className="flex items-center justify-between gap-3">
        {onBack ? (
          <Button variant="ghost" size="lg" onClick={onBack} disabled={pending} className="px-3">
            <ArrowLeft aria-hidden />
            {t("back")}
          </Button>
        ) : (
          <span />
        )}
        {saved && (
          <span className="hidden items-center gap-1.5 text-xs text-muted-foreground sm:flex" aria-live="polite">
            <CloudCheck className="size-4 text-success" aria-hidden />
            {saved}
          </span>
        )}
        <Button
          size="lg"
          className="h-auto min-h-12 min-w-0 flex-1 py-2 text-center whitespace-normal sm:flex-none"
          onClick={onNext}
          disabled={nextDisabled}
          loading={pending}
        >
          {pending ? t("loading") : (nextLabel ?? t("next"))}
          {!pending && <ArrowRight aria-hidden />}
        </Button>
      </div>
    </div>
  );
}

export function ErrorBox({ message, onRetry, retryLabel }: { message: string; onRetry?: () => void; retryLabel?: string }) {
  const t = useTranslations("common");
  return (
    <div
      role="alert"
      className="flex flex-col items-start gap-3 rounded-2xl border border-destructive/30 bg-destructive/8 p-4 text-sm sm:flex-row sm:items-center sm:justify-between"
    >
      <span className="flex items-start gap-2.5">
        <AlertCircle className="mt-0.5 size-4 shrink-0 text-destructive" aria-hidden />
        <span>{t("error", { message })}</span>
      </span>
      {onRetry && (
        <Button variant="outline" size="sm" onClick={onRetry} className="shrink-0">
          <RotateCcw aria-hidden />
          {retryLabel ?? t("retry")}
        </Button>
      )}
    </div>
  );
}

export function Loading({ text }: { text: string }) {
  return (
    <div role="status" className="flex flex-col gap-3 rounded-2xl border bg-card p-5" aria-busy="true">
      <span className="flex items-center gap-2.5 text-sm text-muted-foreground">
        <span className="size-4 animate-spin rounded-full border-2 border-primary border-t-transparent" aria-hidden />
        {text}
      </span>
      <Skeleton className="h-3 w-3/4" />
      <Skeleton className="h-3 w-1/2" />
    </div>
  );
}

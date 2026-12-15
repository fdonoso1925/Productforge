import type { LucideIcon } from "lucide-react";
import { RotateCcw } from "lucide-react";
import { cn } from "cn";

/**
 * Estado vacío con una ilustración liviana (ícono sobre anillos con degradado), un texto y,
 * opcionalmente, la acción principal (`action`, un Link o Button de quien lo usa).
 */
export function EmptyState({
  icon: Icon,
  title,
  description,
  action,
  className,
}: {
  icon: LucideIcon;
  title: string;
  description?: string;
  action?: React.ReactNode;
  className?: string;
}) {
  return (
    <div
      className={cn(
        "flex flex-col items-center gap-4 rounded-2xl border border-dashed bg-card/60 px-6 py-12 text-center",
        className,
      )}
    >
      <div className="relative grid size-20 place-items-center" aria-hidden>
        <span className="absolute inset-0 rounded-full bg-primary/10" />
        <span className="absolute inset-3 rounded-full bg-primary/15" />
        <span className="relative grid size-11 place-items-center rounded-xl bg-gradient-primary text-white shadow-glow">
          <Icon className="size-5" />
        </span>
      </div>
      <div className="flex max-w-sm flex-col gap-1.5">
        <p className="font-heading text-lg font-semibold">{title}</p>
        {description && <p className="text-sm leading-relaxed text-muted-foreground">{description}</p>}
      </div>
      {action}
    </div>
  );
}

/** Error con «Reintentar»: `onRetry` vuelve a pedir lo que falló (o recarga la pantalla). */
export function ErrorState({
  message,
  retryLabel,
  onRetry,
}: {
  message: string;
  retryLabel: string;
  onRetry?: () => void;
}) {
  return (
    <div role="alert" className="flex flex-col items-start gap-3 rounded-2xl border border-destructive/30 bg-destructive/8 p-4 text-sm sm:flex-row sm:items-center">
      <p className="min-w-0 flex-1 text-foreground">{message}</p>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-lg border border-border bg-card px-3 text-[13px] font-semibold transition-colors hover:border-primary/60"
        >
          <RotateCcw className="size-3.5" aria-hidden />
          {retryLabel}
        </button>
      )}
    </div>
  );
}

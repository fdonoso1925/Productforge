import { cn } from "cn";
import { Badge } from "@/components/ui/badge";

/** Tono de un estado, igual en toda la app: borrador gris, generando violeta, en revisión ámbar, listo verde. */
export type StatusTone = "draft" | "working" | "review" | "ready" | "error";

const VARIANT = {
  draft: "neutral",
  working: "default",
  review: "warning",
  ready: "success",
  error: "destructive",
} as const;

/** Estados de producto, lote, página o video → tono. Lo desconocido se muestra como borrador. */
export function statusTone(status: string | null | undefined): StatusTone {
  switch (status) {
    case "ready":
    case "uploaded":
    case "published":
    case "done":
    case "rendered":
      return "ready";
    case "generating":
    case "planning":
    case "rendering":
    case "running":
    case "queued":
    case "pending":
    case "publishing":
    case "uploading":
      return "working";
    case "outline_ready":
    case "review":
    case "planned":
    case "draft_ready":
    case "partial":
      return "review";
    case "error":
    case "failed":
      return "error";
    default:
      return "draft";
  }
}

export function StatusBadge({
  status,
  tone,
  children,
  className,
}: {
  status?: string | null;
  tone?: StatusTone;
  children: React.ReactNode;
  className?: string;
}) {
  const t = tone ?? statusTone(status);
  return (
    <Badge variant={VARIANT[t]} className={cn("gap-1.5", className)}>
      <span
        aria-hidden
        className={cn("size-1.5 rounded-full bg-current", t === "working" && "animate-pulse")}
      />
      {children}
    </Badge>
  );
}

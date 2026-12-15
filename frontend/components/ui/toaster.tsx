"use client";

import { CheckCircle2, Info, X, XCircle } from "lucide-react";
import { useTranslations } from "next-intl";
import { useSyncExternalStore } from "react";
import { cn } from "cn";
import { dismissToast, getServerToasts, getToasts, subscribeToasts } from "@/lib/toast";

const ICONS = { success: CheckCircle2, error: XCircle, info: Info } as const;

/** Pinta los avisos de `lib/toast.ts`. Se monta una vez en el marco de la app. */
export function Toaster() {
  const t = useTranslations("common");
  const items = useSyncExternalStore(subscribeToasts, getToasts, getServerToasts);
  return (
    <div
      aria-live="polite"
      className="pointer-events-none fixed right-4 bottom-20 z-[70] flex w-[min(380px,calc(100vw-2rem))] flex-col gap-2 md:bottom-16"
    >
      {items.map((item) => {
        const Icon = ICONS[item.kind];
        return (
          <div
            key={item.id}
            role={item.kind === "error" ? "alert" : "status"}
            className="pointer-events-auto flex animate-in items-start gap-3 rounded-xl border bg-popover p-3.5 pr-2 text-sm shadow-pop duration-200 fade-in slide-in-from-bottom-2"
          >
            <Icon
              aria-hidden
              className={cn(
                "mt-0.5 size-[18px] shrink-0",
                item.kind === "success" && "text-success",
                item.kind === "error" && "text-destructive",
                item.kind === "info" && "text-brand",
              )}
            />
            <p className="min-w-0 flex-1 leading-snug">{item.message}</p>
            <button
              type="button"
              onClick={() => dismissToast(item.id)}
              aria-label={t("dismiss")}
              className="grid size-7 shrink-0 place-items-center rounded-md text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
            >
              <X className="size-3.5" aria-hidden />
            </button>
          </div>
        );
      })}
    </div>
  );
}

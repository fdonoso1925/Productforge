"use client";

import { AlertDialog } from "@base-ui/react/alert-dialog";
import { TriangleAlert } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";

const BACKDROP =
  "fixed inset-0 z-[80] bg-black/55 backdrop-blur-[2px] transition-opacity duration-200 data-ending-style:opacity-0 data-starting-style:opacity-0";
const POPUP =
  "fixed top-1/2 left-1/2 z-[81] flex w-[min(440px,calc(100vw-2rem))] -translate-x-1/2 -translate-y-1/2 flex-col gap-5 rounded-2xl border bg-popover p-6 text-popover-foreground shadow-pop outline-none transition-[scale,opacity] duration-200 ease-out data-ending-style:scale-[0.97] data-ending-style:opacity-0 data-starting-style:scale-[0.97] data-starting-style:opacity-0";

/**
 * Modal de confirmación para acciones destructivas (borrar, descartar). `trigger` recibe la función
 * que abre el modal, así el botón que lo dispara sigue siendo el de cada pantalla.
 */
export function ConfirmDialog({
  trigger,
  title,
  description,
  confirmLabel,
  cancelLabel,
  onConfirm,
  destructive = true,
}: {
  trigger: (open: () => void) => React.ReactNode;
  title: string;
  description?: string;
  confirmLabel: string;
  cancelLabel: string;
  onConfirm: () => void | Promise<void>;
  destructive?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  return (
    <>
      {trigger(() => setOpen(true))}
      <AlertDialog.Root open={open} onOpenChange={(next) => !busy && setOpen(next)}>
        <AlertDialog.Portal>
          <AlertDialog.Backdrop className={BACKDROP} />
          <AlertDialog.Popup className={POPUP}>
            <div className="flex gap-4">
              {destructive && (
                <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-destructive/12 text-destructive" aria-hidden>
                  <TriangleAlert className="size-5" />
                </span>
              )}
              <div className="flex min-w-0 flex-col gap-1.5">
                <AlertDialog.Title className="font-heading text-lg font-semibold">{title}</AlertDialog.Title>
                {description && (
                  <AlertDialog.Description className="text-sm leading-relaxed text-muted-foreground">
                    {description}
                  </AlertDialog.Description>
                )}
              </div>
            </div>
            <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
              <AlertDialog.Close render={<Button variant="outline" disabled={busy} />}>{cancelLabel}</AlertDialog.Close>
              <Button
                variant={destructive ? "destructive" : "default"}
                loading={busy}
                className={destructive ? "bg-destructive text-white hover:bg-destructive/90" : undefined}
                onClick={async () => {
                  setBusy(true);
                  try {
                    await onConfirm();
                  } finally {
                    setBusy(false);
                    setOpen(false);
                  }
                }}
              >
                {confirmLabel}
              </Button>
            </div>
          </AlertDialog.Popup>
        </AlertDialog.Portal>
      </AlertDialog.Root>
    </>
  );
}

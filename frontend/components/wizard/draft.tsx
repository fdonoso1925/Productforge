"use client";

import { useTranslations } from "next-intl";
import { useCallback, useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { ConfirmDialog } from "@/components/ui/dialog";
import { readDraft, storeDraft } from "@/lib/workflow";

const subscribe = () => () => {};
const browser = () => true;
const server = () => false;

// Leer solo tras la hidratación para no sobrescribir un borrador con el formulario vacío.
export function DraftGate({ children }: { children: ReactNode }) {
  const ready = useSyncExternalStore(subscribe, browser, server);
  return ready ? children : <div className="skeleton mx-auto mt-8 h-32 w-full max-w-6xl rounded-2xl" aria-busy />;
}

export function useDraft<T>(key: string) {
  const [initial] = useState(() => readDraft<T>(key));
  const finished = useRef(false);
  const written = useRef(false);
  const [failed, setFailed] = useState(false);
  function clear() {
    const ok = storeDraft(key, null);
    finished.current = ok;
    if (!ok) setFailed(true);
    return ok;
  }
  // Descarta sin preguntar: la confirmación la pide el modal de DraftNotice.
  function discard() {
    if (clear()) window.location.reload();
  }
  const save = useCallback((data: T | null) => {
    if (finished.current || (!written.current && data === null)) return;
    written.current = true;
    setFailed(!storeDraft(key, data));
  }, [key]);
  return { initial, save, clear, discard, failed };
}

export function DraftNotice<T>({ draft, value, busy }: {
  draft: ReturnType<typeof useDraft<T>>; value: T | null; busy?: boolean;
}) {
  const t = useTranslations("workflow");
  const tc = useTranslations("common");
  const json = JSON.stringify(value);
  const { save } = draft;
  useEffect(() => {
    save(JSON.parse(json));
  }, [json, save]);
  if (!value && !draft.initial) return null;
  return (
    <div className="flex flex-wrap items-center gap-1 rounded-full border bg-card py-1 pr-1 pl-3 text-xs text-muted-foreground">
      <span role="status" className="flex items-center gap-1.5">
        <span className={`size-1.5 rounded-full ${draft.failed ? "bg-destructive" : "bg-success"}`} aria-hidden />
        {draft.failed ? t("storage") : draft.initial ? t("restore") : t("saved")}
      </span>
      <ConfirmDialog
        title={t("confirm")}
        description={t("confirmHint")}
        confirmLabel={t("discard")}
        cancelLabel={tc("cancel")}
        onConfirm={draft.discard}
        trigger={(open) => (
          <button
            type="button"
            className="min-h-7 rounded-full px-2.5 font-medium transition-colors hover:bg-muted hover:text-foreground"
            onClick={open}
            disabled={busy}
          >
            {t("discard")}
          </button>
        )}
      />
    </div>
  );
}

"use client";

import { useTranslations } from "next-intl";
import { useCallback, useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { readDraft, storeDraft } from "@/lib/workflow";

const subscribe = () => () => {};
const browser = () => true;
const server = () => false;

// Leer solo tras la hidratación para no sobrescribir un borrador con el formulario vacío.
export function DraftGate({ children }: { children: ReactNode }) {
  const ready = useSyncExternalStore(subscribe, browser, server);
  return ready ? children : <div className="mx-auto h-32 w-full max-w-4xl animate-pulse bg-muted/30" aria-busy />;
}

export function useDraft<T>(key: string) {
  const [initial] = useState(() => readDraft<T>(key));
  const finished = useRef(false);
  const written = useRef(false);
  const [failed, setFailed] = useState(false);
  const t = useTranslations("workflow");
  function clear() {
    const ok = storeDraft(key, null);
    finished.current = ok;
    if (!ok) setFailed(true);
    return ok;
  }
  function discard() {
    if (window.confirm(t("confirm")) && clear()) window.location.reload();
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
  const json = JSON.stringify(value);
  const { save } = draft;
  useEffect(() => {
    save(JSON.parse(json));
  }, [json, save]);
  if (!value && !draft.initial) return null;
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
      <span role="status">{draft.failed ? t("storage") : draft.initial ? t("restore") : t("saved")}</span>
      <button type="button" className="min-h-9 underline" onClick={draft.discard} disabled={busy}>{t("discard")}</button>
    </div>
  );
}

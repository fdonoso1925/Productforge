"use client";

import { ExternalLink, Wallet } from "lucide-react";
import { useFormatter, useTranslations } from "next-intl";
import { useState } from "react";
import { ConfirmButton } from "@/components/product/confirm-button";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ErrorBox } from "@/components/wizard/step-nav";
import { formatUsd } from "@/lib/ai-cost";
import { ApiError, api } from "@/lib/api";
import { CONSOLE_BILLING_URL, type CreditKind, useCredits } from "@/lib/credits";
import { cn } from "cn";

/** Fecha y hora local en el formato de `<input type="datetime-local">`. */
function localNow(): string {
  const d = new Date();
  d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
  return d.toISOString().slice(0, 16);
}

/** Saldo de créditos de la API de Claude: lo anotado, lo gastado desde entonces y lo que queda. */
export function CreditsCard() {
  const t = useTranslations("settings.credits");
  const format = useFormatter();
  const { entries, summary, reload } = useCredits();
  const [kind, setKind] = useState<CreditKind>("balance");
  const [amount, setAmount] = useState("");
  const [at, setAt] = useState(localNow);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const value = Number(amount.replace(",", "."));
  const valid = amount.trim() !== "" && Number.isFinite(value) && value >= 0 && value <= 1_000_000;

  const run = async (action: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await action();
      reload();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const save = () =>
    run(async () => {
      await api.addCredit({
        kind,
        amount_usd: Math.round(value * 100) / 100,
        at: at ? new Date(at).toISOString() : null,
        note: note.trim() || null,
      });
      setAmount("");
      setNote("");
      setAt(localNow());
    });

  const date = (iso: string) => format.dateTime(new Date(iso), { dateStyle: "medium", timeStyle: "short" });

  return (
    <section className="glass flex flex-col gap-5 rounded-2xl p-5 md:p-6" aria-labelledby="credits-title">
      <div className="flex items-start gap-3">
        <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-primary/12 text-brand" aria-hidden>
          <Wallet className="size-5" />
        </span>
        <div className="min-w-0">
          <h2 id="credits-title" className="font-heading text-lg font-semibold">{t("title")}</h2>
          <p className="text-sm text-muted-foreground">{t("hint")}</p>
        </div>
      </div>

      {summary ? (
        <div className="flex flex-col gap-3 rounded-xl border bg-card p-4">
          <div className="grid grid-cols-3 gap-3 text-sm">
            <div>
              <p className="text-xs text-muted-foreground">{t("loaded")}</p>
              <p className="font-heading text-lg font-semibold tabular-nums">{formatUsd(summary.loaded)}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">{t("spent")}</p>
              <p className="font-heading text-lg font-semibold tabular-nums">{formatUsd(summary.spent)}</p>
            </div>
            <div>
              <p className="text-xs text-muted-foreground">{t("remaining")}</p>
              <p
                className={cn(
                  "font-heading text-lg font-semibold tabular-nums",
                  summary.low ? "text-warning" : "text-success",
                )}
              >
                {formatUsd(summary.remaining)}
              </p>
            </div>
          </div>
          <div
            className="h-2 overflow-hidden rounded-full bg-muted"
            role="progressbar"
            aria-label={t("remaining")}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={Math.round(summary.left * 100)}
          >
            <div
              className={cn("h-full rounded-full", summary.low ? "bg-warning" : "bg-success")}
              style={{ width: `${summary.left * 100}%` }}
            />
          </div>
          <p className="text-xs text-muted-foreground">
            {t("since", { date: date(summary.since) })}
            {summary.low ? ` ${t("lowWarning")}` : ""}
          </p>
        </div>
      ) : entries !== null ? (
        <p className="rounded-xl border border-dashed p-4 text-sm text-muted-foreground">{t("empty")}</p>
      ) : null}

      <div className="flex flex-col gap-4 border-t pt-4">
        <div role="radiogroup" aria-label={t("kind")} className="grid gap-2 sm:grid-cols-2">
          {(["balance", "topup"] as const).map((k) => (
            <button
              key={k}
              type="button"
              role="radio"
              aria-checked={kind === k}
              onClick={() => setKind(k)}
              className={cn(
                "rounded-xl border p-3 text-left text-sm transition-[border-color,background-color] duration-200",
                kind === k ? "border-primary bg-primary/10 ring-2 ring-primary/25" : "bg-card hover:border-primary/40",
              )}
            >
              <span className="block font-semibold">{t(`kinds.${k}`)}</span>
              <span className="block text-xs text-muted-foreground">{t(`kindHints.${k}`)}</span>
            </button>
          ))}
        </div>
        <div className="grid gap-3 sm:grid-cols-[10rem_1fr]">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="credit-amount">{t("amount")}</Label>
            <Input
              id="credit-amount"
              inputMode="decimal"
              placeholder="0.00"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
              aria-invalid={amount.trim() !== "" && !valid}
            />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="credit-at">{t("at")}</Label>
            <Input
              id="credit-at"
              type="datetime-local"
              value={at}
              max={localNow()}
              onChange={(e) => setAt(e.target.value)}
            />
          </div>
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="credit-note">{t("note")}</Label>
          <Input
            id="credit-note"
            maxLength={200}
            placeholder={t("notePlaceholder")}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <a
            href={CONSOLE_BILLING_URL}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 text-sm font-medium text-brand hover:underline"
          >
            {t("console")}
            <ExternalLink className="size-3.5" aria-hidden />
          </a>
          <Button onClick={save} disabled={!valid || busy}>
            {t("save")}
          </Button>
        </div>
        {error ? <ErrorBox message={error} /> : null}
      </div>

      {entries && entries.length > 0 ? (
        <div className="flex flex-col gap-2 border-t pt-4">
          <h3 className="text-sm font-semibold">{t("history")}</h3>
          <ul className="flex flex-col divide-y rounded-xl border">
            {entries.map((e) => (
              <li key={e.id} className="flex items-center justify-between gap-3 px-3 py-2.5 text-sm">
                <div className="min-w-0">
                  <p className="font-medium">
                    {t(`kinds.${e.kind}`)} · <span className="tabular-nums">{formatUsd(Number(e.amount_usd))}</span>
                  </p>
                  <p className="truncate text-xs text-muted-foreground">
                    {date(e.at)}
                    {e.note ? ` · ${e.note}` : ""}
                  </p>
                </div>
                <ConfirmButton
                  label={t("delete")}
                  confirmLabel={t("confirmDelete")}
                  disabled={busy}
                  onConfirm={() => void run(() => api.deleteCredit(e.id))}
                />
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </section>
  );
}

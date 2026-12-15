"use client";

import { AlertTriangle, CheckCircle2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { Link } from "@/i18n/navigation";
import { api } from "@/lib/api";
import type { SocialStatus } from "@/lib/social";

/** ¿Se puede publicar? Página, Instagram vinculado y cupo de hoy (lectura, sin publicar nada). */
export function SocialStatusCard() {
  const t = useTranslations("social.status");
  const [status, setStatus] = useState<SocialStatus | null>(null);

  useEffect(() => {
    let alive = true;
    api
      .socialStatus()
      .then((s) => alive && setStatus(s))
      .catch(() => alive && setStatus({ configured: false, page: null, instagram: null, quota: null, problem: null }));
    return () => {
      alive = false;
    };
  }, []);

  if (!status) return null;
  if (!status.configured) {
    return (
      <p className="flex flex-wrap items-center gap-2 rounded-xl border border-warning/40 bg-warning/10 px-4 py-3 text-sm">
        <AlertTriangle className="size-4 shrink-0 text-warning" aria-hidden />
        <span>{status.problem || t("missing")}</span>
        <Link href="/settings" className="font-medium underline">
          {t("settings")}
        </Link>
      </p>
    );
  }
  return (
    <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-muted-foreground">
      <CheckCircle2 className="size-4 shrink-0 text-success" aria-hidden />
      <span>{t("page", { name: status.page ?? "—" })}</span>
      <span>· {status.instagram ? t("instagram", { name: status.instagram }) : t("noInstagram")}</span>
      {status.quota && (
        <span>· {t("quota", { used: status.quota.used, total: status.quota.total ?? 100 })}</span>
      )}
    </p>
  );
}

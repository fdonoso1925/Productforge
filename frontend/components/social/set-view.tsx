"use client";

import { useTranslations } from "next-intl";
import { useCallback, useEffect, useState } from "react";
import { StatusBadge } from "@/components/ui/status-badge";
import { ErrorBox, Loading } from "@/components/wizard/step-nav";
import { Link } from "@/i18n/navigation";
import { isWorking, KINDS, type PublishProgress, type SocialPostRow, type SocialSetRow } from "@/lib/social";
import { createClient } from "@/lib/supabase/client";
import { PostCard } from "./post-card";
import { SocialStatusCard } from "./social-status";

const POLL_MS = 2000;

type PublishJob = { status: string; progress: PublishProgress | null; payload: { post_id?: string } | null };

/** Un conjunto: progreso mientras la IA escribe y compone, y cada publicación para revisar y aprobar. */
export function SetView({ setId }: { setId: string }) {
  const t = useTranslations("social");
  const tc = useTranslations("common");
  const tm = useTranslations("markets");
  const [set, setSet] = useState<SocialSetRow | null>(null);
  const [posts, setPosts] = useState<SocialPostRow[]>([]);
  // Avance de cada publicación en curso (job `social_publish`), por id de publicación.
  const [progress, setProgress] = useState<Record<string, PublishProgress>>({});
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const refresh = useCallback(() => setTick((n) => n + 1), []);

  useEffect(() => {
    let alive = true;
    const db = createClient();
    void Promise.all([
      db.from("social_sets").select("*").eq("id", setId).maybeSingle(),
      db.from("social_posts").select("*").eq("set_id", setId).order("created_at", { ascending: true }),
      db
        .from("jobs")
        .select("status, progress, payload")
        .eq("social_set_id", setId)
        .eq("kind", "social_publish")
        .in("status", ["queued", "running"]),
    ]).then(([s, p, j]) => {
      if (!alive) return;
      if (s.error || p.error) setError((s.error ?? p.error)?.message ?? null);
      else if (!s.data) setError(t("notFound"));
      else {
        setSet(s.data as SocialSetRow);
        setPosts((p.data ?? []) as SocialPostRow[]);
        const running: Record<string, PublishProgress> = {};
        for (const job of (j.data ?? []) as PublishJob[]) {
          const id = job.progress?.post_id ?? job.payload?.post_id;
          if (id) running[id] = job.progress ?? {};
        }
        setProgress(running);
      }
    });
    return () => {
      alive = false;
    };
  }, [setId, tick, t]);

  // Mientras el backend trabaja (escribiendo, componiendo o publicando) se vuelve a leer.
  const working = isWorking(set, posts);
  useEffect(() => {
    if (!working) return;
    const timer = setInterval(refresh, POLL_MS);
    return () => clearInterval(timer);
  }, [working, refresh]);

  if (error) {
    return (
      <main className="mx-auto w-full max-w-6xl flex-1 px-5 py-7 md:px-10 md:py-10">
        <ErrorBox message={error} />
      </main>
    );
  }
  if (!set) {
    return (
      <main className="mx-auto w-full max-w-6xl flex-1 px-5 py-7 md:px-10 md:py-10">
        <Loading text={tc("loading")} />
      </main>
    );
  }

  const visible = posts.filter((p) => p.status !== "discarded");
  const discarded = posts.length - visible.length;
  const counts = KINDS.filter((k) => set.counts?.[k])
    .map((k) => t(`kindsCount.${k}`, { count: set.counts[k] }))
    .join(" · ");

  return (
    <main className="mx-auto flex w-full max-w-6xl flex-1 flex-col gap-6 px-5 py-7 md:px-10 md:py-10">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-[28px] leading-tight font-semibold md:text-[32px]">{set.title}</h1>
          <p className="text-sm text-muted-foreground">
            {tm(set.market)} · {new Date(set.created_at).toLocaleDateString()} · {counts}
          </p>
        </div>
        <div className="flex items-center gap-3">
          <StatusBadge status={set.status}>{t(`setStatus.${set.status}`)}</StatusBadge>
          <Link href="/social" className="text-sm text-muted-foreground hover:underline">
            {t("back")}
          </Link>
        </div>
      </header>

      <SocialStatusCard market={set.market} />

      {set.status === "planning" && <Loading text={posts.length ? t("view.composing") : t("view.writing")} />}
      {set.status === "error" && <ErrorBox message={t("view.failed", { reason: set.error ?? "" })} />}
      {set.status !== "planning" && <p className="text-sm text-muted-foreground">{t("view.reviewHint")}</p>}

      <ul className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        {visible.map((post) => (
          <li key={post.id}>
            <PostCard market={set.market} post={post} linkUrl={set.link_url} progress={progress[post.id] ?? null} onChange={refresh} />
          </li>
        ))}
      </ul>
      {discarded > 0 && <p className="text-xs text-muted-foreground">{t("view.discarded", { count: discarded })}</p>}
    </main>
  );
}

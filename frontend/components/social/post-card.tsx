"use client";

import { CalendarClock, ChevronLeft, ChevronRight, Eye, RefreshCw, Send, Trash2, Undo2 } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { PolicyBadge } from "@/components/ads/policy-badge";
import { ConfirmButton } from "@/components/product/confirm-button";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { StatusBadge } from "@/components/ui/status-badge";
import { Textarea } from "@/components/ui/textarea";
import { ErrorBox } from "@/components/wizard/step-nav";
import { ApiError, api } from "@/lib/api";
import { fromLocalInput, toLocalInput } from "@/lib/ads";
import {
  CAPTION_MAX,
  EDITABLE,
  HASHTAGS,
  hashtagsText,
  type MediaUrls,
  NETWORKS,
  type Network,
  parseHashtags,
  type PublishProgress,
  scheduleError,
  type SocialPostRow,
} from "@/lib/social";
import type { Market } from "@/lib/types";
import { PostPreview } from "./post-preview";
import { PublishProgressPanel, PublishSummary } from "./publish-progress";

function message(e: unknown): string {
  if (e instanceof ApiError) return e.errors.length ? e.errors.join(" · ") : e.message;
  return e instanceof Error ? e.message : String(e);
}

/** Vista previa: la imagen, las láminas del carrusel (con flechas) o el reel. */
function Preview({ post }: { post: SocialPostRow }) {
  const t = useTranslations("social.card");
  const [urls, setUrls] = useState<{ key: string; data: MediaUrls } | null>(null);
  const [slide, setSlide] = useState(0);
  const key = JSON.stringify(post.media ?? {});
  const hasMedia = Boolean(post.media?.images?.length || post.media?.video);

  useEffect(() => {
    if (!hasMedia) return;
    let alive = true;
    api
      .socialUrls(post.id)
      .then((data) => alive && setUrls({ key, data }))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [post.id, key, hasMedia]);

  const data = urls && urls.key === key ? urls.data : null;
  const frame = post.kind === "reel" ? "aspect-[9/16] max-h-[520px]" : "aspect-[4/5]";
  if (!data) {
    return (
      <div className={`mx-auto grid w-full max-w-sm place-items-center rounded-xl bg-muted text-sm text-muted-foreground ${frame}`}>
        {hasMedia ? t("loadingPreview") : post.status === "error" ? t("noPreview") : t("composing")}
      </div>
    );
  }
  if (post.kind === "reel" && data.video) {
    return (
      <video
        src={data.video}
        poster={data.thumb ?? undefined}
        controls
        playsInline
        preload="metadata"
        className={`mx-auto w-auto rounded-xl bg-black ${frame}`}
      />
    );
  }
  const images = data.images;
  const current = Math.min(slide, Math.max(0, images.length - 1));
  return (
    <div className="relative mx-auto w-full max-w-sm">
      {/* eslint-disable-next-line @next/next/no-img-element -- URL firmada de Storage */}
      <img
        src={images[current]}
        alt={t("slideAlt", { n: current + 1, total: images.length })}
        className="aspect-[4/5] w-full rounded-xl object-cover"
      />
      {images.length > 1 && (
        <>
          <button
            type="button"
            aria-label={t("prev")}
            onClick={() => setSlide(Math.max(0, current - 1))}
            disabled={current === 0}
            className="absolute top-1/2 left-2 grid size-8 -translate-y-1/2 place-items-center rounded-full bg-black/55 text-white disabled:opacity-30"
          >
            <ChevronLeft className="size-4" aria-hidden />
          </button>
          <button
            type="button"
            aria-label={t("next")}
            onClick={() => setSlide(Math.min(images.length - 1, current + 1))}
            disabled={current === images.length - 1}
            className="absolute top-1/2 right-2 grid size-8 -translate-y-1/2 place-items-center rounded-full bg-black/55 text-white disabled:opacity-30"
          >
            <ChevronRight className="size-4" aria-hidden />
          </button>
          <span className="absolute right-2 bottom-2 rounded-full bg-black/55 px-2 py-0.5 text-xs text-white">
            {current + 1}/{images.length}
          </span>
        </>
      )}
    </div>
  );
}

/** Una publicación: vista previa, texto editable, semáforo y el OK para publicar (ahora o programada). */
export function PostCard({
  market,
  post,
  linkUrl,
  progress,
  onChange,
}: {
  market: Market;
  post: SocialPostRow;
  linkUrl: string | null;
  progress: PublishProgress | null;
  onChange: () => void;
}) {
  const t = useTranslations("social");
  const tc = useTranslations("social.card");
  const [caption, setCaption] = useState(post.caption);
  const [tags, setTags] = useState(hashtagsText(post.hashtags));
  const [targets, setTargets] = useState<Record<Network, boolean>>({
    instagram: post.targets?.instagram ?? true,
    facebook: post.targets?.facebook ?? true,
  });
  const [mode, setMode] = useState<"now" | "later">(post.scheduled_at ? "later" : "now");
  const [when, setWhen] = useState(toLocalInput(post.scheduled_at));
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [previewOpen, setPreviewOpen] = useState(false);

  // Si el servidor cambia el texto (otra pestaña, recomposición), se toma el nuevo.
  const [seen, setSeen] = useState({ caption: post.caption, tags: post.hashtags.join(" ") });
  if (seen.caption !== post.caption || seen.tags !== post.hashtags.join(" ")) {
    setSeen({ caption: post.caption, tags: post.hashtags.join(" ") });
    setCaption(post.caption);
    setTags(hashtagsText(post.hashtags));
  }

  const editable = EDITABLE.includes(post.status);
  const parsedTags = parseHashtags(tags);
  const dirty = caption.trim() !== post.caption.trim() || parsedTags.join(" ") !== post.hashtags.join(" ");
  const hasMedia = Boolean(post.media?.images?.length || post.media?.video);
  const canApprove = editable && hasMedia && !dirty && post.policy_status !== "red" && (targets.instagram || targets.facebook);
  const notes = post.policy_notes?.notes ?? [];

  const run = async (action: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await action();
      onChange();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  };

  const save = () => run(() => api.socialEdit(post.id, { caption: caption.trim(), hashtags: parsedTags }));

  const approve = () => {
    const scheduled = mode === "later" ? fromLocalInput(when) : null;
    if (mode === "later") {
      const problem = scheduled ? scheduleError(scheduled, Date.now()) : "past";
      if (problem) {
        setError(tc(problem === "far" ? "scheduleFar" : "schedulePast"));
        return;
      }
    }
    void run(() => api.socialApprove(post.id, { ...targets, scheduled_at: scheduled }));
  };

  const publishing = post.status === "approved" || post.status === "publishing";

  return (
    <article className="flex h-full flex-col gap-4 rounded-2xl border bg-card p-4">
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="neutral">{t(`kinds.${post.kind}`)}</Badge>
        <Badge variant={post.purpose === "sale" ? "default" : "outline"}>{t(`purposes.${post.purpose}`)}</Badge>
        <PolicyBadge status={post.policy_status} />
        <StatusBadge status={post.status} className="ml-auto">
          {t(`postStatus.${post.status}`)}
        </StatusBadge>
      </div>
      <p className="text-sm font-medium">{post.topic}</p>

      <Preview post={post} />
      {hasMedia && (
        <Button size="sm" variant="outline" className="self-center" onClick={() => setPreviewOpen(true)}>
          <Eye aria-hidden />
          {post.status === "published" || post.status === "partial" ? tc("previewPublished") : tc("previewWillLook")}
        </Button>
      )}
      <PostPreview market={market} post={post} linkUrl={linkUrl} open={previewOpen} onOpenChange={setPreviewOpen} />

      {post.status === "scheduled" && post.scheduled_at && (
        <p className="flex items-center gap-2 text-sm">
          <CalendarClock className="size-4 text-brand" aria-hidden />
          {tc("scheduledFor", { when: new Date(post.scheduled_at).toLocaleString() })}
        </p>
      )}
      {publishing && <PublishProgressPanel post={post} progress={progress} />}
      {!publishing && <PublishSummary post={post} />}
      {post.error && !publishing && !["published", "partial"].includes(post.status) && !NETWORKS.some((n) => post.published?.[n]?.error) && (
        <p className="text-sm text-destructive">{post.error}</p>
      )}

      {notes.length > 0 && (
        <ul className="flex flex-col gap-1 rounded-xl bg-warning/10 p-3 text-xs">
          {notes.map((n, i) => (
            <li key={i}>{n.text}</li>
          ))}
        </ul>
      )}

      <div className="flex flex-col gap-1">
        <Label htmlFor={`sp-caption-${post.id}`}>{tc("caption")}</Label>
        <Textarea
          id={`sp-caption-${post.id}`}
          rows={7}
          value={caption}
          maxLength={CAPTION_MAX}
          disabled={!editable || busy}
          onChange={(e) => setCaption(e.target.value)}
        />
        <p className="text-xs text-muted-foreground">
          {tc("captionHint", { count: caption.length, max: CAPTION_MAX })}
          {post.purpose === "sale" && linkUrl ? ` ${tc("linkOnFacebook")}` : ""}
        </p>
      </div>
      <div className="flex flex-col gap-1">
        <Label htmlFor={`sp-tags-${post.id}`}>{tc("hashtags")}</Label>
        <Input id={`sp-tags-${post.id}`} value={tags} disabled={!editable || busy} onChange={(e) => setTags(e.target.value)} />
        <p className={`text-xs ${parsedTags.length < HASHTAGS[0] || parsedTags.length > HASHTAGS[1] ? "text-destructive" : "text-muted-foreground"}`}>
          {tc("hashtagsHint", { count: parsedTags.length, min: HASHTAGS[0], max: HASHTAGS[1] })}
        </p>
      </div>
      {editable && dirty && (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" onClick={() => void save()} disabled={busy}>
            {tc("save")}
          </Button>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => {
              setCaption(post.caption);
              setTags(hashtagsText(post.hashtags));
            }}
            disabled={busy}
          >
            {tc("undo")}
          </Button>
          <span className="self-center text-xs text-muted-foreground">{tc("saveHint")}</span>
        </div>
      )}

      {editable && (
        <fieldset className="mt-auto flex flex-col gap-3 rounded-xl border p-3" disabled={busy}>
          <legend className="px-1 text-sm font-semibold">{tc("approveTitle")}</legend>
          <div className="flex flex-wrap gap-4">
            {NETWORKS.map((n) => (
              <label key={n} className="flex cursor-pointer items-center gap-2 text-sm">
                <input type="checkbox" checked={targets[n]} onChange={(e) => setTargets({ ...targets, [n]: e.target.checked })} />
                {t(`networks.${n}`)}
              </label>
            ))}
          </div>
          <div className="flex flex-wrap gap-4 text-sm">
            <label className="flex cursor-pointer items-center gap-2">
              <input type="radio" name={`when-${post.id}`} checked={mode === "now"} onChange={() => setMode("now")} />
              {tc("now")}
            </label>
            <label className="flex cursor-pointer items-center gap-2">
              <input type="radio" name={`when-${post.id}`} checked={mode === "later"} onChange={() => setMode("later")} />
              {tc("later")}
            </label>
          </div>
          {mode === "later" && (
            <div className="flex flex-col gap-1">
              <Label htmlFor={`sp-when-${post.id}`}>{tc("when")}</Label>
              <Input id={`sp-when-${post.id}`} type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} />
              <p className="text-xs text-muted-foreground">{tc("whenHint")}</p>
            </div>
          )}
          {dirty && <p className="text-xs text-warning">{tc("saveFirst")}</p>}
          {post.policy_status === "red" && <p className="text-xs text-destructive">{tc("redBlocked")}</p>}
          <div className="flex flex-wrap items-center gap-2">
            <ConfirmButton
              size="default"
              label={mode === "now" ? (post.status === "partial" ? tc("retry") : tc("publishNow")) : tc("schedule")}
              confirmLabel={tc("confirm")}
              onConfirm={approve}
              disabled={!canApprove || busy}
              icon={mode === "now" ? <Send aria-hidden /> : <CalendarClock aria-hidden />}
            />
            {post.status === "scheduled" && (
              <Button size="sm" variant="outline" onClick={() => void run(() => api.socialUnschedule(post.id))}>
                <Undo2 aria-hidden />
                {tc("unschedule")}
              </Button>
            )}
            <Button size="sm" variant="ghost" onClick={() => void run(() => api.socialRender(post.id))} title={tc("rerenderHint")}>
              <RefreshCw aria-hidden />
              {tc("rerender")}
            </Button>
            {post.status !== "partial" && (
              <Button size="sm" variant="ghost" className="text-destructive" onClick={() => void run(() => api.socialDiscard(post.id))}>
                <Trash2 aria-hidden />
                {tc("discard")}
              </Button>
            )}
          </div>
        </fieldset>
      )}
      {error && <ErrorBox message={error} />}
    </article>
  );
}

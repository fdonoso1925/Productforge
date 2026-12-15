/**
 * Redes sociales: publicaciones orgánicas para Instagram y la página de Facebook. Espejo de los
 * límites de `backend/app/social` solo para avisar antes de enviar: el backend vuelve a validar.
 */
import type { PolicyStatus } from "@/lib/ads";
import type { Market } from "@/lib/types";

export type PostKind = "image" | "carousel" | "reel";
export type Purpose = "value" | "sale";
export type Network = "instagram" | "facebook";
export const NETWORKS: Network[] = ["instagram", "facebook"];
export const KINDS: PostKind[] = ["image", "carousel", "reel"];

export const MAX_PER_KIND = 10;
export const MAX_TOTAL = 15;
export const CAPTION_MAX = 2000;
export const HASHTAGS = [5, 12] as const;
export const MAX_SCHEDULE_DAYS = 60;

export type PostStatus =
  | "planned"
  | "rendering"
  | "review"
  | "approved"
  | "scheduled"
  | "publishing"
  | "published"
  | "partial"
  | "error"
  | "discarded";

export type SocialSetRow = {
  id: string;
  product_id: string;
  market: Market;
  title: string;
  link_url: string | null;
  counts: Record<PostKind, number>;
  status: "planning" | "review" | "error";
  error: string | null;
  created_at: string;
};

export type PublishedNetwork = { id?: string; permalink?: string | null; error?: string; at?: string };

export type SocialPostRow = {
  id: string;
  set_id: string;
  kind: PostKind;
  purpose: Purpose;
  topic: string;
  caption: string;
  hashtags: string[];
  policy_status: PolicyStatus | null;
  policy_notes: { notes?: { rule: string; text: string; severity: string }[] } | null;
  status: PostStatus;
  media: { images?: string[]; video?: string; thumb?: string };
  targets: Record<Network, boolean>;
  scheduled_at: string | null;
  published: Partial<Record<Network, PublishedNetwork>>;
  error: string | null;
  created_at: string;
};

export type SocialStatus = {
  configured: boolean;
  page: string | null;
  instagram: string | null;
  quota: { used: number; total: number | null } | null;
  problem: string | null;
};

export type MediaUrls = { images: string[]; video: string | null; thumb: string | null };

/** Estados en que el backend todavía está trabajando (se sigue consultando). */
export const WORKING: PostStatus[] = ["planned", "rendering", "approved", "publishing"];
/** Se puede editar el texto, aprobar o descartar. */
export const EDITABLE: PostStatus[] = ["review", "approved", "scheduled", "error", "partial"];

export function isWorking(set: SocialSetRow | null, posts: SocialPostRow[]): boolean {
  return set?.status === "planning" || posts.some((p) => WORKING.includes(p.status));
}

/** «#a #b» o «a, b» → ["a", "b"] (sin #, sin repetir, una palabra cada uno). */
export function parseHashtags(text: string): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const raw of text.split(/[\s,]+/)) {
    const tag = raw.replace(/^#+/, "").trim();
    if (!tag || seen.has(tag.toLowerCase())) continue;
    seen.add(tag.toLowerCase());
    out.push(tag);
  }
  return out;
}

export function hashtagsText(tags: string[]): string {
  return tags.map((t) => `#${t}`).join(" ");
}

/** Errores del pedido antes de enviarlo (los mismos límites que el backend). */
export function countsError(counts: Record<PostKind, number>): "none" | "tooMany" | null {
  const total = KINDS.reduce((sum, k) => sum + (counts[k] || 0), 0);
  if (total === 0) return "none";
  if (total > MAX_TOTAL) return "tooMany";
  return null;
}

/** La hora elegida debe ser futura (al menos 2 minutos) y a no más de 60 días. */
export function scheduleError(iso: string | null, now: number): "past" | "far" | null {
  if (!iso) return null;
  const at = new Date(iso).getTime();
  if (at <= now + 2 * 60_000) return "past";
  if (at - now > MAX_SCHEDULE_DAYS * 86_400_000) return "far";
  return null;
}

/** Un https con dominio (el backend lo exige igual). */
export function isHttpsUrl(value: string): boolean {
  try {
    const url = new URL(value.trim());
    return url.protocol === "https:" && url.hostname.includes(".");
  } catch {
    return false;
  }
}

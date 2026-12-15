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

/** Lo que quedó de cada red: publicada (`id`, enlace, cuántos archivos), fallida (`error` y en qué
 *  etapa) o `state: "waiting"` mientras espera su turno en la publicación en curso. */
export type PublishedNetwork = {
  id?: string;
  permalink?: string | null;
  error?: string;
  step?: PublishStep;
  items?: number;
  kind?: PostKind;
  state?: "waiting";
  at?: string;
};

/** Etapas que informa el backend al publicar (`jobs.progress.step`). */
export const PUBLISH_STEPS = ["connect", "upload", "processing", "publish", "link"] as const;
export type PublishStep = (typeof PUBLISH_STEPS)[number];

/** Avance del job `social_publish` (`jobs.progress`): `percent` es del total (todas las redes). */
export type PublishProgress = {
  post_id?: string;
  network?: Network;
  networks?: Network[];
  step?: PublishStep;
  percent?: number;
  network_percent?: number;
  done?: number;
  total?: number;
};

export type NetworkState = "waiting" | "running" | "done" | "failed";

/** En qué está cada red elegida: lista, falló, publicándose ahora o esperando su turno. */
export function networkStates(post: SocialPostRow, progress: PublishProgress | null): { network: Network; state: NetworkState; percent: number }[] {
  return NETWORKS.filter((n) => post.targets?.[n]).map((network) => {
    const entry = post.published?.[network];
    if (entry?.id) return { network, state: "done", percent: 100 };
    const running = progress?.network === network && (post.status === "publishing" || post.status === "approved");
    if (running) return { network, state: "running", percent: Math.max(0, Math.min(99, progress?.network_percent ?? 0)) };
    // Terminó (o se cortó) sin publicar en esta red: con motivo o, si quedó «en espera», sin él.
    if (entry && !["publishing", "approved"].includes(post.status)) return { network, state: "failed", percent: 0 };
    return { network, state: "waiting", percent: 0 };
  });
}

/** Porcentaje total que se muestra: el del backend, sin pasar de 99 hasta que termine. */
export function overallPercent(post: SocialPostRow, progress: PublishProgress | null): number {
  if (post.status === "published") return 100;
  const value = progress?.post_id === post.id || !progress?.post_id ? (progress?.percent ?? 0) : 0;
  return Math.max(0, Math.min(99, Math.round(value)));
}

/** El texto final de cada red, igual que `captions()` del backend: en Instagram los hashtags al
 *  final; en Facebook, en las de venta, además el enlace de compra (allí sí es clicable). */
export function captionsFor(post: Pick<SocialPostRow, "caption" | "hashtags" | "purpose">, linkUrl: string | null): Record<Network, string> {
  const text = (post.caption ?? "").trim();
  const tags = (post.hashtags ?? []).filter(Boolean).map((t) => `#${t}`).join(" ");
  const instagram = `${text}\n\n${tags}`.trim();
  let facebook = text;
  if (linkUrl && post.purpose === "sale") facebook = `${facebook}\n\n${linkUrl}`;
  return { instagram, facebook: `${facebook}\n\n${tags}`.trim() };
}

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

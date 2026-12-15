// Espejo del módulo Creativos del backend (app/ads/schemas.py y app/ads/rules.py).
// El backend es la fuente de verdad: aquí solo se avisa antes de enviar y se agrupa para mostrar.

import type { Market } from "@/lib/types";

export const RATIOS = ["4x5", "9x16", "1x1"] as const;
export type Ratio = (typeof RATIOS)[number];

export const META_CTAS = ["LEARN_MORE", "SHOP_NOW", "GET_OFFER", "DOWNLOAD", "SIGN_UP"] as const;
export type MetaCta = (typeof META_CTAS)[number];

export type PolicyStatus = "green" | "yellow" | "red";

export type AdBrief = {
  market: Market;
  niche: string;
  product_name: string;
  problem: string;
  audience: string;
  promise: string;
  price_text: string;
  /** Precio normal real, tachado junto al precio («de R$ 97 por R$ 47»); vacío = sin comparación. */
  base_price_text?: string;
  bonuses: string[];
  real_urgency: string;
};

export type Avatar = {
  name: string;
  situation: string;
  pain: string;
  desire: string;
  objections: string[];
  language: string[];
};

export type AngleInfo = { id: string; name: string; description: string; needs: string | null };
export type AngleSuggestion = { angle_id: string; avatar: string; why: string };
export type AnglePick = { angle_id: string; avatar: string; count: number };

export type ImageCopy = {
  headline: string;
  subheadline: string;
  kicker: string;
  bullets: string[];
  cta_text: string;
  price_text: string;
  note: string;
  mark: "check" | "cross";
};

export type AdCopy = {
  primary_short: string;
  primary_long: string;
  headline: string;
  description: string;
  cta: MetaCta;
};

export type CreativeDraft = {
  template_id: string;
  variant_note: string;
  image: ImageCopy;
  ad: AdCopy;
  scene: string;
  stock_keywords: string[];
  proof_id: string | null;
};

export type CreativeRow = {
  id: string;
  batch_id: string;
  group_id: string;
  angle: string;
  avatar: string;
  template_id: string;
  ratio: Ratio;
  copy: CreativeDraft;
  policy_status: PolicyStatus | null;
  policy_notes: { notes?: { rule: string; text: string }[]; rewrite?: string } | null;
  pre_score: number | null;
  score_notes: {
    explanation?: string;
    improvement?: string;
    /** Revisión visual con IA del anuncio compuesto (por formato). */
    visual?: { score: number; issues: string[] };
  } | null;
  status: "planned" | "rendered" | "error" | "discarded";
  version: number;
  filename: string;
  storage_path: string | null;
  image_provider: string | null;
  base_image_path?: string | null;
  parent_creative_id?: string | null;
  updated_at?: string;
};

export type BatchStatus = "planning" | "review" | "rendering" | "ready" | "error";

export type BatchDrive = {
  status?: "uploading" | "done" | "error";
  total?: number;
  uploaded?: number;
  failed?: number;
};

export type BatchRow = {
  id: string;
  product_id: string | null;
  niche: string;
  market: Market;
  template_id: string;
  brief: AdBrief;
  avatars: Avatar[];
  picks: AnglePick[];
  ratios: Ratio[];
  status: BatchStatus;
  drive: BatchDrive;
  meta?: { status?: string; statuses?: Record<string, string>; synced_at?: string; link_url?: string | null } | null;
  parent_batch_id?: string | null;
  created_at: string;
};

/** Guion de un video de motion graphics (5 escenas). */
export type VideoScript = {
  hook_tag: string;
  hook_lines: string[];
  hook_highlight: number;
  problem_title: string;
  problems: string[];
  solution_title: string;
  solution_big: string;
  solution_caption: string;
  benefits_title: string;
  benefits: { title: string; detail: string }[];
  cta_button: string;
  cta_sub: string;
};

export type VideoRatio = "9x16" | "4x5";
/** Motor del video: el propio de motion graphics o Lemo-Opuscar con uno de sus estilos (mismo
 * enum que el backend, `app/video/lemo.py`). */
export type VideoEngine = "motion" | "lemo";
export const LEMO_STYLES = ["kinetic", "swiss", "neon", "paper"] as const;
export type LemoStyle = (typeof LEMO_STYLES)[number];
export type VideoLook = { engine: VideoEngine; style: LemoStyle | null };
export type VideoEngines = { motion: boolean; lemo: boolean; lemo_styles: string[]; lemo_problems: string[] };

/** "motion" | "lemo:neon" ⇄ {engine, style}: así cabe en un único <select>. */
export function lookKey(look: Pick<VideoLook, "engine" | "style">): string {
  return look.engine === "lemo" ? `lemo:${look.style ?? "kinetic"}` : "motion";
}
export function lookFromKey(key: string): VideoLook {
  const [engine, style] = key.split(":");
  if (engine === "lemo" && (LEMO_STYLES as readonly string[]).includes(style)) return { engine: "lemo", style: style as LemoStyle };
  return { engine: "motion", style: null };
}

export type VideoRow = {
  id: string;
  batch_id: string;
  angle: string;
  avatar: string;
  ratio: VideoRatio;
  /** Ausentes en videos anteriores a la opción Lemo: se leen como motion graphics. */
  engine?: VideoEngine;
  style?: LemoStyle | null;
  script: VideoScript | null;
  policy_status: PolicyStatus | null;
  status: "planned" | "rendering" | "ready" | "error";
  error: string | null;
  filename: string;
  storage_path: string | null;
  duration: number | null;
  meta: { ad_id?: string; video_id?: string; error?: string } | null;
  created_at: string;
};

export type AdJobRow = {
  id: string;
  kind: "ad_plan" | "ad_render" | "ad_drive" | "ad_iterate";
  status: "queued" | "running" | "done" | "error" | "cancelled";
  progress: { stage?: string; done?: number; total?: number; failed?: number; angles_failed?: number };
  error: string | null;
};

export type Proof = {
  id: string;
  kind: "testimonial" | "stat" | "authority";
  text: string;
  author: string | null;
  product_id: string | null;
};

export type AdDrive = {
  connected: boolean;
  status: "none" | "uploading" | "done" | "error";
  total: number;
  uploaded: number;
  failed: number;
  folder_url: string | null;
};

export type MetaStatus = {
  configured: boolean;
  missing: string[];
  account_name: string | null;
  currency: string | null;
  account_active: boolean | null;
  sales_available: boolean;
  default_countries: Record<string, string[]>;
  error: string | null;
};

export type MetaBatch = {
  status: "none" | "publishing" | "done" | "partial" | "error";
  total: number;
  uploaded: number;
  failed: number;
  skipped: number;
  objective: "traffic" | "sales" | null;
  daily_budget: number | null;
  /** cbo = presupuesto en la campaña (Meta lo mueve al ángulo que vende); abo = por conjunto. */
  budget_mode: BudgetMode | null;
  link_url: string | null;
  countries: string[];
  adsets: number;
  /** «3x1x5» = CBO de 3 campañas; nulo = una campaña. */
  structure: string | null;
  campaigns: number;
  campaign_id: string | null;
  synced_at: string | null;
  active_ads: number;
  video_totals?: {
    impressions: number;
    clicks: number;
    spend: number;
    purchases: number;
    revenue: number;
  } | null;
  /** Anuncios que Meta rechazó o limitó, con sus razones. */
  rejections?: MetaRejection[];
  /** Métricas de cada video subido (id del video → totales). */
  video_results?: Record<string, MetricTotals>;
  paused_at?: string | null;
  /** 3-1-5: presupuesto diario de cada campaña, en orden. */
  campaign_budgets?: number[];
  start_time?: string | null;
  cta?: CampaignCta;
  error: string | null;
};

export type MetricTotals = { impressions: number; clicks: number; spend: number; purchases: number; revenue: number };

export type MetaRejection = {
  kind: "image" | "video";
  id: string;
  name: string;
  status: string;
  reasons: { policy: string; detail: string }[];
};

/** CTR en % con un decimal (vacío si aún no hay impresiones). */
export function ctrOf(totals: MetricTotals): string {
  return totals.impressions > 0 ? ((100 * totals.clicks) / totals.impressions).toFixed(1) : "";
}

export type BudgetMode = "cbo" | "abo";
export const BUDGET_MODES: BudgetMode[] = ["cbo", "abo"]; // el primero es el recomendado

/** Una pieza: un mensaje de imagen (todos sus formatos juntos) o un video. */
export type MetaPlanItem = {
  id: string;
  kind: "image" | "video";
  name: string;
  angle: string;
  ratios: string[];
  /** Creativo cuya imagen sirve de miniatura (solo imágenes). */
  thumb_id: string | null;
  /** upload = se sube ahora · uploaded = ya está en Meta · skipped = no se sube (ver reason). */
  action: "upload" | "uploaded" | "skipped";
  reason: "red" | "not_rendered" | "not_ready" | "reserve" | null;
  /** 1..3 en la estructura CBO 3-1-5. */
  campaign: number | null;
  /** Anuncios que genera (en ABO, uno por formato). */
  ads: number;
};
export type MetaPlan = {
  /** split = CBO 3 campañas × 1 conjunto × 5 anuncios · angles = una campaña, un conjunto por ángulo. */
  structure: "split" | "angles";
  campaigns: number;
  target: number;
  items: MetaPlanItem[];
  upload: number;
  uploaded: number;
  skipped: number;
  angles: string[];
};

/** Botón del anuncio para toda la campaña («auto» = el que la IA eligió en cada anuncio). */
export const CAMPAIGN_CTAS = [
  "auto",
  "SHOP_NOW",
  "BUY_NOW",
  "ORDER_NOW",
  "LEARN_MORE",
  "GET_OFFER",
  "SIGN_UP",
  "DOWNLOAD",
  "SUBSCRIBE",
  "CONTACT_US",
] as const;
export type CampaignCta = (typeof CAMPAIGN_CTAS)[number];

const pad = (n: number) => String(n).padStart(2, "0");

/** ISO (UTC) → valor de `<input type="datetime-local">` en la hora de este computador. */
export function toLocalInput(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** Valor de `datetime-local` (hora de este computador) → ISO con zona; vacío o inválido = null. */
export function fromLocalInput(value: string): string | null {
  if (!value) return null;
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? null : d.toISOString();
}

/** Un presupuesto por campaña: conserva lo escrito y completa con `fallback` hasta `count`. */
export function fitBudgets(budgets: string[], count: number, fallback: string): string[] {
  return Array.from({ length: count }, (_, i) => budgets[i] ?? fallback);
}

export type MetaPublishInput = {
  link_url: string;
  objective: "traffic" | "sales";
  /** Total diario (ABO). En CBO 3-1-5 va `campaign_budgets`, uno por campaña. */
  daily_budget?: number;
  campaign_budgets?: number[];
  /** Desde cuándo entregan (ISO). Todo sigue en pausa hasta activarlo en Ads Manager. */
  start_time?: string | null;
  cta?: CampaignCta;
  budget_mode: BudgetMode;
  /** Crear una campaña nueva aunque el lote ya tenga una (la anterior queda en Meta). */
  new_campaign?: boolean;
  countries: string[];
};

// ───────────────────────────── límites (mismos valores que rules.py) ─────────────────────────────

export const LIMITS = {
  imageHeadlineWords: 10,
  imageSubWords: 14,
  kickerWords: 4,
  ctaWords: 4,
  bulletWords: 7,
  bullets: [3, 5] as const,
  noteMax: 220,
  primaryShortMax: 125,
  primaryLong: [200, 700] as const,
  headlineMax: 40,
  descriptionMax: 30,
  keywords: [2, 3] as const,
  keywordMax: 40,
  sceneMax: 300,
  maxPicks: 8,
  maxCreativesPerBatch: 20,
  maxCount: 5,
} as const;

/** Plantillas cuyos bullets se muestran como lista y que, por tanto, los necesitan. */
export const LIST_TEMPLATES = ["checklist", "offer_stack"] as const;
export const PAIRED_TEMPLATES = ["before_after", "comparison"] as const;
/** Plantillas por ángulo: cuántos ítems exactos piden (espejo de `EXACT_BULLETS` en rules.py). */
export const EXACT_BULLETS: Record<string, readonly number[]> = { myth: [2], objection: [2], how: [3, 4] };
/** Plantillas que muestran los ítems (listas, comparaciones y las de ángulo). */
export const BULLET_TEMPLATES = [
  "checklist",
  "product_mockup",
  "before_after",
  "comparison",
  "offer_stack",
  "how",
  "myth",
  "objection",
] as const;
const MARK = /\*([^*\n]+)\*/g;

/** El texto sin los asteriscos con que se marcan las palabras destacadas del titular. */
export function stripMarks(text: string): string {
  return text.replaceAll("*", "");
}

/** ¿Está mal el marcado `*así*` del titular? (espejo de `mark_errors` en marks.py). */
export function markProblems(text: string): boolean {
  if (!text.includes("*")) return false;
  if ((text.match(/\*/g)?.length ?? 0) % 2 === 1 || text.includes("**")) return true;
  const spans = [...text.matchAll(MARK)].map((m) => m[1]);
  return spans.length > 3 || spans.some((s) => s.trim().split(/\s+/).length > 3);
}

export function wordCount(text: string): number {
  const plain = stripMarks(text).trim();
  return plain === "" ? 0 : plain.split(/\s+/).length;
}

export type Issue = { key: string; values?: Record<string, number | string> };

/** Avisos antes de guardar; el backend vuelve a validar todo con las mismas reglas. */
export function copyIssues(draft: CreativeDraft): Issue[] {
  const { image, ad } = draft;
  const out: Issue[] = [];
  const over = (key: string, n: number, max: number) => n > max && out.push({ key, values: { n, max } });
  if (image.headline.trim() === "") out.push({ key: "headlineEmpty" });
  over("imageHeadlineWords", wordCount(image.headline), LIMITS.imageHeadlineWords);
  over("imageSubWords", wordCount(image.subheadline), LIMITS.imageSubWords);
  over("kickerWords", wordCount(image.kicker), LIMITS.kickerWords);
  over("ctaWords", wordCount(image.cta_text), LIMITS.ctaWords);
  for (const bullet of image.bullets) over("bulletWords", wordCount(bullet), LIMITS.bulletWords);
  over("noteMax", image.note.length, LIMITS.noteMax);
  over("primaryShortMax", ad.primary_short.length, LIMITS.primaryShortMax);
  over("headlineMax", ad.headline.length, LIMITS.headlineMax);
  over("descriptionMax", ad.description.length, LIMITS.descriptionMax);
  const long = ad.primary_long.length;
  if (long < LIMITS.primaryLong[0] || long > LIMITS.primaryLong[1]) {
    out.push({ key: "primaryLongRange", values: { n: long, min: LIMITS.primaryLong[0], max: LIMITS.primaryLong[1] } });
  }
  const [lo, hi] = LIMITS.bullets;
  const bullets = image.bullets.length;
  if ((LIST_TEMPLATES as readonly string[]).includes(draft.template_id) && (bullets < lo || bullets > hi)) {
    out.push({ key: "bulletsRange", values: { n: bullets, min: lo, max: hi } });
  }
  if ((PAIRED_TEMPLATES as readonly string[]).includes(draft.template_id) && bullets !== 2 && bullets !== 4) {
    out.push({ key: "bulletsPaired", values: { n: bullets } });
  }
  const exact = EXACT_BULLETS[draft.template_id];
  if (exact && !exact.includes(bullets)) {
    out.push({ key: `bulletsExact.${draft.template_id}`, values: { n: bullets } });
  }
  if (markProblems(image.headline)) out.push({ key: "marksInvalid" });
  const others = [
    image.subheadline,
    image.kicker,
    image.cta_text,
    image.note,
    ...image.bullets,
    ad.primary_short,
    ad.primary_long,
    ad.headline,
    ad.description,
  ];
  if (others.some((text) => text.includes("*"))) out.push({ key: "marksOnlyHeadline" });
  if (draft.template_id === "note" && image.note.trim() === "") out.push({ key: "noteRequired" });
  // Todos los anuncios llevan foto de fondo: sin escena ni 2–3 palabras clave no hay qué buscar.
  if (draft.scene.trim() === "") out.push({ key: "sceneRequired" });
  const keywords = draft.stock_keywords.length;
  if (keywords < LIMITS.keywords[0] || keywords > LIMITS.keywords[1]) {
    out.push({ key: "keywordsRange", values: { n: keywords, min: LIMITS.keywords[0], max: LIMITS.keywords[1] } });
  }
  return out;
}

// ───────────────────────────── lote ─────────────────────────────

export type PickIssue = "none" | "tooMany" | "tooManyCreatives" | "duplicate";

/** Cuántos creativos produce el lote: una imagen por borrador y formato. */
export function creativeCount(picks: AnglePick[], ratios: Ratio[]): number {
  return picks.reduce((n, p) => n + p.count, 0) * Math.max(ratios.length, 1);
}

/** Variaciones de copy que paga la IA (los formatos no cuestan: salen del mismo borrador). */
export function draftCount(picks: AnglePick[]): number {
  return picks.reduce((n, p) => n + p.count, 0);
}

export function validatePicks(picks: AnglePick[]): PickIssue {
  if (picks.length > LIMITS.maxPicks) return "tooMany";
  if (draftCount(picks) > LIMITS.maxCreativesPerBatch) return "tooManyCreatives";
  const keys = new Set(picks.map((p) => `${p.angle_id}|${p.avatar}`));
  if (keys.size !== picks.length) return "duplicate";
  return "none";
}

export type CreativeGroup = { id: string; items: CreativeRow[]; lead: CreativeRow };

/** Agrupa los formatos de un mismo borrador (comparten `group_id`); descarta los descartados. */
export function groupCreatives(rows: CreativeRow[]): CreativeGroup[] {
  const byGroup = new Map<string, CreativeRow[]>();
  for (const row of rows) {
    if (row.status === "discarded") continue;
    byGroup.set(row.group_id, [...(byGroup.get(row.group_id) ?? []), row]);
  }
  return [...byGroup.entries()].map(([id, items]) => {
    const sorted = [...items].sort((a, b) => RATIOS.indexOf(a.ratio) - RATIOS.indexOf(b.ratio));
    return { id, items: sorted, lead: sorted[0] };
  });
}

export function lines(text: string): string[] {
  return text
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);
}

/** Texto de búsqueda sin tildes ni mayúsculas, para filtrar listas en el navegador. */
export function normalizeSearch(text: string): string {
  return text
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .trim();
}

export const POLICY_ORDER: Record<PolicyStatus, number> = { green: 0, yellow: 1, red: 2 };

/** El peor semáforo de un grupo (todos sus formatos comparten texto, así que casi siempre es uno). */
export function worstPolicy(rows: CreativeRow[]): PolicyStatus | null {
  const found = rows.map((r) => r.policy_status).filter((s): s is PolicyStatus => s !== null);
  if (found.length === 0) return null;
  return found.reduce((a, b) => (POLICY_ORDER[b] > POLICY_ORDER[a] ? b : a));
}

export function isActive(job: Pick<AdJobRow, "status"> | null): boolean {
  return !!job && (job.status === "queued" || job.status === "running");
}

// ───────────────────────────── resultados y aprendizaje (fase 6) ─────────────────────────────

/** Con menos impresiones que esto, el CTR y el resto son ruido (igual que app/ads/learning.py). */
export const MIN_IMPRESSIONS = 1000;

export type ResultRow = {
  id: string;
  creative_id: string;
  day: string;
  spend: number;
  impressions: number;
  clicks: number;
  purchases: number;
  revenue: number;
  source: "manual" | "csv" | "meta";
};

export type ResultInput = {
  day: string;
  spend: number;
  impressions: number;
  clicks: number;
  purchases: number;
  revenue: number;
};

export type Totals = Omit<ResultInput, "day">;

export type Derived = { ctr: number | null; cpc: number | null; cpa: number | null; roas: number | null };

export function sumResults(rows: Partial<Totals>[]): Totals {
  const total: Totals = { spend: 0, impressions: 0, clicks: 0, purchases: 0, revenue: 0 };
  for (const r of rows) {
    total.spend += Number(r.spend ?? 0);
    total.impressions += Number(r.impressions ?? 0);
    total.clicks += Number(r.clicks ?? 0);
    total.purchases += Number(r.purchases ?? 0);
    total.revenue += Number(r.revenue ?? 0);
  }
  return total;
}

const round2 = (n: number) => Math.round(n * 100) / 100;

/** CTR, CPC, CPA y ROAS salen de los TOTALES (nunca de promedios de promedios). */
export function derive(t: Totals): Derived {
  return {
    ctr: t.impressions ? round2((100 * t.clicks) / t.impressions) : null,
    cpc: t.clicks ? round2(t.spend / t.clicks) : null,
    cpa: t.purchases ? round2(t.spend / t.purchases) : null,
    roas: t.spend && t.revenue ? round2(t.revenue / t.spend) : null,
  };
}

export type CampaignSummary = {
  batchId: string;
  totals: Totals;
  derived: Derived;
  days: number;
};

/** Totales por lote (campaña): suma los resultados de todos sus creativos. Orden: más gasto primero. */
export function summarizeCampaigns(
  creatives: { id: string; batch_id: string }[],
  results: (Totals & { creative_id: string; day: string })[],
): CampaignSummary[] {
  const batchOf = new Map(creatives.map((c) => [c.id, c.batch_id]));
  const byBatch = new Map<string, (Totals & { day: string })[]>();
  for (const r of results) {
    const batch = batchOf.get(r.creative_id);
    if (!batch) continue;
    byBatch.set(batch, [...(byBatch.get(batch) ?? []), r]);
  }
  return [...byBatch.entries()]
    .map(([batchId, rows]) => {
      const totals = sumResults(rows);
      return { batchId, totals, derived: derive(totals), days: new Set(rows.map((r) => r.day)).size };
    })
    .sort((a, b) => b.totals.spend - a.totals.spend);
}

/** Gasto e ingresos por día, de la fecha más antigua a la más reciente. */
export function dailySeries(
  results: (Totals & { day: string })[],
): { day: string; spend: number; revenue: number }[] {
  const days = new Map<string, { spend: number; revenue: number }>();
  for (const r of results) {
    const d = days.get(r.day) ?? { spend: 0, revenue: 0 };
    d.spend += Number(r.spend);
    d.revenue += Number(r.revenue);
    days.set(r.day, d);
  }
  return [...days.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([day, v]) => ({ day, ...v }));
}

export type ResultIssue = "future" | "clicksOverImpressions" | "purchasesWithoutClicks" | "negative" | "empty";

/** Mismas reglas que `ResultIn` del backend, para avisar antes de enviar. */
export function validateResult(input: ResultInput, today: string = new Date().toISOString().slice(0, 10)): ResultIssue[] {
  const out: ResultIssue[] = [];
  const nums = [input.spend, input.impressions, input.clicks, input.purchases, input.revenue];
  if (nums.some((n) => !Number.isFinite(n) || n < 0)) out.push("negative");
  if (!input.day) out.push("empty");
  else if (input.day > today) out.push("future");
  if (input.clicks > input.impressions) out.push("clicksOverImpressions");
  if (input.purchases > 0 && input.clicks === 0) out.push("purchasesWithoutClicks");
  return out;
}

export type InsightItem = Totals &
  Derived & {
    key: string;
    rank: number;
    winner: boolean;
    enough_data: boolean;
    // Solo en los hooks:
    creative_id?: string;
    headline?: string;
    ad_headline?: string;
    angle?: string;
    template_id?: string;
    filename?: string;
  };

export type InsightMetric = "roas" | "cpa" | "ctr" | "none";
export type InsightBlock = { metric: InsightMetric; items: InsightItem[] };

export type Insights = {
  totals: Totals & Derived;
  creatives_with_results: number;
  min_impressions: number;
  angles: InsightBlock;
  templates: InsightBlock;
  hooks: InsightBlock;
  winner_angles: string[];
};

export type ImageProviderStatus = {
  name: string;
  kind: "search" | "generate";
  enabled: boolean;
  free: boolean;
  requests_today: number;
  spent_today_usd: number;
  daily_cap_usd: number | null;
  exhausted: boolean;
};

export type ImportReport = {
  rows: number;
  matched: number;
  imported: number;
  unmatched: string[];
  ambiguous: string[];
  invalid: number;
  columns: string[];
};

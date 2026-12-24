import type { CreditKind } from "@/lib/credits";
import { env } from "@/lib/env";
import { createClient } from "@/lib/supabase/client";
import type {
  AdBrief,
  AdCopy,
  AdDrive,
  AngleInfo,
  AnglePick,
  AngleSuggestion,
  Avatar,
  CreativeRow,
  ImageCopy,
  ImageProviderStatus,
  ImportReport,
  Insights,
  MetaBatch,
  BudgetMode,
  MetaPlan,
  MetaPublishInput,
  MetaStatus,
  Proof,
  Ratio,
  ResultInput,
  VideoEngines,
  VideoLook,
  VideoRatio,
  VideoRow,
  VideoScript,
} from "@/lib/ads";
import type { CampaignDetail, CampaignList } from "@/lib/campaigns";
import type {
  PageBriefPreview,
  PageContent,
  PageInput,
  SimilarityReport,
  TeardownResult,
} from "@/lib/pages";
import type { MediaUrls, SocialStatus } from "@/lib/social";
import type {
  ArtChoice,
  CoverDesign,
  CoverSpec,
  DriveStatus,
  Format,
  IntegrationProvider,
  Integrations,
  IntegrationStatus,
  Market,
  PackageOutline,
  Problem,
  ProductDrive,
  ReferenceResult,
  SalesReference,
  TemplateInfo,
} from "@/lib/types";
import { isAction, track } from "@/lib/activity";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public errors: string[] = [],
    /** Código de negocio del backend (p. ej. «campaign_settings_changed»), si lo trae. */
    public code?: string,
  ) {
    super(message);
  }
}

/** Llama al backend FastAPI con el JWT de Supabase. El frontend nunca llama a la IA. */
export async function apiFetch<T>(path: string, token: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${env.apiUrl}${path}`, {
    ...init,
    headers: {
      ...init.headers,
      Authorization: `Bearer ${token}`,
      // Solo el JSON lo fija aquí; un archivo (subida de imagen) lleva el tipo que le pase quien llama.
      ...(typeof init.body === "string" ? { "Content-Type": "application/json" } : {}),
    },
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const detail = body?.detail;
    const errors: string[] = body?.errors ?? detail?.errors ?? [];
    const message = typeof detail === "string" ? detail : typeof detail?.message === "string" ? detail.message : response.statusText;
    throw new ApiError(response.status, message, errors, typeof detail?.code === "string" ? detail.code : undefined);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

async function token(): Promise<string> {
  const { data } = await createClient().auth.getSession();
  const access = data.session?.access_token;
  if (!access) throw new ApiError(401, "sin sesión");
  return access;
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const work = (async () => apiFetch<T>(path, await token(), init))();
  // Las acciones (todo lo que no es GET) encienden el indicador global «Procesando…».
  return isAction(init) ? track(work) : work;
}

/** Lo que hace falta para registrar un order bump como producto en Hotmart. */
export type BumpHotmart = {
  order: number;
  title: string;
  format: string;
  price: number | null;
  currency: string | null;
  checkout_text: string;
  description: string;
  image_urls: Record<string, string>;
};

export type OutlineRequest = {
  niche: string;
  problem: Problem;
  market: Market;
  main_format: string;
  extra_formats?: Format[];
  template_id: string;
  tone?: string | null;
  audience_override?: string | null;
  cover_art?: ArtChoice;
  cover_design?: CoverDesign;
  reference?: SalesReference;
};

/** Solo viajan los campos que cambian: omitir `tone` lo conserva, `null` lo borra. */
export type RemodelBody = {
  template_id?: string;
  tone?: string | null;
  audience_override?: string | null;
  formats?: Record<string, Format>;
  /** Otra portada: solo cambia la maquetación (no usa IA). */
  cover?: CoverSpec;
};

/** O un producto existente (con precio y urgencia reales opcionales) o un brief manual. */
export type BriefSource = {
  product_id?: string;
  brief?: AdBrief;
  price_text?: string;
  base_price_text?: string;
  real_urgency?: string;
};

export type BatchBody = BriefSource & {
  avatars: Avatar[];
  picks: AnglePick[];
  ratios: Ratio[];
  template_id?: string;
};

export type AdExport = { zip_url: string; csv_url: string; zip_name: string; images: number };

export const api = {
  proposeProblems: (niche: string, market: Market, reference?: SalesReference | null) =>
    call<{ problems: Problem[] }>("/problems", {
      method: "POST",
      body: JSON.stringify({ niche, market, ...(reference ? { reference } : {}) }),
    }),
  /** Lee una página de ventas (URL) o su texto pegado y la resume como inspiración. Usa IA. */
  analyzeReference: (body: { market: Market; url?: string; text?: string }) =>
    call<ReferenceResult>("/reference", { method: "POST", body: JSON.stringify(body) }),
  buildOutline: (body: OutlineRequest) =>
    call<{ product_id: string; outline: PackageOutline }>("/outline", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  saveOutline: (productId: string, outline: PackageOutline) =>
    call<PackageOutline>(`/products/${productId}/outline`, {
      method: "PUT",
      body: JSON.stringify(outline),
    }),
  generate: (productId: string) =>
    call<{ job_id: string }>(`/products/${productId}/generate`, { method: "POST" }),
  remodel: (productId: string, body: RemodelBody) =>
    call<{ product_id: string; job_id: string; plan: { generate: number; rerender: number } }>(
      `/products/${productId}/remodel`,
      { method: "POST", body: JSON.stringify(body) },
    ),
  duplicate: (productId: string, market: Market) =>
    call<{ product_id: string; job_id: string }>(`/products/${productId}/duplicate`, {
      method: "POST",
      body: JSON.stringify({ market }),
    }),
  regenerateItem: (productId: string, itemId: string) =>
    call<{ job_id: string }>(`/products/${productId}/items/${itemId}/regenerate`, { method: "POST" }),
  addCredit: (body: { kind: CreditKind; amount_usd: number; at: string | null; note: string | null }) =>
    call<{ id: number }>("/ai-credits", { method: "POST", body: JSON.stringify(body) }),
  deleteCredit: (id: number) => call<void>(`/ai-credits/${id}`, { method: "DELETE" }),
  integrations: () => call<Integrations>("/integrations"),
  saveIntegration: (provider: IntegrationProvider, values: Record<string, string>) =>
    call<IntegrationStatus>(`/integrations/${provider}`, { method: "PUT", body: JSON.stringify(values) }),
  /** Usa en este idioma el mismo token de Meta del otro (el valor nunca llega al navegador). */
  reuseMetaToken: (provider: "meta" | "meta_es") =>
    call<IntegrationStatus>(`/integrations/${provider}/reuse-token`, { method: "POST" }),
  disconnectIntegration: (provider: IntegrationProvider) => call<void>(`/integrations/${provider}`, { method: "DELETE" }),
  testIntegration: (provider: IntegrationProvider) =>
    call<{ ok: boolean; detail: string }>(`/integrations/${provider}/test`, { method: "POST" }),
  driveStatus: () => call<DriveStatus>("/storage/drive/status"),
  driveConnect: (locale: "es" | "pt") =>
    call<{ url: string }>("/storage/drive/connect", { method: "POST", body: JSON.stringify({ locale }) }),
  driveDisconnect: () => call<void>("/storage/drive", { method: "DELETE" }),
  driveSyncAll: () => call<{ products: number }>("/storage/drive/sync", { method: "POST" }),
  productDrive: (productId: string) => call<ProductDrive>(`/products/${productId}/drive`),
  productDriveSync: (productId: string) =>
    call<{ products: number }>(`/products/${productId}/drive/sync`, { method: "POST" }),
  setCover: (productId: string, cover: CoverSpec) =>
    call<CoverSpec>(`/products/${productId}/cover`, { method: "PUT", body: JSON.stringify(cover) }),
  /** El cuerpo es el archivo tal cual; el backend lo valida y lo guarda como JPEG limpio. */
  uploadCoverImage: (file: File) =>
    call<{ image_id: string; url: string; width: number; height: number }>("/cover-images", {
      method: "POST",
      body: file,
      headers: { "Content-Type": file.type || "application/octet-stream" },
    }),
  coverImageUrl: (imageId: string) => call<{ url: string }>(`/cover-images/${imageId}/url`),
  // ── Marca (logo + nombre) para la marca de agua de las imágenes ──
  brand: () => call<BrandSettings>("/brand"),
  saveBrand: (body: { name: string; watermark: boolean; style: WatermarkStyle }) =>
    call<BrandSettings>("/brand", { method: "PUT", body: JSON.stringify(body) }),
  uploadBrandLogo: (file: File) =>
    call<BrandSettings>("/brand/logo", {
      method: "POST",
      body: file,
      headers: { "Content-Type": file.type || "application/octet-stream" },
    }),
  deleteBrandLogo: () => call<BrandSettings>("/brand/logo", { method: "DELETE" }),
  /** Segunda imagen: el logo en versión para la marca de agua sin colores. */
  uploadBrandAltLogo: (file: File) =>
    call<BrandSettings>("/brand/logo/alt", {
      method: "POST",
      body: file,
      headers: { "Content-Type": file.type || "application/octet-stream" },
    }),
  deleteBrandAltLogo: () => call<BrandSettings>("/brand/logo/alt", { method: "DELETE" }),
  /** Muestra de un estilo con la paleta de la plantilla (SVG público). */
  artPreviewUrl: (style: string, templateId: string) =>
    `${env.apiUrl}/cover/art/${style}.svg?template=${encodeURIComponent(templateId)}&background=true`,
  // ── Creativos para Meta Ads ──
  adsBrief: (source: BriefSource) =>
    call<AdBrief>("/ads/brief", { method: "POST", body: JSON.stringify(source) }),
  adsAvatars: (source: BriefSource) =>
    call<{ brief: AdBrief; avatars: Avatar[] }>("/ads/avatars", {
      method: "POST",
      body: JSON.stringify(source),
    }),
  adsAngles: (source: BriefSource & { avatars: Avatar[]; count?: number }) =>
    call<{ available: AngleInfo[]; suggestions: AngleSuggestion[]; winners: string[] }>("/ads/angles", {
      method: "POST",
      body: JSON.stringify(source),
    }),
  adsCreateBatch: (body: BatchBody) =>
    call<{ batch_id: string; job_id: string }>("/ads/batches", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** `force` recompone también lo ya compuesto (p. ej. para ponerle foto de fondo a un lote anterior). */
  adsRender: (batchId: string, creativeIds: string[] = [], force = false) =>
    call<{ job_id: string }>(`/ads/batches/${batchId}/render`, {
      method: "POST",
      body: JSON.stringify({ creative_ids: creativeIds, force }),
    }),
  adsUrls: (batchId: string) => call<Record<string, string>>(`/ads/batches/${batchId}/urls`, { method: "POST" }),
  adsEdit: (
    creativeId: string,
    body: { image?: ImageCopy; ad?: AdCopy; stock_keywords?: string[]; scene?: string },
  ) =>
    call<CreativeRow>(`/ads/creatives/${creativeId}`, { method: "PUT", body: JSON.stringify(body) }),
  /** Paquete de imágenes para crear por tu cuenta (Pixabay + prompt de calidad). Sin IA. */
  adsImagePrompts: (batchId: string) => call<ImagePack>(`/ads/batches/${batchId}/image-prompts`),
  /** Imagen propia (subida con uploadCoverImage) de fondo en todos los formatos; null = foto automática. */
  /** Carga masiva: cada imagen propia (ya subida) va al formato indicado; recompone en un job. */
  /** `mode`: "replace" cambia el fondo de esos anuncios; "new" crea anuncios nuevos (mismo
   * texto, tu imagen) y deja los originales como están. */
  adsSetImages: (
    batchId: string,
    items: { creative_id: string; image_id: string }[],
    mode: "replace" | "new" = "replace",
  ) =>
    call<{ job_id: string }>(`/ads/batches/${batchId}/images`, {
      method: "PUT",
      body: JSON.stringify({ items, mode }),
    }),
  adsSetImage: (creativeId: string, imageId: string | null) =>
    call<CreativeRow>(`/ads/creatives/${creativeId}/image`, {
      method: "PUT",
      body: JSON.stringify({ image_id: imageId }),
    }),
  /** Nota del editor jefe (IA que mira el PDF) por pieza; las piezas sin revisión no vienen. */
  pieceReviews: (productId: string) => call<Record<string, PieceReviewRecord>>(`/products/${productId}/reviews`),
  adsRenderOne: (creativeId: string) =>
    call<CreativeRow>(`/ads/creatives/${creativeId}/render`, { method: "POST" }),
  adsDiscard: (creativeId: string) =>
    call<CreativeRow>(`/ads/creatives/${creativeId}/discard`, { method: "POST" }),
  adsExport: (batchId: string) => call<AdExport>(`/ads/batches/${batchId}/export`, { method: "POST" }),
  /** Video de motion graphics de un ángulo y avatar del lote (la IA escribe el guion una vez). */
  adsVideoCreate: (
    batchId: string,
    body: { angle: string; avatar: string; ratio: VideoRatio; creative_id?: string } & Partial<VideoLook>,
  ) =>
    call<{ video_id: string; job_id: string }>(`/ads/batches/${batchId}/videos`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  /** Vuelve a componer sin IA; con `look` cambia de motor o de estilo de Lemo. */
  adsVideoRender: (videoId: string, look?: VideoLook) =>
    call<{ video_id: string; job_id: string }>(`/ads/videos/${videoId}/render`, {
      method: "POST",
      ...(look ? { body: JSON.stringify(look) } : {}),
    }),
  adsVideoEngines: () => call<VideoEngines>("/ads/videos/engines"),
  adsVideoScript: (videoId: string, script: VideoScript) =>
    call<VideoRow>(`/ads/videos/${videoId}/script`, { method: "PUT", body: JSON.stringify(script) }),
  adsVideoUrl: (videoId: string) => call<{ url: string; thumb_url: string | null }>(`/ads/videos/${videoId}/url`),
  adsVideoDelete: (videoId: string) => call<void>(`/ads/videos/${videoId}`, { method: "DELETE" }),
  adsDrive: (batchId: string) => call<AdDrive>(`/ads/batches/${batchId}/drive`),
  adsDriveStart: (batchId: string) =>
    call<{ job_id: string }>(`/ads/batches/${batchId}/drive`, { method: "POST" }),
  pagesReference: (body: { market: Market; url?: string; text?: string }) =>
    call<TeardownResult>("/pages/reference", { method: "POST", body: JSON.stringify(body) }),
  pagesBrief: (productId: string) => call<PageBriefPreview>(`/pages/brief?product_id=${productId}`),
  pagesCreate: (body: PageInput) =>
    call<{ page_id: string; job_id: string }>("/pages", { method: "POST", body: JSON.stringify(body) }),
  // ── Redes sociales ──
  socialStatus: (market: Market) => call<SocialStatus>(`/social/status?market=${market}`),
  /** Escribe (IA) y compone las publicaciones; quedan en revisión. */
  socialCreate: (body: { product_id: string; image: number; carousel: number; reel: number; link_url?: string }) =>
    call<{ set_id: string; job_id: string }>("/social/sets", { method: "POST", body: JSON.stringify(body) }),
  socialUrls: (postId: string) => call<MediaUrls>(`/social/posts/${postId}/urls`),
  /** Editar el texto (sin IA). Si cambia lo que se ve, devuelve el job que recompone. */
  socialEdit: (postId: string, body: { caption?: string; hashtags?: string[] }) =>
    call<{ job_id: string | null }>(`/social/posts/${postId}`, { method: "PUT", body: JSON.stringify(body) }),
  socialRender: (postId: string) =>
    call<{ job_id: string | null }>(`/social/posts/${postId}/render`, { method: "POST" }),
  /** El OK del usuario: publicar ahora (`scheduled_at` nulo) o a esa hora, en las redes elegidas. */
  socialApprove: (postId: string, body: { instagram: boolean; facebook: boolean; scheduled_at: string | null }) =>
    call<{ status: string; scheduled_at?: string | null }>(`/social/posts/${postId}/approve`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  socialUnschedule: (postId: string) =>
    call<{ status: string }>(`/social/posts/${postId}/unschedule`, { method: "POST" }),
  socialDiscard: (postId: string) => call<{ status: string }>(`/social/posts/${postId}/discard`, { method: "POST" }),
  pagesState: (pageId: string) => call<{ working: boolean }>(`/pages/${pageId}/state`),
  pagesHtml: (pageId: string) => call<{ html: string; filename: string }>(`/pages/${pageId}/html`),
  pagesExport: (pageId: string) =>
    call<{ html: string; filename: string }>(`/pages/${pageId}/export`, { method: "POST" }),
  pagesLovable: (pageId: string) =>
    call<{ prompt: string; chars: number; link_ok: boolean }>(`/pages/${pageId}/lovable`),
  pagesEdit: (pageId: string, body: { content?: PageContent; checkout_url?: string; template_id?: string }) =>
    call<{ similarity: SimilarityReport }>(`/pages/${pageId}`, { method: "PUT", body: JSON.stringify(body) }),
  pagesRegenerate: (pageId: string) => call<{ job_id: string }>(`/pages/${pageId}/regenerate`, { method: "POST" }),
  pagesDelete: (pageId: string) => call<void>(`/pages/${pageId}`, { method: "DELETE" }),
  hotmartStatus: () =>
    call<{ configured: boolean; synced_at: string | null; last_error: string | null; count: number }>("/hotmart/status"),
  /** Los últimos `days` días o un rango de fechas `YYYY-MM-DD` (días completos, el final incluido). */
  hotmartSync: (range: number | { start: string; end: string } = 90) =>
    call<{ sales: number }>("/hotmart/sync", {
      method: "POST",
      body: JSON.stringify(typeof range === "number" ? { days: range } : range),
    }),
  /** Campañas de la cuenta de Meta con métricas del período (`query` = preset o since/until). */
  metaCampaigns: (market: Market, query: string, refresh = false) =>
    call<CampaignList>(`/ads/meta/campaigns?market=${market}&${query}${refresh ? "&refresh=true" : ""}`),
  metaCampaign: (market: Market, campaignId: string, query: string, refresh = false) =>
    call<CampaignDetail>(`/ads/meta/campaigns/${campaignId}?market=${market}&${query}${refresh ? "&refresh=true" : ""}`),
  /** Mockups de la portada (libro, tablet, celular, pack): URLs firmadas de PNG transparentes. */
  productCardImages: (ids: string[]) =>
    call<{ urls: Record<string, string> }>(`/products/card-images?ids=${encodeURIComponent(ids.join(","))}`),
  setProductCardImage: (productId: string, variant: "title" | "clean") =>
    call<{ url: string | null }>(`/products/${productId}/card-image`, { method: "PUT", body: JSON.stringify({ variant }) }),
  clearProductCardImage: (productId: string) =>
    call<{ url: string | null }>(`/products/${productId}/card-image`, { method: "DELETE" }),
  bumpsHotmart: (productId: string) => call<{ bumps: BumpHotmart[] }>(`/products/${productId}/order-bumps/hotmart`),
  bumpHotmartImage: (productId: string, order: number) =>
    call<{ urls: Record<string, string> }>(`/products/${productId}/order-bumps/${order}/hotmart-image`, {
      method: "POST",
    }),
  savedHotmartImage: (productId: string) =>
    call<{ urls: Record<string, string> }>(`/products/${productId}/hotmart-image`),
  savedMockups: (productId: string) => call<{ urls: Record<string, string> }>(`/products/${productId}/mockups`),
  savedCheckoutBanner: (productId: string) =>
    call<{ urls: Record<string, string> }>(`/products/${productId}/checkout-banner`),
  productCheckoutBanner: (productId: string) =>
    call<{ urls: Record<string, string> }>(`/products/${productId}/checkout-banner`, { method: "POST" }),
  productHotmartImage: (productId: string) =>
    call<{ urls: Record<string, string> }>(`/products/${productId}/hotmart-image`, { method: "POST" }),
  productMockups: (productId: string) =>
    call<{ urls: Record<string, string> }>(`/products/${productId}/mockups`, { method: "POST" }),
  /** Tipos de cambio a USD (unidades por dólar) por día y el último conocido. */
  hotmartRates: (days: string[], currencies: string[]) =>
    call<{ by_day: Record<string, Record<string, number>>; latest: Record<string, number> }>("/hotmart/rates", {
      method: "POST",
      body: JSON.stringify({ days, currencies }),
    }),
  hotmartLink: (hotmartProductId: number, productId: string | null) =>
    call<void>(`/hotmart/products/${hotmartProductId}/link`, {
      method: "PUT",
      body: JSON.stringify({ product_id: productId }),
    }),
  adsMetaStatus: (market: string) => call<MetaStatus>(`/ads/meta/status?market=${encodeURIComponent(market)}`),
  adsMeta: (batchId: string) => call<MetaBatch>(`/ads/batches/${batchId}/meta`),
  adsMetaPublish: (batchId: string, body: MetaPublishInput) =>
    call<{ job_id: string }>(`/ads/batches/${batchId}/meta`, { method: "POST", body: JSON.stringify(body) }),
  adsMetaPlan: (batchId: string, mode: BudgetMode) => call<MetaPlan>(`/ads/batches/${batchId}/meta/plan?mode=${mode}`),
  /** Cambia presupuestos u hora de inicio, o pausa las campañas ya creadas (nunca activa). */
  adsMetaEdit: (
    batchId: string,
    body: { daily_budget?: number; campaign_budgets?: number[]; start_time?: string; pause?: boolean },
  ) =>
    call<MetaBatch>(`/ads/batches/${batchId}/meta/campaign`, { method: "PUT", body: JSON.stringify(body) }),
  adsMetaSync: (batchId: string) =>
    call<{ job_id: string }>(`/ads/batches/${batchId}/meta/sync`, { method: "POST" }),
  adsSaveResult: (creativeId: string, body: ResultInput) =>
    call<{ saved: boolean }>(`/ads/creatives/${creativeId}/results`, { method: "PUT", body: JSON.stringify(body) }),
  adsDeleteResult: (resultId: string) => call<void>(`/ads/results/${resultId}`, { method: "DELETE" }),
  /** El cuerpo es el CSV de Ads Manager tal cual; el backend lo lee y lo empareja por nombre de archivo. */
  adsImportResults: (file: File) =>
    call<ImportReport>("/ads/results/import", {
      method: "POST",
      body: file,
      headers: { "Content-Type": file.type || "text/csv" },
    }),
  adsInsights: (filters: { market?: Market; niche?: string } = {}) => {
    const query = new URLSearchParams();
    if (filters.market) query.set("market", filters.market);
    if (filters.niche) query.set("niche", filters.niche);
    return call<Insights>(`/ads/insights${query.size ? `?${query}` : ""}`);
  },
  /** Hooks nuevos para un creativo ya probado. Usa IA. */
  adsIterate: (creativeId: string, count = 2) =>
    call<{ job_id: string }>(`/ads/creatives/${creativeId}/iterate`, {
      method: "POST",
      body: JSON.stringify({ count }),
    }),
  /** Otra plantilla o formato con el mismo texto. No usa IA. */
  adsVariant: (creativeId: string, body: { template_id?: string; ratio?: Ratio }) =>
    call<CreativeRow>(`/ads/creatives/${creativeId}/variant`, { method: "POST", body: JSON.stringify(body) }),
  /** Adapta el lote al otro mercado y lo planifica de nuevo. Usa IA. */
  adsDuplicate: (batchId: string, market: Market) =>
    call<{ batch_id: string; job_id: string }>(`/ads/batches/${batchId}/duplicate`, {
      method: "POST",
      body: JSON.stringify({ market }),
    }),
  adsImagesStatus: () =>
    call<{ providers: ImageProviderStatus[]; photo_templates: boolean }>("/ads/images/status"),
  adsTemplates: () =>
    call<{ templates: { id: string; uses_image: boolean }[]; ratios: { id: Ratio }[] }>("/ads/templates"),
  adsProofs: (productId?: string) =>
    call<Proof[]>(`/ads/proofs${productId ? `?product_id=${productId}` : ""}`),
  adsAddProof: (body: { kind: Proof["kind"]; text: string; author?: string | null; product_id?: string | null }) =>
    call<Proof>("/ads/proofs", { method: "POST", body: JSON.stringify(body) }),
  adsDeleteProof: (proofId: string) => call<void>(`/ads/proofs/${proofId}`, { method: "DELETE" }),
  /** Datos reales del paquete que aún no aprobaste ni descartaste (sin IA). */
  adsProofSuggestions: (productId: string) =>
    call<{ key: string; kind: Proof["kind"]; text: string }[]>(
      `/ads/proofs/suggestions?product_id=${encodeURIComponent(productId)}`,
    ),
  adsDismissProofSuggestion: (productId: string, text: string) =>
    call<void>("/ads/proofs/suggestions/dismiss", {
      method: "POST",
      body: JSON.stringify({ product_id: productId, text }),
    }),
  downloadUrl: (fileId: string) => call<{ url: string }>(`/files/${fileId}/download`),
  templates: async (): Promise<TemplateInfo[]> => {
    const response = await fetch(`${env.apiUrl}/templates`);
    if (!response.ok) throw new ApiError(response.status, response.statusText);
    return response.json();
  },
  previewUrl: (templateId: string) => `${env.apiUrl}/templates/${templateId}/preview.png`,
};

export type ImagePackItem = {
  number: number;
  group_id: string;
  creative_ids: Record<string, string>;
  angle: string;
  headline: string;
  scene: string;
  keywords: string[];
  own_image: boolean;
  pixabay: { keyword: string; url: string }[];
  prompts: Record<string, string>;
};

export type ImagePack = { items: ImagePackItem[]; text: string };

export type PieceReview = { score: number; issues: string[]; rewrite_instructions: string };
export type PieceReviewRecord = {
  first: PieceReview;
  second?: PieceReview;
  rewritten: boolean;
  final_score: number;
};

/** La marca del usuario: se estampa como marca de agua en las imágenes que crea la app. */
export type WatermarkStyle = "color" | "mono";

export interface BrandSettings {
  name: string;
  watermark: boolean;
  /** "color": pastilla oscura con el logo a color · "mono": blanco translúcido, sin fondo. */
  style: WatermarkStyle;
  logo_url: string | null;
  /** Segunda imagen (versión para marca de agua); la usa el estilo "mono" si existe. */
  alt_logo_url: string | null;
}

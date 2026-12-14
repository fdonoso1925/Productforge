import { Link } from "@/i18n/navigation";
import { readPages } from "@/lib/library";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { AdsWizard, type ProductOption } from "@/components/ads/ads-wizard";
import { createClient } from "@/lib/supabase/server";

export default async function NewAdBatchPage({ params, searchParams }: PageProps<"/[locale]/ads/new">) {
  const { locale } = await params;
  const { product } = await searchParams;
  setRequestLocale(locale);
  const supabase = await createClient();
  // Lectura directa con RLS: solo los paquetes propios que ya tienen contenido.
  const t = await getTranslations("workflow");
  const [products, auth] = await Promise.all([
    readPages<ProductOption>((start, end) => supabase.from("products")
      .select("id, title, niche, market, template_id", { count: "exact" })
      .in("status", ["ready", "error"]).order("created_at", { ascending: false })
      .order("id").range(start, end)),
    supabase.auth.getClaims(),
  ]);
  const owner = auth.data?.claims?.sub;
  if (!products || !owner) return <main role="alert" className="p-8">{t("failed")}</main>;
  if (product !== undefined && !products.some((p) => p.id === product)) {
    return <main className="p-8"><Link className="underline" href="/history">{t("unavailable")}</Link></main>;
  }
  const initialProductId = typeof product === "string" ? product : undefined;
  const draftKey = `ads:${owner}:${locale}:${initialProductId ?? "new"}`;
  return (
    <AdsWizard
      key={draftKey}
      draftKey={draftKey}
      products={products}
      initialProductId={initialProductId}
      defaultMarket={locale === "es" ? "es-LATAM" : "pt-BR"}
    />
  );
}

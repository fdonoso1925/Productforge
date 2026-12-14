import { getTranslations, setRequestLocale } from "next-intl/server";
import { Wizard } from "@/components/wizard/wizard";
import { createClient } from "@/lib/supabase/server";
import type { Niche } from "@/lib/types";

export default async function NewProductPage({ params }: PageProps<"/[locale]/new">) {
  const { locale } = await params;
  setRequestLocale(locale);
  const supabase = await createClient();
  // Lectura directa con RLS: el catálogo de nichos es visible para usuarios autenticados.
  const [catalog, auth] = await Promise.all([
    supabase.from("niches").select("id, slug, name, market").eq("active", true).order("sort_order"),
    supabase.auth.getClaims(),
  ]);
  const owner = auth.data?.claims?.sub;
  if (!owner || catalog.error) {
    const t = await getTranslations("workflow");
    return <main role="alert" className="p-8">{t("failed")}</main>;
  }
  const draftKey = `package:${owner}:${locale}`;
  return (
    <Wizard key={draftKey} draftKey={draftKey} niches={(catalog.data ?? []) as Niche[]}
      defaultMarket={locale === "es" ? "es-LATAM" : "pt-BR"} />
  );
}

import { setRequestLocale } from "next-intl/server";
import { SocialWizard } from "@/components/social/social-wizard";

export default async function NewSocialPage({ params, searchParams }: PageProps<"/[locale]/social/new">) {
  const { locale } = await params;
  const { product } = await searchParams;
  setRequestLocale(locale);
  // `?product=<id>`: viene de la pantalla del paquete.
  return <SocialWizard productId={typeof product === "string" ? product : undefined} />;
}

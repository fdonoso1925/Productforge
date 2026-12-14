import { redirect } from "@/i18n/navigation";

// Esta pantalla vive ahora en «Resultados» (una pestaña): se conserva el enlace viejo.
export default async function Page({ params }: PageProps<"/[locale]/ads/insights">) {
  const { locale } = await params;
  redirect({ href: "/results?tab=learning", locale });
}

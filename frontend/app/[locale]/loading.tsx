import { getTranslations } from "next-intl/server";
import { PageSkeleton } from "@/components/ui/skeleton";

// Se muestra apenas se navega a otra pantalla, mientras carga (convención loading.js de Next).
export default async function Loading() {
  const t = await getTranslations("common");
  return <PageSkeleton label={t("loading")} />;
}

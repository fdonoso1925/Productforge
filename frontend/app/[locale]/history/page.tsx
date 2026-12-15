import { setRequestLocale } from "next-intl/server";
import { HistoryView } from "@/components/history/history-view";

export default async function HistoryPage({ params, searchParams }: PageProps<"/[locale]/history">) {
  const { locale } = await params;
  const { q } = await searchParams;
  setRequestLocale(locale);
  // `?q=` viene del buscador global.
  return <HistoryView initialQuery={typeof q === "string" ? q.slice(0, 80) : ""} />;
}

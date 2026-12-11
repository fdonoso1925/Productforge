import { getTranslations, setRequestLocale } from "next-intl/server";
import { DashboardView } from "@/components/ads/dashboard-view";
import { InsightsView } from "@/components/ads/insights-view";
import { CampaignsView } from "@/components/campaigns/campaigns-view";
import { HotmartDashboard } from "@/components/hotmart/hotmart-dashboard";
import { Link } from "@/i18n/navigation";

// «Resultados»: las cuatro miradas a los números en un solo lugar, una pestaña cada una.
const TABS = ["campaigns", "sales", "profit", "learning"] as const;
type Tab = (typeof TABS)[number];

export default async function ResultsPage({ params, searchParams }: PageProps<"/[locale]/results">) {
  const { locale } = await params;
  setRequestLocale(locale);
  const { tab } = await searchParams;
  const active: Tab = TABS.find((t) => t === tab) ?? "campaigns";
  const t = await getTranslations("results");

  return (
    <div className="flex flex-1 flex-col">
      <div className="mx-auto w-full max-w-6xl px-5 pt-4 md:pt-8">
        <h1 className="sr-only">{t("title")}</h1>
        <nav aria-label={t("title")} className="-mx-5 flex gap-2 overflow-x-auto px-5 pb-1 md:mx-0 md:px-0">
          {TABS.map((key) => (
            <Link
              key={key}
              href={`/results?tab=${key}`}
              aria-current={key === active ? "page" : undefined}
              className={`flex h-10 shrink-0 items-center rounded-full border px-4 text-sm font-semibold transition-colors ${
                key === active ? "border-primary bg-primary text-primary-foreground" : "border-border bg-card hover:border-primary/70"
              }`}
            >
              {t(`tabs.${key}`)}
            </Link>
          ))}
        </nav>
      </div>
      {active === "campaigns" && <CampaignsView />}
      {active === "sales" && <HotmartDashboard />}
      {active === "profit" && <DashboardView />}
      {active === "learning" && <InsightsView />}
    </div>
  );
}

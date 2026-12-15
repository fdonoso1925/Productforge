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
      <div className="mx-auto flex w-full max-w-6xl flex-col gap-5 px-5 pt-7 md:px-10 md:pt-10">
        <div>
          <h1 className="text-[28px] leading-tight font-semibold md:text-[32px]">{t("title")}</h1>
          <p className="mt-1 text-[15px] text-muted-foreground">{t("subtitle")}</p>
        </div>
        <nav aria-label={t("title")} className="-mx-5 flex gap-1 overflow-x-auto border-b px-5 md:mx-0 md:px-0">
          {TABS.map((key) => (
            <Link
              key={key}
              href={`/results?tab=${key}`}
              aria-current={key === active ? "page" : undefined}
              className={`-mb-px flex h-11 shrink-0 items-center border-b-2 px-3.5 text-sm font-semibold transition-colors duration-200 ${
                key === active ? "border-primary text-foreground" : "border-transparent text-muted-foreground hover:border-border hover:text-foreground"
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

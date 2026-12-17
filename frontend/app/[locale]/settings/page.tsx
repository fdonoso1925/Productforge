import { getTranslations, setRequestLocale } from "next-intl/server";
import { AppearanceCard } from "@/components/settings/appearance-card";
import { BrandCard } from "@/components/settings/brand-card";
import { CreditsCard } from "@/components/settings/credits-card";
import { DriveCard, type Outcome } from "@/components/settings/drive-card";
import { IntegrationsSection } from "@/components/settings/integrations";
import { SignOutButton } from "../sign-out-button";

const OUTCOMES: Outcome[] = ["connected", "denied", "error"];

export default async function SettingsPage({ params, searchParams }: PageProps<"/[locale]/settings">) {
  const { locale } = await params;
  setRequestLocale(locale);
  const { drive } = await searchParams;
  const t = await getTranslations("settings");
  const th = await getTranslations("home");
  // Solo se aceptan los tres valores conocidos: el parámetro viene de la URL.
  const outcome = OUTCOMES.find((o) => o === drive) ?? null;

  return (
    <main className="mx-auto flex w-full min-w-0 max-w-4xl flex-1 flex-col gap-6 px-5 py-7 md:px-10 md:py-10">
      <header>
        <h1 className="text-[28px] leading-tight font-semibold md:text-[32px]">{t("title")}</h1>
        <p className="mt-1 text-[15px] text-muted-foreground">{t("subtitle")}</p>
      </header>
      <AppearanceCard />
      <BrandCard />
      <CreditsCard />
      <DriveCard outcome={outcome} />
      <IntegrationsSection />
      <section className="glass flex items-center justify-between gap-4 rounded-2xl p-5">
        <p className="text-sm text-muted-foreground">{t("signOutHint")}</p>
        <SignOutButton label={th("signOut")} />
      </section>
    </main>
  );
}

import { Sparkles } from "lucide-react";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { LocaleSwitch } from "@/components/locale-switch";
import { Link } from "@/i18n/navigation";
import { env } from "@/lib/env";

type Section = { title: string; items: string[] };

export default async function PrivacyPage({ params }: PageProps<"/[locale]/privacy">) {
  const { locale } = await params;
  setRequestLocale(locale);
  const t = await getTranslations("privacy");
  const tApp = await getTranslations("app");
  const sections = t.raw("sections") as Section[];

  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col gap-6 px-5 py-12 md:py-16">
      <header className="flex flex-col gap-2">
        <Link href="/" className="mb-4 flex w-fit items-center gap-2.5 font-heading text-[17px] font-bold">
          <span className="grid size-9 place-items-center rounded-xl bg-gradient-primary text-white shadow-glow" aria-hidden>
            <Sparkles className="size-[18px]" />
          </span>
          {tApp("name")}
        </Link>
        <h1 className="text-[28px] leading-tight font-semibold md:text-[32px]">{t("title")}</h1>
        <p className="text-sm text-muted-foreground">{t("updated")}</p>
        <p className="mt-2">{t("intro")}</p>
        {env.contactEmail && <p className="text-sm">{t("contact", { email: env.contactEmail })}</p>}
      </header>
      {sections.map((section) => (
        <section key={section.title} className="glass flex flex-col gap-3 rounded-2xl p-5 md:p-6">
          <h2 className="text-lg font-semibold">{section.title}</h2>
          <ul className="flex list-disc flex-col gap-2 pl-5 text-[15px] leading-relaxed text-muted-foreground marker:text-brand">
            {section.items.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </section>
      ))}
      <footer className="flex items-center justify-between pt-2 text-sm">
        <Link href="/" className="font-semibold text-brand underline-offset-4 hover:underline">
          {t("back")}
        </Link>
        <LocaleSwitch />
      </footer>
    </main>
  );
}

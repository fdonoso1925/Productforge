import { Gauge, Layers, Megaphone, Sparkles } from "lucide-react";
import { getTranslations, setRequestLocale } from "next-intl/server";
import { LocaleSwitch } from "@/components/locale-switch";
import { Link } from "@/i18n/navigation";
import { safeNextPath } from "@/lib/redirect";
import { PasswordForm } from "./password-form";

const BENEFITS = [
  { key: "benefit1", icon: Layers },
  { key: "benefit2", icon: Megaphone },
  { key: "benefit3", icon: Gauge },
] as const;

export default async function LoginPage({ params, searchParams }: PageProps<"/[locale]/login">) {
  const { locale } = await params;
  setRequestLocale(locale);
  const { next } = await searchParams;
  const t = await getTranslations("login");
  const tApp = await getTranslations("app");

  return (
    <main className="grid min-h-dvh flex-1 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.05fr)]">
      {/* Formulario */}
      <section className="flex flex-col px-6 py-8 sm:px-12">
        <div className="flex items-center gap-2.5 font-heading text-[17px] font-bold">
          <span className="grid size-9 place-items-center rounded-xl bg-gradient-primary text-white shadow-glow" aria-hidden>
            <Sparkles className="size-[18px]" />
          </span>
          {tApp("name")}
        </div>
        <div className="mx-auto flex w-full max-w-[400px] flex-1 flex-col justify-center gap-8 py-12">
          <div className="flex flex-col gap-2">
            <h1 className="text-[28px] leading-tight font-semibold md:text-[32px]">{t("title")}</h1>
            <p className="text-[15px] text-muted-foreground">{t("subtitle")}</p>
          </div>
          <PasswordForm next={safeNextPath(typeof next === "string" ? next : null, `/${locale}`)} />
        </div>
        <div className="flex items-center gap-5 text-sm">
          <LocaleSwitch />
          <Link href="/privacy" className="text-muted-foreground underline-offset-4 hover:text-foreground hover:underline">
            {t("privacy")}
          </Link>
        </div>
      </section>

      {/* Panel de valor */}
      <section className="aurora-panel relative hidden overflow-hidden lg:flex" aria-label={t("panelLabel")}>
        <div
          aria-hidden
          className="absolute inset-0 opacity-[0.12] [background-image:linear-gradient(rgb(255_255_255/0.6)_1px,transparent_1px),linear-gradient(90deg,rgb(255_255_255/0.6)_1px,transparent_1px)] [background-size:48px_48px] [mask-image:radial-gradient(ellipse_at_center,black,transparent_75%)]"
        />
        <div className="relative m-auto flex max-w-[480px] flex-col gap-10 px-12 text-white">
          <div className="flex flex-col gap-4">
            <span className="w-fit rounded-full border border-white/25 bg-white/10 px-3 py-1 text-xs font-semibold tracking-wide backdrop-blur">
              {t("eyebrow")}
            </span>
            <p className="font-heading text-[34px] leading-[1.15] font-semibold tracking-tight">{t("headline")}</p>
            <p className="text-[15px] leading-relaxed text-white/80">{tApp("tagline")}</p>
          </div>
          <ul className="flex flex-col gap-4">
            {BENEFITS.map(({ key, icon: Icon }) => (
              <li key={key} className="flex items-start gap-3.5 rounded-2xl border border-white/15 bg-white/[0.07] p-4 backdrop-blur-md">
                <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-white/15" aria-hidden>
                  <Icon className="size-5" />
                </span>
                <span className="flex flex-col gap-0.5">
                  <span className="text-[15px] font-semibold">{t(`${key}.title`)}</span>
                  <span className="text-sm leading-snug text-white/75">{t(`${key}.text`)}</span>
                </span>
              </li>
            ))}
          </ul>
        </div>
      </section>
    </main>
  );
}

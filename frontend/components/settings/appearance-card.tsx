"use client";

import { Moon, Palette, Sun } from "lucide-react";
import { useTranslations } from "next-intl";
import { useTheme } from "@/components/shell/user-menu";
import { LocaleSwitch } from "@/components/locale-switch";
import { setTheme } from "@/lib/theme";

/** Tema (oscuro / claro) e idioma de la interfaz. Se guardan en este navegador. */
export function AppearanceCard() {
  const t = useTranslations("settings.appearance");
  const theme = useTheme();
  const options = [
    { key: "dark", label: t("dark"), icon: Moon },
    { key: "light", label: t("light"), icon: Sun },
  ] as const;
  return (
    <section className="glass flex flex-col gap-5 rounded-2xl p-5 md:p-6" aria-labelledby="appearance-title">
      <div className="flex items-start gap-3">
        <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-primary/12 text-brand" aria-hidden>
          <Palette className="size-5" />
        </span>
        <div>
          <h2 id="appearance-title" className="font-heading text-lg font-semibold">{t("title")}</h2>
          <p className="text-sm text-muted-foreground">{t("hint")}</p>
        </div>
      </div>
      <div role="radiogroup" aria-label={t("theme")} className="grid max-w-md grid-cols-2 gap-3">
        {options.map((o) => {
          const selected = theme === o.key;
          return (
            <button
              key={o.key}
              type="button"
              role="radio"
              aria-checked={selected}
              onClick={() => setTheme(o.key)}
              className={`flex items-center gap-3 rounded-xl border p-3.5 text-left text-sm font-semibold transition-[border-color,background-color] duration-200 ${
                selected ? "border-primary bg-primary/10 ring-2 ring-primary/25" : "bg-card hover:border-primary/40"
              }`}
            >
              <span
                className={`grid size-9 place-items-center rounded-lg ${o.key === "dark" ? "bg-[#0b1020] text-[#a894ff]" : "bg-[#f5f6fb] text-[#5536e0]"} border`}
                aria-hidden
              >
                <o.icon className="size-4" />
              </span>
              {o.label}
            </button>
          );
        })}
      </div>
      <div className="flex items-center justify-between gap-3 border-t pt-4 text-sm">
        <span className="text-muted-foreground">{t("language")}</span>
        <LocaleSwitch />
      </div>
    </section>
  );
}

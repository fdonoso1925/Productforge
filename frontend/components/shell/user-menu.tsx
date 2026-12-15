"use client";

import { Menu } from "@base-ui/react/menu";
import { ChevronsUpDown, Languages, LogOut, Moon, Settings, Shield, Sun } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState, useSyncExternalStore } from "react";
import { cn } from "cn";
import { Link, usePathname, useRouter } from "@/i18n/navigation";
import { createClient } from "@/lib/supabase/client";
import { getTheme, setTheme, subscribePrefs } from "@/lib/theme";

const ITEM =
  "flex w-full cursor-pointer items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm outline-none select-none data-highlighted:bg-muted [&_svg]:size-4 [&_svg]:text-muted-foreground";

export function useTheme() {
  return useSyncExternalStore(subscribePrefs, getTheme, () => "dark" as const);
}

/** Botón de tema (sol / luna). */
export function ThemeToggle({ className }: { className?: string }) {
  const t = useTranslations("shell");
  const theme = useTheme();
  const next = theme === "dark" ? "light" : "dark";
  return (
    <button
      type="button"
      onClick={() => setTheme(next)}
      aria-label={next === "light" ? t("themeLight") : t("themeDark")}
      title={next === "light" ? t("themeLight") : t("themeDark")}
      className={cn(
        "grid size-9 place-items-center rounded-lg text-muted-foreground transition-colors hover:bg-muted hover:text-foreground",
        className,
      )}
    >
      {theme === "dark" ? <Sun className="size-[18px]" aria-hidden /> : <Moon className="size-[18px]" aria-hidden />}
    </button>
  );
}

/** Avatar con el email de la sesión y un menú: ajustes, idioma, tema, privacidad y salir. */
export function UserMenu({ collapsible }: { collapsible: boolean }) {
  const t = useTranslations("shell");
  const tc = useTranslations("common");
  const tl = useTranslations("locale");
  const locale = useLocale();
  const pathname = usePathname();
  const router = useRouter();
  const theme = useTheme();
  const [email, setEmail] = useState("");

  useEffect(() => {
    let alive = true;
    void createClient()
      .auth.getSession()
      .then(({ data }) => alive && setEmail(data.session?.user.email ?? ""));
    return () => {
      alive = false;
    };
  }, []);

  const name = email.split("@")[0] ?? "";
  const initials = (name.split(/[._\-+\d]+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("") || "·").toUpperCase();

  async function signOut() {
    // Solo este navegador: el cierre global desconectaría también tus otros dispositivos.
    await createClient().auth.signOut({ scope: "local" });
    router.replace("/login");
    router.refresh();
  }

  return (
    <Menu.Root>
      <Menu.Trigger
        aria-label={t("account")}
        className={cn(
          "flex w-full items-center gap-2.5 rounded-xl p-1.5 text-left transition-colors hover:bg-muted data-popup-open:bg-muted",
          collapsible && "collapsed:justify-center",
        )}
      >
        <span className="grid size-9 shrink-0 place-items-center rounded-full bg-gradient-accent text-[13px] font-bold text-white" aria-hidden>
          {initials}
        </span>
        <span className={cn("flex min-w-0 flex-1 flex-col", collapsible && "collapsed:hidden")}>
          <span className="truncate text-sm font-semibold">{name || t("account")}</span>
          <span className="truncate text-xs text-muted-foreground">{email}</span>
        </span>
        <ChevronsUpDown className={cn("size-4 shrink-0 text-muted-foreground", collapsible && "collapsed:hidden")} aria-hidden />
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Positioner side="top" align="start" sideOffset={8} className="z-[60]">
          <Menu.Popup className="w-60 origin-[var(--transform-origin)] rounded-xl border bg-popover p-1.5 text-popover-foreground shadow-pop outline-none transition-[scale,opacity] duration-150 data-ending-style:scale-95 data-ending-style:opacity-0 data-starting-style:scale-95 data-starting-style:opacity-0">
            <Menu.LinkItem render={<Link href="/settings" />} className={ITEM}>
              <Settings aria-hidden />
              {tc("settings")}
            </Menu.LinkItem>
            <Menu.LinkItem render={<Link href={pathname} locale={locale === "es" ? "pt" : "es"} />} className={ITEM}>
              <Languages aria-hidden />
              {tl("switch")}
            </Menu.LinkItem>
            <Menu.Item className={ITEM} closeOnClick={false} onClick={() => setTheme(theme === "dark" ? "light" : "dark")}>
              {theme === "dark" ? <Sun aria-hidden /> : <Moon aria-hidden />}
              {theme === "dark" ? t("themeLight") : t("themeDark")}
            </Menu.Item>
            <Menu.LinkItem render={<Link href="/privacy" />} className={ITEM}>
              <Shield aria-hidden />
              {t("privacy")}
            </Menu.LinkItem>
            <Menu.Separator className="mx-1 my-1 h-px bg-border" />
            <Menu.Item className={cn(ITEM, "text-destructive [&_svg]:text-destructive")} onClick={() => void signOut()}>
              <LogOut aria-hidden />
              {t("signOut")}
            </Menu.Item>
          </Menu.Popup>
        </Menu.Positioner>
      </Menu.Portal>
    </Menu.Root>
  );
}

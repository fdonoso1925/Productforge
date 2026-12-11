"use client";

import { BarChart3, FileText, History, Home, type LucideIcon, Megaphone, MoreHorizontal, PackagePlus, Plus, Settings, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";
import { LocaleSwitch } from "@/components/locale-switch";
import { useLinkStatus } from "next/link";
import { ActivityIndicator } from "@/components/shell/activity-indicator";
import { Link, usePathname } from "@/i18n/navigation";
import { SignOutButton } from "@/app/[locale]/sign-out-button";

const PUBLIC = /^\/(login|privacy)\/?$/;

type Tab = { href: string; label: string; icon: LucideIcon; active: boolean };

/**
 * Marco de la app (diseño «Biblioteca nocturna»): sidebar de 220 px en escritorio, tab bar de 84 px con «+»
 * central en móvil. El botón «+» abre un menú (escritorio) o una hoja inferior (móvil) con lo que
 * se puede crear. Login y privacidad se muestran sin marco.
 */
export function AppShell({ children }: { children: React.ReactNode }) {
  const t = useTranslations("shell");
  const tc = useTranslations("common");
  const th = useTranslations("home");
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  // Hoja «Más» del móvil: las secciones que no caben en la barra inferior.
  const [more, setMore] = useState(false);
  const [lastPath, setLastPath] = useState(pathname);
  const firstOption = useRef<HTMLAnchorElement>(null);

  // Cerrar el menú al navegar (se ajusta durante el render, sin efecto).
  if (lastPath !== pathname) {
    setLastPath(pathname);
    setOpen(false);
    setMore(false);
  }

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open]);

  useEffect(() => {
    if (!more) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setMore(false);
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [more]);

  if (PUBLIC.test(pathname)) return <>{children}</>;

  const tabs: Tab[] = [
    { href: "/", label: tc("home"), icon: Home, active: pathname === "/" },
    { href: "/history", label: tc("history"), icon: History, active: pathname.startsWith("/history") },
    { href: "/ads", label: t("createAds"), icon: Megaphone, active: pathname.startsWith("/ads") },
    { href: "/pages", label: t("pages"), icon: FileText, active: pathname.startsWith("/pages") },
    { href: "/results", label: t("results"), icon: BarChart3, active: pathname.startsWith("/results") },
    { href: "/settings", label: tc("settings"), icon: Settings, active: pathname.startsWith("/settings") },
  ];
  // Móvil: Inicio, Historial, «+», Anuncios y «Más» (Páginas, Resultados y Ajustes).
  const moreTabs = tabs.slice(3);

  const options = [
    { href: "/new", title: t("createPackage"), hint: t("createPackageHint"), icon: PackagePlus, accent: false },
    { href: "/pages/new", title: t("createPage"), hint: t("createPageHint"), icon: FileText, accent: false },
    { href: "/ads/new", title: t("createAds"), hint: t("createAdsHint"), icon: Megaphone, accent: true },
  ];

  const menu = (
    <ul className="flex flex-col gap-2.5">
      {options.map((o, i) => (
        <li key={o.href}>
          <Link
            href={o.href}
            ref={i === 0 ? firstOption : undefined}
            className={`flex items-center gap-3 rounded-[18px] p-4 text-left ${
              o.accent ? "bg-primary text-primary-foreground hover:bg-[#ffd98f]" : "glass text-foreground hover:border-primary/45"
            }`}
          >
            <o.icon className="size-5 shrink-0" aria-hidden />
            <span className="flex min-w-0 flex-col">
              <span className="text-base font-bold">{o.title}</span>
              <span className={`text-[13px] ${o.accent ? "" : "text-muted-foreground"}`}>{o.hint}</span>
            </span>
            <PendingDot />
          </Link>
        </li>
      ))}
    </ul>
  );

  return (
    <>
      <ActivityIndicator />
      {/* Sidebar (escritorio) */}
      <aside className="fixed inset-y-0 left-0 z-20 hidden w-[220px] flex-col gap-1.5 border-r bg-sidebar px-3.5 py-5 backdrop-blur-xl md:flex">
        <div className="flex items-center gap-2.5 px-2.5 pb-4 font-heading text-xl font-semibold">
          <span className="grid size-9 shrink-0 place-items-center rounded-[11px] bg-gradient-to-br from-primary to-[#a98bff] text-primary-foreground">
            <span aria-hidden className="font-heading text-xl leading-none font-bold">A</span>
          </span>
          {t("brand")}
        </div>
        <div className="relative mb-3">
          <button
            type="button"
            onClick={() => setOpen((v) => !v)}
            aria-expanded={open}
            aria-haspopup="dialog"
            className="flex h-[46px] w-full items-center justify-center gap-2 rounded-full bg-primary text-[15px] font-semibold text-primary-foreground shadow-[0_0_30px_rgb(245_199_107/0.25)] hover:bg-[#ffd98f]"
          >
            <Plus className="size-4" aria-hidden />
            {t("create")}
          </button>
          {open && (
            <div
              role="dialog"
              aria-label={t("createTitle")}
              className="absolute top-14 left-0 z-40 hidden w-[320px] rounded-[22px] border bg-popover p-3 shadow-2xl md:block"
            >
              <p className="px-1 pb-2.5 font-heading text-lg font-semibold tracking-tight">{t("createTitle")}</p>
              {menu}
            </div>
          )}
        </div>
        <nav aria-label={t("main")} className="flex flex-col gap-1.5">
          {tabs.map((tab) => (
            <Link
              key={tab.href}
              href={tab.href}
              aria-current={tab.active ? "page" : undefined}
              className={`flex items-center gap-2.5 rounded-xl p-3 text-[15px] font-bold ${
                tab.active ? "bg-accent text-foreground" : "text-muted-foreground hover:text-primary"
              }`}
            >
              <tab.icon className={`size-[18px] ${tab.active ? "text-lavender" : ""}`} aria-hidden />
              {tab.label}
              <PendingDot />
            </Link>
          ))}
        </nav>
        <div className="mt-auto flex items-center justify-between gap-2 px-1">
          <LocaleSwitch />
          <SignOutButton label={th("signOut")} />
        </div>
      </aside>
      {/* El velo va POR DEBAJO del sidebar (z-20): el menú vive dentro del sidebar y, si el velo
          lo tapara, cada clic en una opción cerraría el menú sin llegar al enlace. */}
      {open && <div className="fixed inset-0 z-10 hidden bg-black/40 md:block" onClick={() => setOpen(false)} aria-hidden />}

      <div className="flex min-w-0 flex-1 flex-col pb-[84px] md:pb-0 md:pl-[220px]">{children}</div>

      {/* Tab bar (móvil) */}
      <nav
        aria-label={t("main")}
        className="fixed inset-x-0 bottom-0 z-20 grid h-[84px] grid-cols-5 items-start border-t bg-popover/85 px-1 pt-2 backdrop-blur-xl md:hidden"
      >
        {[tabs[0], tabs[1]].map((tab) => (
          <TabLink key={tab.href} tab={tab} />
        ))}
        <div className="flex justify-center">
          <button
            type="button"
            onClick={() => setOpen(true)}
            aria-label={t("create")}
            aria-haspopup="dialog"
            className="-mt-[18px] flex size-[54px] items-center justify-center rounded-full border-4 border-[#141842] bg-primary text-primary-foreground shadow-[0_0_30px_rgb(245_199_107/0.35)]"
          >
            <Plus className="size-7" aria-hidden />
          </button>
        </div>
        <TabLink tab={tabs[2]} />
        <button
          type="button"
          onClick={() => setMore(true)}
          aria-haspopup="dialog"
          aria-expanded={more}
          className={`flex flex-col items-center gap-1 rounded-xl px-1 py-1.5 text-xs font-bold ${
            moreTabs.some((x) => x.active) ? "text-foreground" : "text-muted-foreground hover:text-foreground"
          }`}
        >
          <MoreHorizontal className={`size-5 ${moreTabs.some((x) => x.active) ? "text-primary" : ""}`} aria-hidden />
          <span className="max-w-full truncate">{t("more")}</span>
        </button>
      </nav>

      {/* Hoja «Más» (móvil) */}
      {more && (
        <div className="md:hidden">
          <div className="fixed inset-0 z-40 bg-black/60" onClick={() => setMore(false)} aria-hidden />
          <div
            role="dialog"
            aria-modal="true"
            aria-label={t("more")}
            className="fixed inset-x-0 bottom-0 z-50 rounded-t-[28px] border-t bg-popover px-5 pt-3 pb-9"
          >
            <div className="mx-auto mb-4 h-1 w-10 rounded-full bg-input" aria-hidden />
            <div className="mb-3.5 flex items-center justify-between">
              <p className="font-heading text-[22px] font-semibold tracking-tight">{t("more")}</p>
              <button
                type="button"
                onClick={() => setMore(false)}
                aria-label={t("close")}
                className="flex size-10 items-center justify-center rounded-full glass"
              >
                <X className="size-4" aria-hidden />
              </button>
            </div>
            <ul className="flex flex-col gap-2.5">
              {moreTabs.map((tab) => (
                <li key={tab.href}>
                  <Link
                    href={tab.href}
                    aria-current={tab.active ? "page" : undefined}
                    className={`flex items-center gap-3 rounded-[18px] p-4 text-base font-bold ${
                      tab.active ? "bg-accent text-foreground" : "glass text-foreground hover:border-primary/45"
                    }`}
                  >
                    <tab.icon className="size-5 shrink-0" aria-hidden />
                    {tab.label}
                    <PendingDot />
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}

      {/* Hoja inferior (móvil) */}
      {open && (
        <div className="md:hidden">
          <div className="fixed inset-0 z-40 bg-black/60" onClick={() => setOpen(false)} aria-hidden />
          <div
            role="dialog"
            aria-modal="true"
            aria-label={t("createTitle")}
            className="fixed inset-x-0 bottom-0 z-50 rounded-t-[28px] border-t bg-popover px-5 pt-3 pb-9"
          >
            <div className="mx-auto mb-4 h-1 w-10 rounded-full bg-input" aria-hidden />
            <div className="mb-3.5 flex items-center justify-between">
              <p className="font-heading text-[22px] font-semibold tracking-tight">{t("createTitle")}</p>
              <button
                type="button"
                onClick={() => setOpen(false)}
                aria-label={t("close")}
                className="flex size-10 items-center justify-center rounded-full glass"
              >
                <X className="size-4" aria-hidden />
              </button>
            </div>
            {menu}
          </div>
        </div>
      )}
    </>
  );
}

/** Ruedita junto al enlace mientras se abre esa pantalla (va dentro del <Link>). */
function PendingDot() {
  const { pending } = useLinkStatus();
  return pending ? (
    <span className="ml-auto size-3.5 shrink-0 animate-spin rounded-full border-2 border-current border-t-transparent" aria-hidden />
  ) : null;
}

function TabLink({ tab }: { tab: Tab }) {
  return (
    <Link
      href={tab.href}
      aria-current={tab.active ? "page" : undefined}
      className={`flex flex-col items-center gap-1 rounded-xl px-1 py-1.5 text-xs font-bold ${
        tab.active ? "text-foreground" : "text-muted-foreground hover:text-foreground"
      }`}
    >
      <tab.icon className={`size-5 ${tab.active ? "text-primary" : ""}`} aria-hidden />
      <span className="max-w-full truncate">{tab.label}</span>
    </Link>
  );
}

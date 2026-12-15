"use client";

import { Menu } from "@base-ui/react/menu";
import {
  BarChart3,
  ChevronDown,
  FileText,
  History,
  Home,
  type LucideIcon,
  Megaphone,
  PackagePlus,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Settings,
  Share2,
  Sparkles,
} from "lucide-react";
import { useTranslations } from "next-intl";
import { useLinkStatus } from "next/link";
import { useEffect, useState, useSyncExternalStore } from "react";
import { cn } from "cn";
import { Tip } from "@/components/ui/tooltip";
import { Link, usePathname } from "@/i18n/navigation";
import { formatUsd } from "@/lib/ai-cost";
import { createClient } from "@/lib/supabase/client";
import { getCollapsed, setCollapsed, subscribePrefs } from "@/lib/theme";
import { UserMenu } from "./user-menu";

export type NavItem = { href: string; label: string; icon: LucideIcon; active: boolean };

/** Secciones del menú, en el orden de siempre. */
export function useNavItems(): NavItem[] {
  const t = useTranslations("shell");
  const tc = useTranslations("common");
  const pathname = usePathname();
  return [
    { href: "/", label: tc("home"), icon: Home, active: pathname === "/" },
    { href: "/history", label: tc("history"), icon: History, active: pathname.startsWith("/history") || pathname.startsWith("/products") },
    { href: "/ads", label: t("createAds"), icon: Megaphone, active: pathname.startsWith("/ads") },
    { href: "/pages", label: t("pages"), icon: FileText, active: pathname.startsWith("/pages") },
    { href: "/social", label: t("social"), icon: Share2, active: pathname.startsWith("/social") },
    { href: "/results", label: t("results"), icon: BarChart3, active: pathname.startsWith("/results") },
    { href: "/settings", label: tc("settings"), icon: Settings, active: pathname.startsWith("/settings") },
  ];
}

/** Lo que se puede crear desde el «+» (paquete, página, anuncios y publicaciones). */
export function useCreateOptions() {
  const t = useTranslations("shell");
  return [
    { href: "/new", title: t("createPackage"), hint: t("createPackageHint"), icon: PackagePlus },
    { href: "/pages/new", title: t("createPage"), hint: t("createPageHint"), icon: FileText },
    { href: "/ads/new", title: t("createAds"), hint: t("createAdsHint"), icon: Megaphone },
    { href: "/social/new", title: t("createSocial"), hint: t("createSocialHint"), icon: Share2 },
  ];
}

/** Ruedita junto al enlace mientras se abre esa pantalla (va dentro del <Link>). */
export function PendingDot() {
  const { pending } = useLinkStatus();
  return pending ? (
    <span className="ml-auto size-3.5 shrink-0 animate-spin rounded-full border-2 border-current border-t-transparent" aria-hidden />
  ) : null;
}

export function Logo({ collapsible }: { collapsible: boolean }) {
  const t = useTranslations("shell");
  return (
    <Link href="/" className="flex items-center gap-2.5 rounded-lg px-1.5 py-1 font-heading text-[17px] font-bold tracking-tight">
      <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-gradient-primary text-white shadow-glow" aria-hidden>
        <Sparkles className="size-[18px]" />
      </span>
      <span className={cn("truncate", collapsible && "collapsed:sr-only")}>{t("brand")}</span>
    </Link>
  );
}

/**
 * Contenido del menú lateral. En escritorio es colapsable (260 px ↔ 72 px, todo por CSS con la
 * variante `collapsed:`); en el cajón del móvil se muestra siempre entero (`collapsible={false}`).
 */
export function SidebarContent({ collapsible }: { collapsible: boolean }) {
  const t = useTranslations("shell");
  const items = useNavItems();
  const options = useCreateOptions();
  const collapsed = useSyncExternalStore(subscribePrefs, getCollapsed, () => false) && collapsible;
  const hide = collapsible ? "collapsed:hidden" : "";

  return (
    <div className="flex h-full flex-col gap-5 px-3 py-4">
      <div className={cn("flex items-center justify-between gap-2", collapsible && "collapsed:flex-col")}>
        <Logo collapsible={collapsible} />
        {collapsible && (
          <Tip label={collapsed ? t("expand") : t("collapse")} side="right">
            <button
              type="button"
              onClick={() => setCollapsed(!collapsed)}
              aria-label={collapsed ? t("expand") : t("collapse")}
              aria-expanded={!collapsed}
              className="grid size-8 shrink-0 place-items-center rounded-lg text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
            >
              {collapsed ? <PanelLeftOpen className="size-4" aria-hidden /> : <PanelLeftClose className="size-4" aria-hidden />}
            </button>
          </Tip>
        )}
      </div>

      {/* Nuevo producto + menú con el resto de lo que se puede crear */}
      <div className={cn("flex gap-1", collapsible && "collapsed:flex-col")}>
        <Tip label={t("newProduct")} disabled={!collapsed}>
          <Link
            href="/new"
            aria-label={t("newProduct")}
            className="group/new flex h-10 min-w-0 flex-1 items-center justify-center gap-2 rounded-xl bg-gradient-primary px-3 text-sm font-semibold text-white shadow-[0_1px_0_rgb(255_255_255/0.18)_inset] transition-[box-shadow,filter] duration-200 hover:shadow-glow hover:brightness-110"
          >
            <Plus className="size-4 shrink-0" aria-hidden />
            <span className={cn("truncate", hide)}>{t("newProduct")}</span>
          </Link>
        </Tip>
        <Menu.Root>
          <Menu.Trigger
            aria-label={t("createTitle")}
            className={cn(
              "grid h-10 w-10 shrink-0 place-items-center self-stretch rounded-xl border bg-card text-muted-foreground transition-colors hover:border-primary/60 hover:text-foreground data-popup-open:border-primary/60 data-popup-open:text-foreground",
              collapsible && "collapsed:w-full",
            )}
          >
            <ChevronDown className="size-4" aria-hidden />
          </Menu.Trigger>
          <Menu.Portal>
            <Menu.Positioner sideOffset={8} align="start" className="z-[60]">
              <Menu.Popup className="w-[300px] origin-[var(--transform-origin)] rounded-2xl border bg-popover p-2 text-popover-foreground shadow-pop outline-none transition-[scale,opacity] duration-150 data-ending-style:scale-95 data-ending-style:opacity-0 data-starting-style:scale-95 data-starting-style:opacity-0">
                <p className="px-2.5 pt-1.5 pb-2 text-xs font-semibold tracking-wide text-muted-foreground uppercase">{t("createTitle")}</p>
                {options.map((o) => (
                  <Menu.LinkItem
                    key={o.href}
                    render={<Link href={o.href} />}
                    className="flex items-start gap-3 rounded-xl p-2.5 outline-none data-highlighted:bg-muted"
                  >
                    <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-primary/12 text-brand" aria-hidden>
                      <o.icon className="size-[18px]" />
                    </span>
                    <span className="flex min-w-0 flex-col">
                      <span className="text-sm font-semibold">{o.title}</span>
                      <span className="text-xs leading-snug text-muted-foreground">{o.hint}</span>
                    </span>
                  </Menu.LinkItem>
                ))}
              </Menu.Popup>
            </Menu.Positioner>
          </Menu.Portal>
        </Menu.Root>
      </div>

      <nav aria-label={t("main")} className="flex flex-col gap-0.5">
        {items.map((item) => (
          <Tip key={item.href} label={item.label} disabled={!collapsed}>
            <Link
              href={item.href}
              aria-current={item.active ? "page" : undefined}
              className={cn(
                "group/nav relative flex h-10 items-center gap-3 rounded-xl px-3 text-sm font-medium transition-colors duration-150",
                collapsible && "collapsed:justify-center collapsed:px-0",
                item.active ? "bg-sidebar-accent text-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground",
              )}
            >
              {item.active && (
                <span aria-hidden className="absolute inset-y-2 -left-3 w-[3px] rounded-r-full bg-gradient-primary" />
              )}
              <item.icon className={cn("size-[18px] shrink-0", item.active && "text-brand")} aria-hidden />
              <span className={cn("truncate", collapsible && "collapsed:sr-only")}>{item.label}</span>
              <span className={hide}>
                <PendingDot />
              </span>
            </Link>
          </Tip>
        ))}
      </nav>

      <div className="mt-auto flex flex-col gap-3">
        <UsageCard collapsible={collapsible} />
        <UserMenu collapsible={collapsible} />
      </div>
    </div>
  );
}

/** Costo de IA del mes en curso (lectura con RLS de `ai_usage`). Es visibilidad, no una cuota. */
function UsageCard({ collapsible }: { collapsible: boolean }) {
  const t = useTranslations("shell");
  const [cost, setCost] = useState<number | null>(null);
  useEffect(() => {
    let alive = true;
    const now = new Date();
    const start = new Date(now.getFullYear(), now.getMonth(), 1).toISOString();
    void createClient()
      .from("ai_usage")
      .select("cost_usd")
      .gte("created_at", start)
      .limit(5000)
      .then(({ data, error }) => {
        if (!alive || error || !data) return;
        setCost(data.reduce((sum, r) => sum + Number(r.cost_usd || 0), 0));
      });
    return () => {
      alive = false;
    };
  }, []);
  if (cost === null) return null;
  return (
    <div className={cn("rounded-xl border bg-card p-3", collapsible && "collapsed:hidden")}>
      <p className="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
        <Sparkles className="size-3.5 text-brand" aria-hidden />
        {t("usage")}
      </p>
      <p className="mt-1 font-heading text-lg font-semibold tabular-nums">{formatUsd(cost)}</p>
      <p className="text-xs text-muted-foreground">{t("usageHint")}</p>
    </div>
  );
}

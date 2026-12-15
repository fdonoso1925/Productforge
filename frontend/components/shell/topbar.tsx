"use client";

import { Dialog } from "@base-ui/react/dialog";
import { Popover } from "@base-ui/react/popover";
import {
  AlertCircle,
  Bell,
  CheckCircle2,
  ChevronRight,
  CircleHelp,
  FileText,
  Loader2,
  Megaphone,
  Menu as MenuIcon,
  Package,
  Search,
  X,
} from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";
import { cn } from "cn";
import { Link, usePathname, useRouter } from "@/i18n/navigation";
import { sanitizeSearch } from "@/lib/filters";
import { createClient } from "@/lib/supabase/client";
import { Logo, SidebarContent } from "./sidebar";
import { ThemeToggle } from "./user-menu";

const POPUP =
  "origin-[var(--transform-origin)] rounded-2xl border bg-popover text-popover-foreground shadow-pop outline-none transition-[scale,opacity] duration-150 data-ending-style:scale-95 data-ending-style:opacity-0 data-starting-style:scale-95 data-starting-style:opacity-0";
const ICON_BTN =
  "relative grid size-9 shrink-0 place-items-center rounded-lg text-muted-foreground transition-colors hover:bg-muted hover:text-foreground data-popup-open:bg-muted data-popup-open:text-foreground";

/** Barra superior compacta y translúcida: menú (móvil), migas, buscador, avisos, ayuda y tema. */
export function Topbar() {
  const t = useTranslations("shell");
  const pathname = usePathname();
  const [drawer, setDrawer] = useState(false);
  const [lastPath, setLastPath] = useState(pathname);
  // Cerrar el cajón al navegar (se ajusta durante el render, sin efecto).
  if (lastPath !== pathname) {
    setLastPath(pathname);
    setDrawer(false);
  }

  return (
    <header className="sticky top-0 z-30 flex h-14 items-center gap-2 border-b bg-background/75 px-3 backdrop-blur-xl md:px-6">
      <Dialog.Root open={drawer} onOpenChange={setDrawer}>
        <Dialog.Trigger aria-label={t("openMenu")} className={cn(ICON_BTN, "md:hidden")}>
          <MenuIcon className="size-5" aria-hidden />
        </Dialog.Trigger>
        <Dialog.Portal>
          <Dialog.Backdrop className="fixed inset-0 z-[70] bg-black/55 transition-opacity duration-200 data-ending-style:opacity-0 data-starting-style:opacity-0 md:hidden" />
          <Dialog.Popup
            aria-label={t("main")}
            className="fixed inset-y-0 left-0 z-[71] w-[min(300px,86vw)] border-r bg-sidebar shadow-pop outline-none transition-transform duration-200 ease-out data-ending-style:-translate-x-full data-starting-style:-translate-x-full md:hidden"
          >
            <Dialog.Close aria-label={t("close")} className={cn(ICON_BTN, "absolute top-4 right-3 z-10")}>
              <X className="size-4" aria-hidden />
            </Dialog.Close>
            <SidebarContent collapsible={false} />
          </Dialog.Popup>
        </Dialog.Portal>
      </Dialog.Root>
      <div className="md:hidden">
        <Logo collapsible />
      </div>

      <Breadcrumbs />

      <div className="ml-auto flex items-center gap-1">
        <GlobalSearch />
        <Notifications />
        <Help />
        <ThemeToggle />
      </div>
    </header>
  );
}

const SECTIONS: Record<string, string> = {
  history: "history",
  products: "history",
  new: "newProduct",
  ads: "ads",
  pages: "pages",
  social: "social",
  results: "results",
  settings: "settings",
};

/** Migas de pan a partir de la ruta: Inicio › Sección › (Nuevo | Detalle). */
function Breadcrumbs() {
  const t = useTranslations("shell.crumbs");
  const pathname = usePathname();
  const parts = pathname.split("/").filter(Boolean);
  const crumbs: { label: string; href?: string }[] = [{ label: t("home"), href: "/" }];
  const [section, sub] = parts;
  if (section && SECTIONS[section]) {
    const key = SECTIONS[section];
    const sectionHref = section === "products" ? "/history" : section === "new" ? undefined : `/${section}`;
    crumbs.push({ label: t(key), href: sectionHref });
    if (sub === "new") crumbs.push({ label: t("new") });
    else if (sub && section !== "new")
      crumbs.push({ label: section === "products" ? t("package") : section === "ads" ? t("batch") : section === "pages" ? t("page") : section === "social" ? t("set") : t("detail") });
  }
  return (
    <nav aria-label={t("label")} className="hidden min-w-0 md:block">
      <ol className="flex min-w-0 items-center gap-1 text-sm">
        {crumbs.map((c, i) => {
          const last = i === crumbs.length - 1;
          return (
            <li key={`${c.label}-${i}`} className="flex min-w-0 items-center gap-1">
              {i > 0 && <ChevronRight className="size-3.5 shrink-0 text-muted-foreground/70" aria-hidden />}
              {c.href && !last ? (
                <Link href={c.href} className="truncate rounded px-1 text-muted-foreground transition-colors hover:text-foreground">
                  {c.label}
                </Link>
              ) : (
                <span aria-current={last ? "page" : undefined} className={cn("truncate px-1", last ? "font-semibold" : "text-muted-foreground")}>
                  {c.label}
                </span>
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

type Hit = { id: string; label: string; meta: string; href: string; kind: "product" | "batch" | "page" };
const HIT_ICONS = { product: Package, batch: Megaphone, page: FileText } as const;

/** Buscador global: paquetes, lotes de anuncios y páginas del usuario (lectura con RLS). Atajo: «/» o Ctrl+K. */
function GlobalSearch() {
  const t = useTranslations("shell.search");
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<{ q: string; list: Hit[] } | null>(null);
  const [active, setActive] = useState(0);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const typing = e.target instanceof HTMLElement && /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName);
      if ((e.key === "k" && (e.metaKey || e.ctrlKey)) || (e.key === "/" && !typing)) {
        e.preventDefault();
        setOpen(true);
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  const term = sanitizeSearch(q);
  useEffect(() => {
    if (!term) return;
    let alive = true;
    const timer = setTimeout(async () => {
      const db = createClient();
      const like = `%${term}%`;
      const [products, batches, pages] = await Promise.all([
        db.from("products").select("id, title, niche").or(`title.ilike.${like},niche.ilike.${like}`).order("created_at", { ascending: false }).limit(6),
        db.from("ad_batches").select("id, niche").ilike("niche", like).order("created_at", { ascending: false }).limit(4),
        db.from("sales_pages").select("id, title").ilike("title", like).order("created_at", { ascending: false }).limit(4),
      ]);
      if (!alive) return;
      const list: Hit[] = [
        ...(products.data ?? []).map((r) => ({ id: r.id, label: r.title ?? r.niche, meta: t("product"), href: `/products/${r.id}`, kind: "product" as const })),
        ...(batches.data ?? []).map((r) => ({ id: r.id, label: r.niche, meta: t("batch"), href: `/ads/${r.id}`, kind: "batch" as const })),
        ...(pages.data ?? []).map((r) => ({ id: r.id, label: r.title, meta: t("page"), href: `/pages/${r.id}`, kind: "page" as const })),
      ];
      setHits({ q: term, list });
      setActive(0);
    }, 220);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, [term, t]);

  const list = term && hits?.q === term ? hits.list : [];
  const loading = Boolean(term) && hits?.q !== term;
  const go = (href: string) => {
    setOpen(false);
    setQ("");
    router.push(href);
  };

  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger
        aria-label={t("open")}
        className="flex h-9 items-center gap-2 rounded-lg border bg-card/70 px-2.5 text-sm text-muted-foreground transition-colors hover:border-primary/50 hover:text-foreground sm:w-56 lg:w-72"
      >
        <Search className="size-4 shrink-0" aria-hidden />
        <span className="hidden flex-1 truncate text-left sm:block">{t("placeholder")}</span>
        <kbd className="hidden rounded border bg-muted px-1.5 font-sans text-[11px] lg:block">Ctrl K</kbd>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Backdrop className="fixed inset-0 z-[80] bg-black/50 backdrop-blur-[2px] transition-opacity duration-150 data-ending-style:opacity-0 data-starting-style:opacity-0" />
        <Dialog.Popup
          initialFocus={input}
          className={cn(POPUP, "fixed top-[12vh] left-1/2 z-[81] w-[min(560px,calc(100vw-2rem))] -translate-x-1/2 overflow-hidden")}
        >
          <Dialog.Title className="sr-only">{t("open")}</Dialog.Title>
          <div className="flex items-center gap-2 border-b px-4">
            <Search className="size-4 shrink-0 text-muted-foreground" aria-hidden />
            <input
              ref={input}
              value={q}
              onChange={(e) => setQ(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "ArrowDown") setActive((i) => Math.min(i + 1, list.length - 1));
                if (e.key === "ArrowUp") setActive((i) => Math.max(i - 1, 0));
                if (e.key === "Enter") {
                  e.preventDefault();
                  if (list[active]) go(list[active].href);
                  else if (term) go(`/history?q=${encodeURIComponent(term)}`);
                }
              }}
              placeholder={t("placeholder")}
              aria-label={t("placeholder")}
              role="combobox"
              aria-expanded={list.length > 0}
              aria-controls="global-search-results"
              aria-activedescendant={list[active] ? `hit-${list[active].id}` : undefined}
              className="h-14 min-w-0 flex-1 bg-transparent text-[15px] outline-none placeholder:text-muted-foreground"
            />
            {loading && <Loader2 className="size-4 animate-spin text-muted-foreground" aria-hidden />}
          </div>
          <ul id="global-search-results" role="listbox" className="max-h-[50vh] overflow-y-auto p-2">
            {!term && <li className="px-3 py-6 text-center text-sm text-muted-foreground">{t("hint")}</li>}
            {term && !loading && list.length === 0 && (
              <li className="px-3 py-6 text-center text-sm text-muted-foreground">{t("empty")}</li>
            )}
            {list.map((hit, i) => {
              const Icon = HIT_ICONS[hit.kind];
              return (
                <li key={`${hit.kind}-${hit.id}`} id={`hit-${hit.id}`} role="option" aria-selected={i === active}>
                  <button
                    type="button"
                    onMouseEnter={() => setActive(i)}
                    onClick={() => go(hit.href)}
                    className={cn("flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left", i === active && "bg-muted")}
                  >
                    <span className="grid size-8 shrink-0 place-items-center rounded-lg bg-primary/12 text-brand" aria-hidden>
                      <Icon className="size-4" />
                    </span>
                    <span className="min-w-0 flex-1 truncate text-sm font-medium">{hit.label}</span>
                    <span className="shrink-0 text-xs text-muted-foreground">{hit.meta}</span>
                  </button>
                </li>
              );
            })}
          </ul>
          {term && (
            <div className="border-t px-4 py-2.5 text-xs text-muted-foreground">
              <button type="button" onClick={() => go(`/history?q=${encodeURIComponent(term)}`)} className="font-semibold text-brand hover:underline">
                {t("all", { q: term })}
              </button>
            </div>
          )}
        </Dialog.Popup>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

type JobRow = {
  id: string;
  kind: string;
  status: "queued" | "running" | "done" | "error" | "cancelled";
  product_id: string | null;
  batch_id: string | null;
  page_id: string | null;
  social_set_id: string | null;
  updated_at: string;
};
const SEEN_KEY = "notifications-seen";
const KNOWN_KINDS = new Set([
  "generate", "regenerate_item", "remodel", "duplicate_market", "ad_plan", "ad_render", "ad_iterate",
  "ad_video", "ad_meta_publish", "page_generate", "social_plan", "social_publish",
]);

function readSeen(): string {
  try {
    return localStorage.getItem(SEEN_KEY) ?? "";
  } catch {
    return ""; // sin almacenamiento: todo cuenta como nuevo
  }
}

/** Avisos = los últimos trabajos (jobs) del usuario: en curso, listos o con error. Sin backend nuevo. */
function Notifications() {
  const t = useTranslations("shell.notifications");
  const [jobs, setJobs] = useState<JobRow[] | null>(null);
  const [seen, setSeen] = useState("");

  useEffect(() => {
    let alive = true;
    const load = () =>
      void createClient()
        .from("jobs")
        .select("id, kind, status, product_id, batch_id, page_id, social_set_id, updated_at")
        .in("kind", [...KNOWN_KINDS])
        .order("updated_at", { ascending: false })
        .limit(8)
        .then(({ data }) => {
          if (!alive || !data) return;
          setJobs(data as JobRow[]);
          setSeen((current) => current || readSeen());
        });
    load();
    const timer = setInterval(load, 60_000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, []);

  const running = (jobs ?? []).filter((j) => j.status === "queued" || j.status === "running").length;
  const fresh = (jobs ?? []).filter((j) => j.updated_at > seen && (j.status === "done" || j.status === "error")).length;
  const markSeen = () => {
    const latest = jobs?.[0]?.updated_at;
    if (!latest) return;
    setSeen(latest);
    try {
      localStorage.setItem(SEEN_KEY, latest);
    } catch {
      // ídem
    }
  };

  const href = (j: JobRow) =>
    j.product_id ? `/products/${j.product_id}` : j.batch_id ? `/ads/${j.batch_id}` : j.page_id ? `/pages/${j.page_id}` : j.social_set_id ? `/social/${j.social_set_id}` : "/";

  return (
    <Popover.Root onOpenChange={(open) => open && markSeen()}>
      <Popover.Trigger aria-label={fresh ? t("labelNew", { count: fresh }) : t("label")} className={ICON_BTN}>
        <Bell className="size-[18px]" aria-hidden />
        {(fresh > 0 || running > 0) && (
          <span
            aria-hidden
            className={cn(
              "absolute top-1.5 right-1.5 size-2 rounded-full ring-2 ring-background",
              fresh > 0 ? "bg-destructive" : "animate-pulse bg-primary",
            )}
          />
        )}
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Positioner sideOffset={8} align="end" className="z-[60]">
          <Popover.Popup className={cn(POPUP, "w-[min(360px,calc(100vw-1.5rem))] p-2")}>
            <Popover.Title className="px-2.5 pt-1.5 pb-2 font-heading text-sm font-semibold">{t("title")}</Popover.Title>
            {jobs === null ? (
              <p className="px-2.5 py-6 text-center text-sm text-muted-foreground">{t("loading")}</p>
            ) : jobs.length === 0 ? (
              <p className="px-2.5 py-6 text-center text-sm text-muted-foreground">{t("empty")}</p>
            ) : (
              <ul className="flex flex-col">
                {jobs.map((j) => {
                  const working = j.status === "queued" || j.status === "running";
                  const Icon = working ? Loader2 : j.status === "error" ? AlertCircle : CheckCircle2;
                  return (
                    <li key={j.id}>
                      <Popover.Close
                        render={<Link href={href(j)} />}
                        className="flex items-start gap-3 rounded-xl px-2.5 py-2 transition-colors hover:bg-muted"
                      >
                        <Icon
                          aria-hidden
                          className={cn(
                            "mt-0.5 size-4 shrink-0",
                            working && "animate-spin text-brand",
                            j.status === "error" && "text-destructive",
                            j.status === "done" && "text-success",
                            j.status === "cancelled" && "text-muted-foreground",
                          )}
                        />
                        <span className="flex min-w-0 flex-col">
                          <span className="text-sm font-medium">{t(`kinds.${j.kind}`)}</span>
                          <span className="text-xs text-muted-foreground">
                            {t(`status.${j.status}`)} · {new Date(j.updated_at).toLocaleString()}
                          </span>
                        </span>
                        {j.updated_at > seen && !working && (
                          <span className="mt-1.5 ml-auto size-1.5 shrink-0 rounded-full bg-primary" aria-hidden />
                        )}
                      </Popover.Close>
                    </li>
                  );
                })}
              </ul>
            )}
          </Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  );
}

/** Ayuda rápida: cómo funciona la app y atajos. Solo texto. */
function Help() {
  const t = useTranslations("shell.help");
  const tips = ["tip1", "tip2", "tip3", "tip4"] as const;
  return (
    <Popover.Root>
      <Popover.Trigger aria-label={t("label")} className={cn(ICON_BTN, "hidden sm:grid")}>
        <CircleHelp className="size-[18px]" aria-hidden />
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Positioner sideOffset={8} align="end" className="z-[60]">
          <Popover.Popup className={cn(POPUP, "w-[min(340px,calc(100vw-1.5rem))] p-4")}>
            <Popover.Title className="font-heading text-sm font-semibold">{t("title")}</Popover.Title>
            <ol className="mt-3 flex flex-col gap-2.5">
              {tips.map((key, i) => (
                <li key={key} className="flex gap-2.5 text-sm leading-snug">
                  <span className="grid size-5 shrink-0 place-items-center rounded-full bg-primary/15 text-[11px] font-bold text-brand" aria-hidden>
                    {i + 1}
                  </span>
                  <span className="text-muted-foreground">{t(key)}</span>
                </li>
              ))}
            </ol>
            <p className="mt-4 border-t pt-3 text-xs text-muted-foreground">{t("shortcuts")}</p>
          </Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  );
}

"use client";

import { ActivityIndicator } from "@/components/shell/activity-indicator";
import { Toaster } from "@/components/ui/toaster";
import { TipProvider } from "@/components/ui/tooltip";
import { usePathname } from "@/i18n/navigation";
import { SidebarContent } from "./sidebar";
import { Topbar } from "./topbar";

const PUBLIC = /^\/(login|privacy)\/?$/;

/**
 * Marco de la app: menú lateral fijo y colapsable en escritorio (260 px ↔ 72 px, solo íconos con
 * globo de ayuda), cajón con hamburguesa en el móvil y barra superior translúcida con migas,
 * buscador, avisos y ayuda. Login y privacidad se muestran sin marco.
 */
export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();

  if (PUBLIC.test(pathname))
    return (
      <>
        {children}
        <Toaster />
      </>
    );

  return (
    <TipProvider delay={200}>
      <ActivityIndicator />
      <aside className="fixed inset-y-0 left-0 z-40 hidden w-[260px] border-r bg-sidebar transition-[width] duration-200 ease-out collapsed:w-[72px] md:block">
        <SidebarContent collapsible />
      </aside>
      <div className="flex min-w-0 flex-1 flex-col transition-[padding] duration-200 ease-out md:pl-[260px] md:collapsed:pl-[72px]">
        <Topbar />
        {children}
      </div>
      <Toaster />
    </TipProvider>
  );
}

// Tema y estado del menú lateral, guardados en este navegador. La clase `dark` de <html> la pone el
// servidor (oscuro por defecto) y el script del layout la quita antes de pintar si se eligió claro.

type Listener = () => void;
const listeners = new Set<Listener>();
const emit = () => listeners.forEach((l) => l());

export function subscribePrefs(listener: Listener): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export type Theme = "dark" | "light";

export function getTheme(): Theme {
  return document.documentElement.classList.contains("dark") ? "dark" : "light";
}

export function setTheme(theme: Theme): void {
  document.documentElement.classList.toggle("dark", theme === "dark");
  try {
    localStorage.setItem("theme", theme);
  } catch {
    // Sin almacenamiento (modo privado estricto): el cambio vale solo para esta visita.
  }
  emit();
}

const COLLAPSED_KEY = "sidebar-collapsed";

export function getCollapsed(): boolean {
  return document.documentElement.dataset.sidebar === "collapsed";
}

export function setCollapsed(collapsed: boolean): void {
  if (collapsed) document.documentElement.dataset.sidebar = "collapsed";
  else delete document.documentElement.dataset.sidebar;
  try {
    localStorage.setItem(COLLAPSED_KEY, collapsed ? "1" : "0");
  } catch {
    // ídem
  }
  emit();
}

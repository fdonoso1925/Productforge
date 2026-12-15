// Avisos breves («Guardado», «No se pudo…») que se muestran abajo a la derecha y se van solos.
// Almacén mínimo fuera de React: cualquier componente llama a `toast(...)` y el <Toaster> del marco
// de la app los pinta (useSyncExternalStore).

export type ToastKind = "success" | "error" | "info";
export type ToastItem = { id: number; kind: ToastKind; message: string };

type Listener = () => void;

const DURATION_MS = 4500;
let items: ToastItem[] = [];
let nextId = 1;
const listeners = new Set<Listener>();

function emit(): void {
  for (const listener of listeners) listener();
}

export function subscribeToasts(listener: Listener): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function getToasts(): ToastItem[] {
  return items;
}

const EMPTY: ToastItem[] = [];
export function getServerToasts(): ToastItem[] {
  return EMPTY;
}

export function dismissToast(id: number): void {
  items = items.filter((x) => x.id !== id);
  emit();
}

/** Muestra un aviso; como mucho 4 a la vez (se va el más viejo). Devuelve su id. */
export function toast(message: string, kind: ToastKind = "success"): number {
  const id = nextId++;
  items = [...items.slice(-3), { id, kind, message }];
  emit();
  if (typeof window !== "undefined") window.setTimeout(() => dismissToast(id), DURATION_MS);
  return id;
}

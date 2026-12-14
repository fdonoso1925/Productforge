const running = new Map<string, Promise<unknown>>();

// Una petición por operación, cuenta y selección. Los errores se pueden reintentar.
export function once<T>(key: string, run: () => Promise<T>): Promise<T> {
  const existing = running.get(key);
  if (existing) return existing as Promise<T>;
  const task = Promise.resolve().then(run).finally(() => running.delete(key));
  running.set(key, task);
  return task;
}

const prefix = "productforge:draft:v1:";
export function readDraft<T>(key: string): T | null {
  if (!key) return null;
  try {
    const raw = localStorage.getItem(prefix + key);
    if (!raw) return null;
    const { saved, value } = JSON.parse(raw);
    if (Date.now() - saved < 7 * 86400000 && value && typeof value === "object") return value;
    localStorage.removeItem(prefix + key);
  } catch { /* almacenamiento no disponible o datos dañados */ }
  return null;
}

export function storeDraft(key: string, value: unknown) {
  if (!key) return false;
  try {
    if (value === null) localStorage.removeItem(prefix + key);
    else localStorage.setItem(prefix + key, JSON.stringify({ saved: Date.now(), value }));
    return true;
  } catch {
    return false;
  }
}

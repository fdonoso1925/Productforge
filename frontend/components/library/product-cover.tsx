"use client";

import { createContext, useContext, useEffect, useState } from "react";
import { Cover } from "@/components/library/cover";
import { api } from "@/lib/api";

/** id del producto → URL firmada de su imagen de tarjeta (solo los que tienen una). */
const CardImages = createContext<Record<string, string>>({});

/**
 * Pide de una sola vez las imágenes de tarjeta de una lista de productos (Inicio, Historial). Si
 * falla, las tarjetas siguen con su dibujo de siempre.
 */
export function CardImagesProvider({ ids, children }: { ids: string[]; children: React.ReactNode }) {
  const [urls, setUrls] = useState<Record<string, string>>({});
  const key = ids.join(",");
  useEffect(() => {
    if (!key) return;
    let alive = true;
    const all = key.split(",");
    const chunks = Array.from({ length: Math.ceil(all.length / 100) }, (_, i) => all.slice(i * 100, i * 100 + 100));
    Promise.all(chunks.map((chunk) => api.productCardImages(chunk).catch(() => ({ urls: {} }))))
      .then((parts) => alive && setUrls(Object.assign({}, ...parts.map((p) => p.urls))))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [key]);
  return <CardImages.Provider value={urls}>{children}</CardImages.Provider>;
}

/** La tarjeta del producto: su imagen elegida si la tiene; si no, la portada dibujada. */
export function ProductCover(props: Omit<React.ComponentProps<typeof Cover>, "image">) {
  const urls = useContext(CardImages);
  return <Cover {...props} image={urls[props.seed]} />;
}

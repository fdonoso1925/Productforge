import { cn } from "cn";

/** Portadas dibujadas (sin imagen): degradé del sistema «estudio creativo» con un orbe de luz en la esquina. */
const PALETTES = [
  { bg: "linear-gradient(155deg,#5b3fe0,#1b1446)", orb: "#a894ff" },
  { bg: "linear-gradient(155deg,#3b4fd8,#111a46)", orb: "#7fb2ff" },
  { bg: "linear-gradient(155deg,#0f7c8f,#0b2033)", orb: "#4fd1e8" },
  { bg: "linear-gradient(155deg,#8a3fd1,#24103f)", orb: "#e3a8ff" },
  { bg: "linear-gradient(155deg,#138a6c,#0b2420)", orb: "#34d6a8" },
];

/** Misma portada para el mismo producto (el color sale de su id, no del azar). */
export function paletteFor(seed: string) {
  let h = 0;
  for (const ch of seed) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return PALETTES[h % PALETTES.length];
}

type Props = {
  seed: string;
  title: string;
  label?: string;
  className?: string;
  /** Tamaño del título: «sm» para miniaturas, «lg» para el detalle. */
  size?: "sm" | "md" | "lg";
  /** Imagen elegida para la tarjeta (URL firmada): reemplaza al dibujo. */
  image?: string | null;
  /** Con imagen, mostrarla cuadrada (como es) en vez de en la tarjeta 3:4. */
  square?: boolean;
  children?: React.ReactNode;
};

export function Cover({ seed, title, label, className, size = "md", image, square = false, children }: Props) {
  const { bg, orb } = paletteFor(seed);
  if (image) {
    // La imagen es cuadrada y la tarjeta 3:4: la misma imagen, difuminada, rellena arriba y abajo.
    return (
      <div
        className={cn("relative overflow-hidden rounded-xl", square ? "aspect-square" : "aspect-[3/4]", className)}
        style={{ background: bg }}
      >
        {/* eslint-disable-next-line @next/next/no-img-element -- URL firmada de Storage */}
        <img src={image} alt="" aria-hidden className="absolute inset-0 size-full scale-125 object-cover opacity-70 blur-2xl" />
        {/* eslint-disable-next-line @next/next/no-img-element -- URL firmada de Storage */}
        <img src={image} alt={title} className="absolute inset-0 size-full object-contain" />
        {children}
      </div>
    );
  }
  const orbSize = size === "sm" ? "size-10 -top-3 -right-3" : size === "lg" ? "size-44 -top-11 -right-11" : "size-24 -top-6 -right-6";
  const text = size === "sm" ? "text-sm" : size === "lg" ? "text-2xl md:text-4xl" : "text-[19px]";
  return (
    <div
      className={cn(
        "relative flex aspect-[3/4] flex-col justify-end overflow-hidden rounded-xl text-white",
        size === "sm" ? "p-3" : size === "lg" ? "p-5 md:p-8" : "p-[18px]",
        className,
      )}
      style={{ background: bg }}
    >
      <div
        aria-hidden
        className={cn("absolute rounded-full opacity-90", orbSize)}
        style={{ background: `radial-gradient(circle at 35% 35%,#ffffff,${orb})` }}
      />
      {label && (
        <span className="relative mb-1.5 text-[11px] font-semibold tracking-[0.12em] text-white/75 uppercase">{label}</span>
      )}
      <span className={cn("relative line-clamp-4 font-heading leading-[1.15] font-semibold", text)}>{title}</span>
      {children}
    </div>
  );
}

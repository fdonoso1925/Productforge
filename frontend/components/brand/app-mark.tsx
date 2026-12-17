import Image from "next/image";
import { cn } from "cn";

/** Ícono de la app (el libro de InfoDigital Hub) en su azulejo blanco, como el de la pestaña. */
export function AppMark({ className }: { className?: string }) {
  return (
    <span
      className={cn("grid size-9 shrink-0 place-items-center rounded-xl bg-white shadow-sm ring-1 ring-black/5", className)}
      aria-hidden
    >
      <Image src="/brand/infodigital-mark.png" alt="" width={52} height={46} className="w-[72%] brightness-[0.6]" priority />
    </span>
  );
}

/** Logo completo (libro + «InfoDigital Hub»), gris sobre transparente; más claro en modo oscuro. */
export function BrandLogo({ className }: { className?: string }) {
  return (
    <Image
      src="/brand/infodigital-logo.png"
      alt="InfoDigital Hub"
      width={352}
      height={397}
      priority
      className={cn("h-auto dark:brightness-[1.45]", className)}
    />
  );
}

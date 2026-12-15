import { cn } from "cn";

/** Bloque de carga con brillo (utilidad `skeleton` en globals.css). */
export function Skeleton({ className, ...props }: React.ComponentProps<"div">) {
  return <div aria-hidden className={cn("skeleton rounded-lg", className)} {...props} />;
}

/** Esqueleto de pantalla genérico: título, fila de métricas y tarjetas. */
export function PageSkeleton({ label }: { label: string }) {
  return (
    <main
      className="mx-auto flex w-full max-w-6xl flex-1 flex-col gap-7 px-5 py-8 md:px-10"
      aria-busy="true"
    >
      <span role="status" className="sr-only">
        {label}
      </span>
      <div className="flex flex-col gap-3">
        <Skeleton className="h-4 w-32" />
        <Skeleton className="h-8 w-72 max-w-full" />
      </div>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="h-24 rounded-2xl" />
        ))}
      </div>
      <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-4">
        {[0, 1, 2, 3, 4, 5, 6, 7].map((i) => (
          <div key={i} className="flex flex-col gap-3 rounded-2xl border bg-card p-3">
            <Skeleton className="aspect-[3/4] w-full rounded-xl" />
            <Skeleton className="h-4 w-3/4" />
            <Skeleton className="h-3 w-1/2" />
          </div>
        ))}
      </div>
    </main>
  );
}

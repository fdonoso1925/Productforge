import { Check, ChevronLeft } from "lucide-react";
import { Cover } from "@/components/library/cover";
import { Link } from "@/i18n/navigation";

type Stat = { value: string; label: string };

type Props = {
  backHref: string;
  backLabel: string;
  cover: { seed: string; title: string; label?: string; image?: string | null };
  /** Etiquetas sobre el título (mercado, estado…). */
  chips?: React.ReactNode;
  title: string;
  description?: string;
  stats?: Stat[];
  includes?: { title: string; items: string[] };
  /** Acciones principales (descargar, rehacer…). */
  actions?: React.ReactNode;
};

/**
 * Cabecera de detalle compacta: volver, miniatura de la portada, etiquetas, título, descripción y
 * cifras; las acciones debajo, en cualquier ancho (al lado apretaban el título). «Lo que incluye», si se pasa, va en chips debajo.
 * El contenido de cada pantalla (visor, paneles) va debajo, a todo el ancho.
 */
export function DetailHero({ backHref, backLabel, cover, chips, title, description, stats, includes, actions }: Props) {
  return (
    <section className="flex flex-col gap-4">
      <Link
        href={backHref}
        className="inline-flex w-fit items-center gap-1 rounded-md text-sm font-medium text-muted-foreground transition-colors hover:text-foreground"
      >
        <ChevronLeft className="size-4" aria-hidden />
        {backLabel}
      </Link>

      <div className="flex flex-col gap-5">
        <div className="flex min-w-0 gap-4 md:gap-5">
          <Cover
            seed={cover.seed}
            title={cover.title}
            label={cover.label}
            image={cover.image}
            square={Boolean(cover.image)}
            size="sm"
            className={
              cover.image
                ? "w-36 shrink-0 self-start shadow-pop sm:w-48 lg:w-56"
                : "w-20 shrink-0 self-start shadow-pop sm:w-28 [&>span:last-of-type]:text-[11px]"
            }
          />
          <div className="flex min-w-0 flex-col gap-2.5">
            {chips && <div className="flex flex-wrap items-center gap-2">{chips}</div>}
            <h1 className="text-2xl leading-tight font-semibold md:text-[30px]">{title}</h1>
            {description && <p className="line-clamp-3 max-w-[680px] text-[15px] leading-relaxed text-muted-foreground">{description}</p>}
            {stats && stats.length > 0 && (
              <dl className="flex flex-wrap gap-x-6 gap-y-2 text-[13px] text-muted-foreground">
                {stats.map((s) => (
                  <div key={s.label} className="flex items-baseline gap-1.5">
                    <dd className="order-1 font-semibold text-foreground">{s.value}</dd>
                    <dt className="order-2">{s.label}</dt>
                  </div>
                ))}
              </dl>
            )}
          </div>
        </div>
        {actions && <div className="flex shrink-0 flex-wrap items-center gap-2.5">{actions}</div>}
      </div>

      {includes && includes.items.length > 0 && (
        <div className="flex flex-col gap-2">
          <p className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">{includes.title}</p>
          <ul className="flex flex-wrap gap-2">
            {includes.items.map((item) => (
              <li key={item} className="flex max-w-full items-center gap-1.5 rounded-full border bg-card py-1 pr-3 pl-1.5 text-[13px]">
                <span className="grid size-5 shrink-0 place-items-center rounded-full bg-success/15">
                  <Check className="size-3 text-success" aria-hidden strokeWidth={2.6} />
                </span>
                <span className="truncate">{item}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

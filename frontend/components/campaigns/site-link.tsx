import { Globe } from "lucide-react";
import { siteLabel } from "@/lib/campaigns";

/** A qué sitio web apunta un anuncio o una campaña. `asLink=false` cuando ya va dentro de otro
 *  enlace (no se puede anidar `<a>`): se muestra igual, sin poder abrirlo. */
export function SiteLink({ url, title, asLink = true }: { url: string; title?: string; asLink?: boolean }) {
  const label = siteLabel(url);
  if (!label) return null;
  const body = (
    <>
      <Globe className="size-3.5 shrink-0" aria-hidden />
      <span className="truncate">{label}</span>
    </>
  );
  const cls = "inline-flex max-w-full min-w-0 items-center gap-1 text-xs text-muted-foreground";
  if (!asLink) {
    return (
      <span className={cls} title={title ? `${title}: ${url}` : url}>
        {body}
      </span>
    );
  }
  return (
    <a href={url} target="_blank" rel="noopener noreferrer" className={`${cls} hover:text-brand hover:underline`} title={title ? `${title}: ${url}` : url}>
      {body}
    </a>
  );
}

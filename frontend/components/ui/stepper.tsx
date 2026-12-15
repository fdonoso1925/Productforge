import { Check } from "lucide-react";
import { cn } from "cn";

export type StepperItem = { key: string; label: string };

/**
 * Indicador de pasos: horizontal en escritorio (actual resaltado, completos con ✓, futuros
 * atenuados) y «Paso X de Y» + barra en el móvil. Solo muestra: la navegación la decide quien lo usa
 * (pasa `onSelect` para permitir volver a un paso ya completo).
 */
export function Stepper({
  steps,
  current,
  label,
  progressLabel,
  onSelect,
}: {
  steps: StepperItem[];
  current: number;
  label: string;
  /** «Paso 2 de 5» ya traducido. */
  progressLabel: string;
  onSelect?: (index: number) => void;
}) {
  const percent = ((current + 1) / steps.length) * 100;
  return (
    <nav aria-label={label} className="w-full">
      {/* Móvil */}
      <div className="flex flex-col gap-2 md:hidden">
        <div className="flex items-baseline justify-between gap-3 text-sm">
          <span className="font-semibold text-brand">{progressLabel}</span>
          <span className="truncate font-medium">{steps[current]?.label}</span>
        </div>
        <div className="h-1.5 overflow-hidden rounded-full bg-muted" aria-hidden>
          <div className="h-full rounded-full bg-gradient-accent transition-[width] duration-300" style={{ width: `${percent}%` }} />
        </div>
      </div>

      {/* Escritorio */}
      <ol className="hidden items-center gap-2 md:flex">
        {steps.map((step, i) => {
          const done = i < current;
          const active = i === current;
          const clickable = done && onSelect;
          const content = (
            <>
              <span
                className={cn(
                  "grid size-7 shrink-0 place-items-center rounded-full border text-xs font-bold transition-colors duration-200",
                  done && "border-transparent bg-success/15 text-success",
                  active && "border-transparent bg-gradient-primary text-white shadow-glow",
                  !done && !active && "border-border text-muted-foreground",
                )}
                aria-hidden
              >
                {done ? <Check className="size-3.5" /> : i + 1}
              </span>
              <span
                className={cn(
                  "truncate text-sm",
                  active ? "font-semibold text-foreground" : done ? "font-medium text-foreground/85" : "text-muted-foreground",
                )}
              >
                {step.label}
              </span>
            </>
          );
          return (
            <li key={step.key} className="flex min-w-0 flex-1 items-center gap-2" aria-current={active ? "step" : undefined}>
              {clickable ? (
                <button
                  type="button"
                  onClick={() => onSelect(i)}
                  className="flex min-w-0 items-center gap-2 rounded-lg px-1 py-1 transition-colors hover:bg-muted"
                >
                  {content}
                </button>
              ) : (
                <span className="flex min-w-0 items-center gap-2 px-1 py-1">{content}</span>
              )}
              {i < steps.length - 1 && (
                <span
                  aria-hidden
                  className={cn("h-px min-w-4 flex-1 transition-colors", done ? "bg-success/50" : "bg-border")}
                />
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

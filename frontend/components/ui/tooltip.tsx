"use client";

import { Tooltip } from "@base-ui/react/tooltip";

/**
 * Globo de ayuda sobre un elemento (al pasar el mouse o con el foco). `children` debe ser un único
 * elemento que acepte ref (Link, button): se usa como disparador sin envolverlo.
 */
export function Tip({
  label,
  children,
  side = "right",
  disabled = false,
}: {
  label: string;
  children: React.ReactElement;
  side?: "top" | "right" | "bottom" | "left";
  disabled?: boolean;
}) {
  return (
    <Tooltip.Root>
      <Tooltip.Trigger delay={200} disabled={disabled} render={children} />
      <Tooltip.Portal>
        <Tooltip.Positioner side={side} sideOffset={10} className="z-[90]">
          <Tooltip.Popup className="rounded-lg border bg-popover px-2.5 py-1.5 text-xs font-semibold text-popover-foreground shadow-pop transition-[opacity,scale] duration-150 data-ending-style:scale-95 data-ending-style:opacity-0 data-starting-style:scale-95 data-starting-style:opacity-0">
            {label}
          </Tooltip.Popup>
        </Tooltip.Positioner>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}

export const TipProvider = Tooltip.Provider;

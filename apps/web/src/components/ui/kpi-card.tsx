"use client";

import { cva, type VariantProps } from "class-variance-authority";
import { motion } from "framer-motion";
import { ArrowDown, ArrowUpRight, type IconComponent } from "@/icons";
import { cn } from "@/lib/utils";
import { AnimatedNumber } from "./animated-number";
import { Skeleton } from "./skeleton";

const iconTile = cva("flex size-9 shrink-0 items-center justify-center rounded-md", {
  variants: {
    tone: {
      primary: "bg-accent text-accent-foreground",
      info: "bg-info-soft text-info",
      success: "bg-success-soft text-success",
      warning: "bg-warning-soft text-warning",
      danger: "bg-danger-soft text-danger",
    },
  },
  defaultVariants: { tone: "primary" },
});

export interface KpiCardProps extends VariantProps<typeof iconTile> {
  icon: IconComponent;
  label: string;
  value: number;
  /** Formats the (animated) value. Defaults to a grouped integer. */
  format?: (value: number) => string;
  /** Change against the previous period, already in display units. `null` hides the chip. */
  delta?: number | null;
  /** Unit after the delta: `%` for relative change, ` pts` for percentage points. */
  deltaUnit?: string;
  /** For metrics where down is good (bounce rate). */
  invertDelta?: boolean;
  /** Line under the value, e.g. "vs Dec 6 – Dec 12" or what the number counts. */
  caption?: string;
  isLoading?: boolean;
  /** Position in a row, used to stagger the entrance. */
  index?: number;
  className?: string;
}

/** One headline metric: tinted icon, label, a large animated value, its change, and a caption. */
export function KpiCard({
  icon: Icon,
  tone,
  label,
  value,
  format,
  delta = null,
  deltaUnit = "%",
  invertDelta = false,
  caption,
  isLoading = false,
  index = 0,
  className,
}: KpiCardProps): React.ReactElement {
  const hasDelta = delta !== null && Number.isFinite(delta);
  const isUp = hasDelta && (delta as number) >= 0;
  const isGood = invertDelta ? !isUp : isUp;

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.42, ease: [0.22, 1, 0.36, 1], delay: index * 0.05 }}
      className={cn(
        "flex min-w-0 flex-col gap-3 rounded-lg border border-border bg-card p-5 shadow-card transition-shadow duration-normal hover:shadow-md",
        className,
      )}
    >
      <div className="flex items-center gap-3">
        <span className={iconTile({ tone })}>
          <Icon className="size-[18px]" strokeWidth={1.9} />
        </span>
        <span className="truncate text-body-md font-medium text-foreground">{label}</span>
      </div>

      {isLoading ? (
        <div className="flex flex-col gap-2">
          <Skeleton className="h-8 w-28" />
          <Skeleton className="h-4 w-36" />
        </div>
      ) : (
        <div className="flex flex-col gap-1">
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <AnimatedNumber
              value={value}
              format={format}
              className="text-[1.75rem] font-bold leading-none tracking-tight text-foreground tabular-nums"
            />
            {hasDelta && (
              <span
                className={cn(
                  "inline-flex items-center gap-0.5 text-body-sm font-semibold tabular-nums",
                  isGood ? "text-success" : "text-danger",
                )}
              >
                {isUp ? <ArrowUpRight className="size-3.5" strokeWidth={2.4} /> : <ArrowDown className="size-3.5" strokeWidth={2.4} />}
                {Math.abs(delta as number).toFixed(1)}
                {deltaUnit}
              </span>
            )}
          </div>
          {caption && <p className="truncate text-body-sm text-muted-foreground">{caption}</p>}
        </div>
      )}
    </motion.div>
  );
}

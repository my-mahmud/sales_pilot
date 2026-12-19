"use client";

import { motion } from "framer-motion";
import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

export interface PanelProps {
  title: string;
  /** Right side of the header: a toggle, a select or a link. */
  action?: ReactNode;
  children: ReactNode;
  /** Order on the page, used to stagger the entrance after the KPI row. */
  index?: number;
  className?: string;
  bodyClassName?: string;
}

/** The dashboard's card: white, bordered, a title row and a body. */
export function Panel({ title, action, children, index = 0, className, bodyClassName }: PanelProps): React.ReactElement {
  return (
    <motion.section
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.42, ease: [0.22, 1, 0.36, 1], delay: 0.25 + index * 0.06 }}
      className={cn("flex min-w-0 flex-col rounded-lg border border-border bg-card shadow-card", className)}
      aria-label={title}
    >
      <header className="flex min-h-[3.5rem] items-center justify-between gap-3 px-5 pt-4">
        <h2 className="text-body-lg font-semibold text-foreground">{title}</h2>
        {action}
      </header>
      <div className={cn("flex flex-1 flex-col px-5 pb-5 pt-3", bodyClassName)}>{children}</div>
    </motion.section>
  );
}

export interface SegmentedToggleProps<T extends string> {
  value: T;
  options: { value: T; label: string }[];
  onChange: (value: T) => void;
  label: string;
}

/** Two or three mutually exclusive views (Daily / Weekly), with a sliding indicator. */
export function SegmentedToggle<T extends string>({ value, options, onChange, label }: SegmentedToggleProps<T>): React.ReactElement {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-md border border-border bg-secondary p-0.5">
      {options.map((o) => {
        const active = o.value === value;
        return (
          <button
            key={o.value}
            type="button"
            role="radio"
            aria-checked={active}
            onClick={() => onChange(o.value)}
            className={cn(
              "relative h-7 rounded-[5px] px-3 text-body-sm font-medium transition-colors duration-fast focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              active ? "text-foreground" : "text-muted-foreground hover:text-foreground",
            )}
          >
            {active && (
              <motion.span
                layoutId={`seg-${label}`}
                className="absolute inset-0 rounded-[5px] bg-card shadow-xs"
                transition={{ type: "spring", stiffness: 500, damping: 38 }}
              />
            )}
            <span className="relative">{o.label}</span>
          </button>
        );
      })}
    </div>
  );
}

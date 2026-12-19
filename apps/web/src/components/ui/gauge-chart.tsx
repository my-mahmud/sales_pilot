"use client";

import { motion, useReducedMotion } from "framer-motion";
import { useId, type ReactNode } from "react";

export interface GaugeChartProps {
  /** 0–100. */
  value: number;
  /** Shown in the middle under the arc (value, label, note). */
  children?: ReactNode;
  /** Accessible description of what the gauge measures. */
  label: string;
  className?: string;
}

const R = 80;
const CX = 100;
const CY = 100;
const ARC = Math.PI * R; // length of the half circle

/**
 * A half-circle gauge: a red → amber → green track, with the filled part
 * drawn to `value`. The fill animates on mount (instant with reduced motion).
 */
export function GaugeChart({ value, children, label, className }: GaugeChartProps): React.ReactElement {
  const id = useId().replace(/:/g, "");
  const reduce = useReducedMotion();
  const clamped = Math.max(0, Math.min(100, value));
  const path = `M ${CX - R} ${CY} A ${R} ${R} 0 0 1 ${CX + R} ${CY}`;

  return (
    <div className={className}>
      <div className="relative mx-auto w-full max-w-[15rem]">
        <svg viewBox="0 0 200 112" className="w-full" role="img" aria-label={`${label}: ${Math.round(clamped)} out of 100`}>
          <defs>
            <linearGradient id={`g-${id}`} x1="0" x2="1" y1="0" y2="0">
              <stop offset="0%" stopColor="hsl(var(--danger))" />
              <stop offset="45%" stopColor="hsl(var(--warning))" />
              <stop offset="100%" stopColor="hsl(var(--success))" />
            </linearGradient>
          </defs>
          <path d={path} fill="none" stroke="hsl(var(--muted))" strokeWidth={14} strokeLinecap="round" />
          <motion.path
            d={path}
            fill="none"
            stroke={`url(#g-${id})`}
            strokeWidth={14}
            strokeLinecap="round"
            strokeDasharray={ARC}
            initial={{ strokeDashoffset: reduce ? ARC * (1 - clamped / 100) : ARC }}
            animate={{ strokeDashoffset: ARC * (1 - clamped / 100) }}
            transition={{ duration: 1.1, ease: [0.22, 1, 0.36, 1], delay: 0.15 }}
          />
        </svg>
        <div className="absolute inset-x-0 bottom-0 flex flex-col items-center">{children}</div>
      </div>
    </div>
  );
}

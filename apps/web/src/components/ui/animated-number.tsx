"use client";

import { animate, useReducedMotion } from "framer-motion";
import { useEffect, useRef, useState } from "react";

export interface AnimatedNumberProps {
  value: number;
  /** Turns the in-between number into text, e.g. `(n) => n.toFixed(1) + "%"`. Defaults to a grouped integer. */
  format?: (value: number) => string;
  /** Seconds. */
  duration?: number;
  className?: string;
}

const defaultFormat = (n: number): string => Math.round(n).toLocaleString();

/**
 * Counts from the previous value to the new one with an ease-out curve.
 * Reduced motion: shows the final value at once. The final value is always
 * what screen readers get, so nothing is announced mid-count.
 */
export function AnimatedNumber({ value, format = defaultFormat, duration = 0.9, className }: AnimatedNumberProps): React.ReactElement {
  const reduce = useReducedMotion();
  const from = useRef(0);
  const [display, setDisplay] = useState(() => (reduce ? value : 0));

  useEffect(() => {
    if (reduce) {
      setDisplay(value);
      from.current = value;
      return;
    }
    const controls = animate(from.current, value, {
      duration,
      ease: [0.22, 1, 0.36, 1],
      onUpdate: setDisplay,
    });
    from.current = value;
    return () => controls.stop();
  }, [value, duration, reduce]);

  return (
    <span className={className}>
      <span aria-hidden="true">{format(display)}</span>
      <span className="sr-only">{format(value)}</span>
    </span>
  );
}

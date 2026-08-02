"use client";

import { motion, type Variants } from "framer-motion";
import type { ReactNode } from "react";
import { fadeInUp, staggerContainer, staggerItem } from "@/motion/variants";

export interface RevealProps {
  children: ReactNode;
  className?: string;
  /** Extra scroll-in delay in seconds, for staggering siblings without a container. */
  delay?: number;
  variants?: Variants;
  as?: "div" | "span";
}

/** Scroll-triggered fade/rise entrance — the landing page's single source of scroll-reveal motion. */
export function Reveal({ children, className, delay = 0, variants = fadeInUp, as = "div" }: RevealProps): React.ReactElement {
  const Component = motion[as];

  return (
    <Component
      className={className}
      initial="hidden"
      whileInView="visible"
      viewport={{ once: true, margin: "-80px" }}
      variants={variants}
      transition={delay ? { delay } : undefined}
    >
      {children}
    </Component>
  );
}

export interface RevealGroupProps {
  children: ReactNode;
  className?: string;
}

/** Stagger-reveals its direct `RevealItem` children as a group scrolls into view. */
export function RevealGroup({ children, className }: RevealGroupProps): React.ReactElement {
  return (
    <motion.div
      className={className}
      initial="hidden"
      whileInView="visible"
      viewport={{ once: true, margin: "-80px" }}
      variants={staggerContainer}
    >
      {children}
    </motion.div>
  );
}

export function RevealItem({ children, className }: RevealGroupProps): React.ReactElement {
  return (
    <motion.div className={className} variants={staggerItem}>
      {children}
    </motion.div>
  );
}

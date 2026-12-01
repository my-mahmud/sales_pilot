"use client";

import { motion, MotionConfig } from "framer-motion";
import { useState, type PointerEvent } from "react";
import {
  Bot,
  Building2,
  Cloud,
  FileText,
  Globe,
  Layers,
  Linkedin,
  Mail,
  MessagesSquare,
  PlugZap,
  Users,
  Webhook,
  type IconComponent,
} from "@/icons";
import { cn } from "@/lib/utils";
import { duration, easing } from "@/motion/tokens";
import { staggerContainer, staggerItem } from "@/motion/variants";
import { Reveal } from "./reveal";

type Category = "Email" | "CRM" | "Prospecting" | "Workspace" | "Automation" | "AI & Cloud";

const CATEGORY_TONES: Record<Category, string> = {
  Email: "bg-chart-2/10 text-chart-2",
  CRM: "bg-chart-1/10 text-chart-1",
  Prospecting: "bg-chart-4/10 text-chart-4",
  Workspace: "bg-chart-3/10 text-chart-3",
  Automation: "bg-chart-5/10 text-chart-5",
  "AI & Cloud": "bg-info/10 text-info",
};

const INTEGRATIONS: { name: string; icon: IconComponent; category: Category }[] = [
  { name: "Google Workspace", icon: Mail, category: "Email" },
  { name: "Microsoft 365", icon: Building2, category: "Email" },
  { name: "HubSpot", icon: Layers, category: "CRM" },
  { name: "Salesforce", icon: Cloud, category: "CRM" },
  { name: "Apollo.io", icon: Users, category: "Prospecting" },
  { name: "LinkedIn", icon: Linkedin, category: "Prospecting" },
  { name: "Slack", icon: MessagesSquare, category: "Workspace" },
  { name: "Notion", icon: FileText, category: "Workspace" },
  { name: "Zapier", icon: PlugZap, category: "Automation" },
  { name: "Webhooks", icon: Webhook, category: "Automation" },
  { name: "OpenAI", icon: Bot, category: "AI & Cloud" },
  { name: "AWS", icon: Globe, category: "AI & Cloud" },
];

const FILTERS = ["All", ...(Object.keys(CATEGORY_TONES) as Category[])] as const;
type Filter = (typeof FILTERS)[number];

/** Feeds the cursor position to the card's spotlight gradient without re-rendering. */
function trackSpotlight(event: PointerEvent<HTMLDivElement>): void {
  const card = event.currentTarget;
  const bounds = card.getBoundingClientRect();
  card.style.setProperty("--spot-x", `${event.clientX - bounds.left}px`);
  card.style.setProperty("--spot-y", `${event.clientY - bounds.top}px`);
}

/** Integrations showcase: filterable cards with a cursor-following highlight. */
export function Trusted(): React.ReactElement {
  const [filter, setFilter] = useState<Filter>("All");

  const matches = INTEGRATIONS.filter(({ category }) => filter === "All" || category === filter);
  // Matches move to the front and the rest dim, so filtering never changes the section height.
  const ordered = [...matches, ...INTEGRATIONS.filter((item) => !matches.includes(item))];

  return (
    <MotionConfig reducedMotion="user">
      <section
        aria-labelledby="integrations-heading"
        className="relative overflow-hidden border-y border-border/60 bg-muted/30 py-16 sm:py-20"
      >
        <div
          aria-hidden="true"
          className="pointer-events-none absolute left-1/2 top-0 h-px w-full max-w-3xl -translate-x-1/2 bg-gradient-to-r from-transparent via-primary/60 to-transparent"
        />

        <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
          <Reveal className="flex flex-col items-center gap-6 text-center">
            <h2
              id="integrations-heading"
              className="text-balance font-display text-heading-2 font-semibold text-foreground"
            >
              Integrates with the tools <span className="text-primary">your team already uses</span>
            </h2>

            <div role="group" aria-label="Filter integrations" className="flex flex-wrap justify-center gap-2">
              {FILTERS.map((option) => {
                const isActive = option === filter;
                return (
                  <button
                    key={option}
                    type="button"
                    aria-pressed={isActive}
                    onClick={() => setFilter(option)}
                    className={cn(
                      "relative rounded-full border px-4 py-2 text-body-sm font-medium transition-colors duration-fast ease-standard",
                      isActive
                        ? "border-transparent text-primary-foreground"
                        : "border-border text-muted-foreground hover:border-primary/40 hover:text-foreground",
                    )}
                  >
                    {isActive && (
                      <motion.span
                        layoutId="integration-filter"
                        aria-hidden="true"
                        className="absolute inset-0 rounded-full bg-primary"
                        transition={{ duration: duration.slow, ease: easing.emphasized }}
                      />
                    )}
                    <span className="relative">{option}</span>
                  </button>
                );
              })}
            </div>
            <p aria-live="polite" className="sr-only">
              {`${matches.length} integrations: ${matches.map(({ name }) => name).join(", ")}`}
            </p>
          </Reveal>

          <motion.ul
            className="mt-10 grid grid-cols-2 gap-4 md:grid-cols-3 lg:grid-cols-4"
            initial="hidden"
            whileInView="visible"
            viewport={{ once: true, margin: "-80px" }}
            variants={staggerContainer}
          >
            {ordered.map(({ name, icon: Icon, category }) => {
              const isMatch = filter === "All" || category === filter;
              return (
                <motion.li
                  key={name}
                  layout="position"
                  variants={staggerItem}
                  transition={{ layout: { duration: duration.slow, ease: easing.emphasized } }}
                >
                  <div
                    onPointerMove={trackSpotlight}
                    className={cn(
                      "group relative flex h-full flex-col items-start gap-3 overflow-hidden rounded-lg border border-border/60 bg-card p-4 shadow-card transition-all duration-normal ease-standard hover:-translate-y-1 hover:border-primary/50 hover:shadow-lg sm:flex-row sm:items-center",
                      !isMatch && "opacity-30 hover:opacity-100",
                    )}
                  >
                    <span
                      aria-hidden="true"
                      className="pointer-events-none absolute inset-0 bg-[radial-gradient(180px_circle_at_var(--spot-x,50%)_var(--spot-y,50%),hsl(var(--primary)/0.14),transparent)] opacity-0 transition-opacity duration-normal group-hover:opacity-100"
                    />
                    <span
                      className={cn(
                        "relative flex size-10 shrink-0 items-center justify-center rounded-md transition-transform duration-normal ease-emphasized group-hover:scale-110",
                        CATEGORY_TONES[category],
                      )}
                    >
                      <Icon className="size-5" />
                    </span>
                    <span className="relative flex min-w-0 flex-col">
                      <span className="text-body-md font-semibold text-foreground">{name}</span>
                      <span className="text-caption text-muted-foreground">{category}</span>
                    </span>
                  </div>
                </motion.li>
              );
            })}
          </motion.ul>
        </div>
      </section>
    </MotionConfig>
  );
}

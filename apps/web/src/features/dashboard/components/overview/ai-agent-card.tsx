"use client";

import Link from "next/link";
import { motion } from "framer-motion";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { MessageCircleReply, ScanSearch, Sparkles, WandSparkles, type IconComponent } from "@/icons";
import type { AIUsageAnalyticsResponse } from "../../types";

const CAPABILITIES: { label: string; description: string; icon: IconComponent; jobTypes: string[] }[] = [
  { label: "Lead research", description: "Researches companies and prospects", icon: ScanSearch, jobTypes: ["research_company", "analyze_prospect"] },
  { label: "Personalized emails", description: "Writes a first draft for each lead", icon: WandSparkles, jobTypes: ["generate_email"] },
  { label: "Reply handling", description: "Sorts replies and drafts answers", icon: MessageCircleReply, jobTypes: ["classify_reply", "propose_meeting_reply"] },
];

export interface AiAgentCardProps {
  usage: AIUsageAnalyticsResponse | undefined;
  isLoading: boolean;
  index?: number;
  className?: string;
}

/** The dashboard's one dark card: what the AI agent does, and how much of it ran. */
export function AiAgentCard({ usage, isLoading, index = 0, className }: AiAgentCardProps): React.ReactElement {
  const jobs = new Map((usage?.by_job_type ?? []).map((j) => [j.job_type, j.job_count]));

  return (
    <motion.section
      initial={{ opacity: 0, y: 12 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.42, ease: [0.22, 1, 0.36, 1], delay: 0.25 + index * 0.06 }}
      aria-label="AI sales agent"
      className={`relative flex min-w-0 flex-col overflow-hidden rounded-lg bg-sidebar p-5 text-sidebar-foreground shadow-card ${className ?? ""}`}
    >
      {/* Soft indigo glow in the corner: the only decoration on the page. */}
      <div aria-hidden="true" className="pointer-events-none absolute -right-16 -top-20 size-56 rounded-full bg-primary/35 blur-3xl" />

      <div className="relative flex items-center gap-3">
        <span className="flex size-9 items-center justify-center rounded-md bg-primary text-primary-foreground shadow-[0_6px_16px_-6px_hsl(var(--primary))]">
          <Sparkles className="size-[18px]" />
        </span>
        <div className="flex flex-col">
          <h2 className="text-body-lg font-semibold">AI sales agent</h2>
          <span className="flex items-center gap-1.5 text-caption text-sidebar-muted">
            <span className="relative flex size-1.5">
              <span className="absolute inline-flex size-full animate-ping rounded-full bg-success opacity-60 motion-reduce:animate-none" />
              <span className="relative inline-flex size-1.5 rounded-full bg-success" />
            </span>
            Working on your campaigns
          </span>
        </div>
      </div>

      <ul className="relative mt-5 flex flex-1 flex-col gap-2">
        {CAPABILITIES.map((c) => {
          const runs = c.jobTypes.reduce((a, t) => a + (jobs.get(t) ?? 0), 0);
          return (
            <li key={c.label} className="flex items-center gap-3 rounded-md bg-sidebar-card px-3 py-2.5">
              <c.icon className="size-4 shrink-0 text-sidebar-muted" />
              <div className="flex min-w-0 flex-1 flex-col">
                <span className="text-body-sm font-medium">{c.label}</span>
                <span className="truncate text-caption text-sidebar-muted">{c.description}</span>
              </div>
              {isLoading ? (
                <Skeleton className="h-4 w-8 bg-sidebar-accent" />
              ) : (
                <span className="text-body-sm font-semibold tabular-nums" title="Runs in the latest daily usage report">
                  {runs.toLocaleString()}
                </span>
              )}
            </li>
          );
        })}
      </ul>

      <p className="relative mt-3 text-caption text-sidebar-muted">Runs in the latest daily usage report</p>

      <Button asChild className="relative mt-4 w-full">
        <Link href="/ai/agents">Open AI agent</Link>
      </Button>
    </motion.section>
  );
}

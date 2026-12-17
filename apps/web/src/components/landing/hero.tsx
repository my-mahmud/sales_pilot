"use client";

import * as React from "react";
import Link from "next/link";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  ArrowRight,
  Bot,
  Building2,
  CalendarDays,
  CheckCircle2,
  Database,
  Loader2,
  Mail,
  Play,
  RefreshCw,
  Send,
  Sparkles,
  TrendingUp,
  type IconComponent,
} from "@/icons";
import { staggerContainer, staggerItem } from "@/motion/variants";
import { cn } from "@/lib/utils";

const PRODUCT_FACTS: { icon: IconComponent; label: string }[] = [
  { icon: Building2, label: "AI company research" },
  { icon: Mail, label: "Personalized emails" },
  { icon: RefreshCw, label: "Automatic follow-ups" },
  { icon: Database, label: "CRM sync" },
];

const AGENT_STEPS: { icon: IconComponent; label: string; detail: string }[] = [
  { icon: Building2, label: "Researching Northwind Labs", detail: "Series B · 120 employees · hiring 4 SDRs" },
  { icon: Sparkles, label: "Drafting personalized email", detail: "Referencing their new EU expansion" },
  { icon: Send, label: "Sending & scheduling follow-ups", detail: "Day 3 and day 7 follow-ups queued" },
  { icon: CalendarDays, label: "Meeting booked", detail: "Thu, 10:30 AM · synced to HubSpot" },
];

const STEP_INTERVAL_MS = 2200;

function useAgentStep(): number {
  const reduceMotion = useReducedMotion();
  const [step, setStep] = React.useState(reduceMotion ? AGENT_STEPS.length - 1 : 0);

  React.useEffect(() => {
    if (reduceMotion) return;
    const id = window.setInterval(() => {
      setStep((s) => (s + 1) % AGENT_STEPS.length);
    }, STEP_INTERVAL_MS);
    return () => window.clearInterval(id);
  }, [reduceMotion]);

  return step;
}

function AgentPreview(): React.ReactElement {
  const step = useAgentStep();
  const current = AGENT_STEPS[step]!;

  return (
    <Card padding="none" className="relative overflow-hidden shadow-floating">
      {/* Window chrome */}
      <div className="flex items-center justify-between border-b border-border px-4 py-3">
        <div className="flex items-center gap-2">
          <span className="flex size-7 items-center justify-center rounded-md bg-primary/10 text-primary">
            <Bot className="size-4" />
          </span>
          <span className="text-body-sm font-medium text-foreground">SalesPilot Agent</span>
        </div>
        <span className="inline-flex items-center gap-1.5 text-caption font-medium text-success">
          <span className="relative flex size-2">
            <span className="absolute inline-flex size-full animate-ping rounded-full bg-success opacity-60" />
            <span className="relative inline-flex size-2 rounded-full bg-success" />
          </span>
          Live
        </span>
      </div>

      {/* Step timeline */}
      <ol className="flex flex-col gap-1 p-3" aria-label="Agent progress">
        {AGENT_STEPS.map(({ icon: Icon, label }, i) => {
          const done = i < step;
          const active = i === step;
          return (
            <li
              key={label}
              className={cn(
                "flex items-center gap-3 rounded-lg px-3 py-2 transition-colors duration-300",
                active && "bg-primary/10",
              )}
            >
              <span
                className={cn(
                  "flex size-7 shrink-0 items-center justify-center rounded-full border transition-colors duration-300",
                  done && "border-success/30 bg-success/10 text-success",
                  active && "border-primary/30 bg-primary text-primary-foreground",
                  !done && !active && "border-border text-muted-foreground",
                )}
              >
                {done ? (
                  <CheckCircle2 className="size-4" />
                ) : active && i < AGENT_STEPS.length - 1 ? (
                  <Loader2 className="size-4 animate-spin" />
                ) : (
                  <Icon className="size-4" />
                )}
              </span>
              <span
                className={cn(
                  "text-body-sm transition-colors duration-300",
                  active ? "font-medium text-foreground" : "text-muted-foreground",
                )}
              >
                {label}
              </span>
            </li>
          );
        })}
      </ol>

      {/* Active step detail */}
      <div className="border-t border-border bg-muted/40 p-4">
        <AnimatePresence mode="wait">
          <motion.div
            key={step}
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -6 }}
            transition={{ duration: 0.25 }}
            className="flex flex-col gap-2"
          >
            <span className="text-caption font-medium uppercase tracking-wide text-muted-foreground">
              {current.label}
            </span>
            {step === 1 ? (
              <div className="rounded-lg border border-border bg-background p-3 text-body-sm text-foreground">
                <p className="font-medium">Subject: Scaling Northwind&apos;s EU pipeline</p>
                <p className="mt-1 text-muted-foreground">
                  Hi Dana, congrats on the Berlin launch. Teams adding SDRs mid-expansion often
                  lose weeks to manual research…
                </p>
              </div>
            ) : (
              <p className="text-body-sm text-foreground">{current.detail}</p>
            )}
          </motion.div>
        </AnimatePresence>
      </div>
    </Card>
  );
}

const FLOAT_STATS: { icon: IconComponent; label: string; value: string; className: string }[] = [
  {
    icon: CalendarDays,
    label: "Meetings booked",
    value: "128 this month",
    className: "-left-6 top-10 hidden sm:flex",
  },
  {
    icon: TrendingUp,
    label: "Reply rate",
    value: "18.4% · +5.1pt",
    className: "-bottom-6 -right-4 hidden sm:flex",
  },
];

export function Hero(): React.ReactElement {
  return (
    <section className="relative overflow-hidden pb-20 pt-32 sm:pb-28 sm:pt-40">
      {/* Ambient backdrop: soft glow + faint grid */}
      <div aria-hidden="true" className="pointer-events-none absolute inset-0 -z-10">
        <div className="absolute inset-0 bg-[linear-gradient(to_right,hsl(var(--border)/0.5)_1px,transparent_1px),linear-gradient(to_bottom,hsl(var(--border)/0.5)_1px,transparent_1px)] bg-[size:48px_48px] [mask-image:radial-gradient(ellipse_at_top,black_30%,transparent_70%)]" />
        <div className="absolute left-1/4 top-[-10%] size-[560px] -translate-x-1/2 rounded-full bg-primary/15 blur-[120px]" />
        <div className="absolute right-0 top-1/3 size-[420px] rounded-full bg-info/10 blur-[110px]" />
      </div>

      <div className="mx-auto grid max-w-7xl grid-cols-1 items-center gap-14 px-4 sm:px-6 lg:grid-cols-[1.1fr_1fr] lg:gap-16 lg:px-8">
        <motion.div
          initial="hidden"
          animate="visible"
          variants={staggerContainer}
          className="flex min-w-0 flex-col items-center gap-6 text-center lg:items-start lg:text-left"
        >
          <motion.div variants={staggerItem}>
            <Badge variant="soft" className="gap-1.5 px-3 py-1">
              <Sparkles className="size-3.5" />
              Your AI Sales Team That Never Sleeps
            </Badge>
          </motion.div>

          <motion.h1
            variants={staggerItem}
            className="text-balance font-display text-heading-1 font-semibold text-foreground sm:text-display-sm xl:text-display-md"
          >
            Your pipeline, <span className="text-primary">on autopilot.</span>
          </motion.h1>

          <motion.p
            variants={staggerItem}
            className="max-w-xl text-body-lg text-muted-foreground xl:text-body-xl"
          >
            SalesPilot AI researches prospects, writes personalized emails, follows up, and updates
            your CRM, so your team spends its time closing deals instead of chasing them.
          </motion.p>

          <motion.div
            variants={staggerItem}
            className="flex w-full flex-col justify-center gap-3 sm:w-auto sm:flex-row lg:justify-start"
          >
            <Button size="lg" variant="primary" asChild>
              <Link href="/register">
                Start Free Trial
                <ArrowRight className="size-4" />
              </Link>
            </Button>
            <Button size="lg" variant="outline" asChild>
              <Link href="#how-it-works">
                <Play className="size-4" />
                See How It Works
              </Link>
            </Button>
          </motion.div>

          <motion.p variants={staggerItem} className="text-caption text-muted-foreground">
            14-day free trial · No credit card required
          </motion.p>

          <motion.ul
            variants={staggerItem}
            className="grid grid-cols-2 gap-x-6 gap-y-2 pt-2"
          >
            {PRODUCT_FACTS.map(({ icon: Icon, label }) => (
              <li key={label} className="flex items-center gap-2 text-body-sm text-muted-foreground">
                <Icon className="size-4 shrink-0 text-primary" />
                {label}
              </li>
            ))}
          </motion.ul>
        </motion.div>

        <motion.div
          className="relative mx-auto w-full max-w-md lg:max-w-lg"
          initial={{ opacity: 0, y: 24, scale: 0.97 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          transition={{ duration: 0.5, delay: 0.15, ease: [0.2, 0, 0, 1] }}
        >
          <AgentPreview />

          {FLOAT_STATS.map(({ icon: Icon, label, value, className }, i) => (
            <motion.div
              key={label}
              className={cn(
                "absolute z-10 items-center gap-3 rounded-xl border border-border bg-background/90 px-3 py-2 shadow-floating backdrop-blur",
                className,
              )}
              initial={{ opacity: 0, y: 12 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ duration: 0.4, delay: 0.45 + i * 0.15 }}
            >
              <span className="flex size-8 items-center justify-center rounded-lg bg-success/10 text-success">
                <Icon className="size-4" />
              </span>
              <span className="flex flex-col">
                <span className="text-caption text-muted-foreground">{label}</span>
                <span className="text-body-sm font-semibold text-foreground">{value}</span>
              </span>
            </motion.div>
          ))}
        </motion.div>
      </div>
    </section>
  );
}

"use client";

import Link from "next/link";
import { motion } from "framer-motion";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { LineChart } from "@/components/charts/line-chart";
import type { ChartConfig } from "@/components/charts/chart-container";
import { ArrowRight, Bot, CheckCircle2, Mail, Sparkles, Star, Target, Zap } from "@/icons";
import { staggerContainer, staggerItem } from "@/motion/variants";
import { getInitials } from "@/lib/utils";

const chartData = [
  { week: "W1", replies: 12 },
  { week: "W2", replies: 19 },
  { week: "W3", replies: 24 },
  { week: "W4", replies: 21 },
  { week: "W5", replies: 34 },
  { week: "W6", replies: 41 },
];

const chartConfig: ChartConfig = {
  replies: { label: "Replies", color: "hsl(var(--chart-1))" },
};

const AVATAR_NAMES = ["Amelia Cho", "Diego Ruiz", "Priya Nair", "Sam Wexler"];

function FloatingCard({
  className,
  delay,
  icon: Icon,
  title,
  subtitle,
  tone = "primary",
}: {
  className: string;
  delay: number;
  icon: typeof Bot;
  title: string;
  subtitle: string;
  tone?: "primary" | "info" | "warning";
}): React.ReactElement {
  const toneClass = {
    primary: "bg-primary/10 text-primary",
    info: "bg-info/10 text-info",
    warning: "bg-warning/10 text-warning",
  }[tone];

  return (
    <motion.div
      className={className}
      initial={{ opacity: 0, y: 16, scale: 0.94 }}
      animate={{ opacity: 1, y: [0, -8, 0], scale: 1 }}
      transition={{
        opacity: { duration: 0.5, delay },
        scale: { duration: 0.5, delay },
        y: { duration: 4.5, repeat: Infinity, ease: "easeInOut", delay: delay + 0.5 },
      }}
    >
      <Card padding="sm" className="flex w-48 items-center gap-3 shadow-floating">
        <span className={`flex size-9 shrink-0 items-center justify-center rounded-md ${toneClass}`}>
          <Icon className="size-4" />
        </span>
        <div className="flex min-w-0 flex-col">
          <span className="truncate text-body-sm font-semibold text-foreground">{title}</span>
          <span className="truncate text-caption text-muted-foreground">{subtitle}</span>
        </div>
      </Card>
    </motion.div>
  );
}

export function Hero(): React.ReactElement {
  return (
    <section className="relative overflow-hidden pb-16 pt-32 sm:pb-24 sm:pt-40">
      {/* Ambient gradient backdrop */}
      <div aria-hidden="true" className="pointer-events-none absolute inset-0 -z-10">
        <div className="absolute left-1/2 top-[-10%] size-[640px] -translate-x-1/2 rounded-full bg-primary/15 blur-[120px]" />
        <div className="absolute right-[-10%] top-1/3 size-[420px] rounded-full bg-info/10 blur-[110px]" />
      </div>

      <div className="mx-auto grid max-w-7xl grid-cols-1 items-center gap-16 px-4 sm:px-6 lg:grid-cols-2 lg:gap-12 lg:px-8">
        <motion.div
          initial="hidden"
          animate="visible"
          variants={staggerContainer}
          className="flex flex-col items-start gap-6"
        >
          <motion.div variants={staggerItem}>
            <Badge variant="soft" className="gap-1.5 px-3 py-1">
              <Sparkles className="size-3.5" />
              Your AI Sales Team That Never Sleeps
            </Badge>
          </motion.div>

          <motion.h1
            variants={staggerItem}
            className="text-balance font-display text-display-md font-semibold tracking-tight text-foreground sm:text-display-lg"
          >
            Automate Prospecting.
            <br />
            Personalize Outreach.
            <br />
            <span className="text-primary">Book More Meetings.</span>
          </motion.h1>

          <motion.p variants={staggerItem} className="max-w-xl text-balance text-body-xl text-muted-foreground">
            SalesPilot AI researches prospects, discovers company pain points, writes highly
            personalized emails, follows up automatically, and updates your CRM — so your team can
            focus on closing deals instead of repetitive work.
          </motion.p>

          <motion.div variants={staggerItem} className="flex flex-col gap-3 sm:flex-row">
            <Button size="lg" variant="primary" asChild>
              <Link href="/register">
                Start Free Trial
                <ArrowRight className="size-4" />
              </Link>
            </Button>
            <Button size="lg" variant="outline" asChild>
              <Link href="#how-it-works">Book a Demo</Link>
            </Button>
          </motion.div>

          <motion.div variants={staggerItem} className="flex flex-wrap items-center gap-4 pt-2">
            <div className="flex -space-x-2">
              {AVATAR_NAMES.map((name) => (
                <Avatar key={name} size="sm" fallback={getInitials(name)} className="ring-2 ring-background" />
              ))}
            </div>
            <div className="flex flex-col">
              <div className="flex items-center gap-0.5 text-warning">
                {Array.from({ length: 5 }).map((_, i) => (
                  <Star key={i} className="size-3.5 fill-current" />
                ))}
              </div>
              <span className="text-body-sm text-muted-foreground">
                Trusted by 300+ revenue teams
              </span>
            </div>
          </motion.div>
        </motion.div>

        <div className="relative mx-auto w-full max-w-lg py-10 lg:mx-0">
          <motion.div
            initial={{ opacity: 0, y: 24, scale: 0.97 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            transition={{ duration: 0.5, delay: 0.15, ease: [0.2, 0, 0, 1] }}
          >
            <Card padding="none" className="overflow-hidden shadow-floating">
              <div className="flex items-center gap-1.5 border-b border-border px-4 py-3">
                <span className="size-2.5 rounded-full bg-danger/60" />
                <span className="size-2.5 rounded-full bg-warning/60" />
                <span className="size-2.5 rounded-full bg-success/60" />
                <span className="ml-3 text-caption text-muted-foreground">app.salespilot.ai/dashboard</span>
              </div>
              <div className="flex flex-col gap-4 p-5">
                <div className="grid grid-cols-2 gap-3">
                  <div className="rounded-md bg-muted p-3">
                    <span className="text-caption text-muted-foreground">Meetings booked</span>
                    <p className="text-heading-3 font-semibold text-foreground">128</p>
                    <span className="inline-flex items-center gap-1 text-caption font-medium text-success">
                      <CheckCircle2 className="size-3" /> +32% this month
                    </span>
                  </div>
                  <div className="rounded-md bg-muted p-3">
                    <span className="text-caption text-muted-foreground">Reply rate</span>
                    <p className="text-heading-3 font-semibold text-foreground">18.4%</p>
                    <span className="inline-flex items-center gap-1 text-caption font-medium text-success">
                      <CheckCircle2 className="size-3" /> +5.1pt
                    </span>
                  </div>
                </div>
                <div className="rounded-md border border-border p-3">
                  <span className="text-caption font-medium text-muted-foreground">Weekly replies</span>
                  <LineChart
                    data={chartData}
                    config={chartConfig}
                    xKey="week"
                    height={140}
                    showLegend={false}
                  />
                </div>
              </div>
            </Card>
          </motion.div>

          <FloatingCard
            className="absolute -left-6 -top-8 hidden sm:block"
            delay={0.5}
            icon={Mail}
            title="Email generated"
            subtitle="Personalized for Acme Corp"
            tone="primary"
          />
          <FloatingCard
            className="absolute -right-6 top-1/2 hidden sm:block"
            delay={0.7}
            icon={Target}
            title="Lead scored 92/100"
            subtitle="High intent · VP Sales"
            tone="info"
          />
          <FloatingCard
            className="absolute -bottom-2 left-8 hidden sm:block"
            delay={0.9}
            icon={Zap}
            title="CRM synced"
            subtitle="HubSpot · 2s ago"
            tone="warning"
          />
        </div>
      </div>
    </section>
  );
}

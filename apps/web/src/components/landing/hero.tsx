"use client";

import Link from "next/link";
import { motion } from "framer-motion";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { LineChart } from "@/components/charts/line-chart";
import type { ChartConfig } from "@/components/charts/chart-container";
import {
  ArrowRight,
  Building2,
  CheckCircle2,
  Database,
  Mail,
  RefreshCw,
  Sparkles,
  type IconComponent,
} from "@/icons";
import { staggerContainer, staggerItem } from "@/motion/variants";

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

const STATS = [
  { label: "Meetings booked", value: "128", change: "+32% this month" },
  { label: "Reply rate", value: "18.4%", change: "+5.1pt" },
];

const PRODUCT_FACTS: { icon: IconComponent; label: string }[] = [
  { icon: Building2, label: "AI company research" },
  { icon: Mail, label: "Personalized emails" },
  { icon: RefreshCw, label: "Automatic follow-ups" },
  { icon: Database, label: "CRM sync" },
];

export function Hero(): React.ReactElement {
  return (
    <section className="relative overflow-hidden pb-16 pt-32 sm:pb-24 sm:pt-40">
      {/* Ambient gradient backdrop */}
      <div aria-hidden="true" className="pointer-events-none absolute inset-0 -z-10">
        <div className="absolute left-1/2 top-[-10%] size-[640px] -translate-x-1/2 rounded-full bg-primary/15 blur-[120px]" />
        <div className="absolute left-1/2 top-1/2 h-[420px] w-full max-w-5xl -translate-x-1/2 rounded-full bg-info/10 blur-[110px]" />
      </div>

      <div className="mx-auto flex max-w-7xl flex-col items-center gap-14 px-4 sm:gap-16 sm:px-6 lg:px-8">
        <motion.div
          initial="hidden"
          animate="visible"
          variants={staggerContainer}
          className="flex max-w-4xl flex-col items-center gap-6 text-center"
        >
          <motion.div variants={staggerItem}>
            <Badge variant="soft" className="gap-1.5 px-3 py-1">
              <Sparkles className="size-3.5" />
              Your AI Sales Team That Never Sleeps
            </Badge>
          </motion.div>

          <motion.h1
            variants={staggerItem}
            className="text-balance font-display text-display-sm font-semibold text-foreground sm:text-display-lg"
          >
            Automate prospecting. Personalize outreach.{" "}
            <span className="text-primary">Book more meetings.</span>
          </motion.h1>

          <motion.p variants={staggerItem} className="max-w-2xl text-balance text-body-xl text-muted-foreground">
            SalesPilot AI researches prospects, writes personalized emails, follows up, and updates
            your CRM, so your team can focus on closing deals.
          </motion.p>

          <motion.div
            variants={staggerItem}
            className="flex w-full flex-col justify-center gap-3 sm:w-auto sm:flex-row"
          >
            <Button size="lg" variant="primary" asChild>
              <Link href="/register">
                Start Free Trial
                <ArrowRight className="size-4" />
              </Link>
            </Button>
            <Button size="lg" variant="outline" asChild>
              <Link href="#how-it-works">See Demo</Link>
            </Button>
          </motion.div>

          <motion.ul
            variants={staggerItem}
            className="flex flex-wrap items-center justify-center gap-x-6 gap-y-2 pt-2"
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
          className="w-full max-w-5xl"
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
            <div className="grid grid-cols-1 gap-4 p-4 sm:p-6 md:grid-cols-3">
              <div className="grid grid-cols-2 gap-4 md:grid-cols-1">
                {STATS.map(({ label, value, change }) => (
                  <div key={label} className="flex flex-col justify-center rounded-md bg-muted p-4">
                    <span className="text-caption text-muted-foreground">{label}</span>
                    <p className="text-heading-3 font-semibold text-foreground">{value}</p>
                    <span className="inline-flex items-center gap-1 text-caption font-medium text-success">
                      <CheckCircle2 className="size-3" /> {change}
                    </span>
                  </div>
                ))}
              </div>
              <div className="min-w-0 rounded-md border border-border p-4 md:col-span-2">
                <span className="text-caption font-medium text-muted-foreground">Weekly replies</span>
                <LineChart
                  data={chartData}
                  config={chartConfig}
                  xKey="week"
                  height={240}
                  showLegend={false}
                />
              </div>
            </div>
          </Card>
        </motion.div>
      </div>
    </section>
  );
}

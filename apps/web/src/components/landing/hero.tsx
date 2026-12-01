"use client";

import Image from "next/image";
import Link from "next/link";
import { motion } from "framer-motion";
import heroPlaceholder from "@/assets/hero-placeholder.svg";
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

      <div className="mx-auto grid max-w-7xl grid-cols-1 items-center gap-10 px-4 sm:px-6 lg:grid-cols-[1.2fr_1fr_0.9fr] lg:gap-8 lg:px-8">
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
            className="text-balance font-display text-heading-1 font-semibold text-foreground sm:text-display-sm lg:text-heading-1 xl:text-display-sm"
          >
            Automate prospecting. Personalize outreach.{" "}
            <span className="text-primary">Book more meetings.</span>
          </motion.h1>

          <motion.p variants={staggerItem} className="max-w-2xl text-body-lg text-muted-foreground xl:text-body-xl">
            SalesPilot AI researches prospects, writes personalized emails, follows up, and updates
            your CRM, so your team can focus on closing deals.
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
              <Link href="#how-it-works">See Demo</Link>
            </Button>
          </motion.div>

          <motion.ul
            variants={staggerItem}
            className="flex flex-wrap items-center justify-center gap-x-6 gap-y-2 pt-2 lg:justify-start"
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
          className="relative mx-auto aspect-[4/5] w-full max-w-md overflow-hidden rounded-2xl shadow-floating lg:max-w-none"
          initial={{ opacity: 0, y: 24, scale: 0.97 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          transition={{ duration: 0.5, delay: 0.15, ease: [0.2, 0, 0, 1] }}
        >
          {/* Placeholder: swap for the final hero image. */}
          <Image src={heroPlaceholder} alt="" fill priority className="object-cover" />
        </motion.div>

        <motion.div
          className="mx-auto flex w-full min-w-0 max-w-md flex-col gap-4 lg:max-w-none"
          initial={{ opacity: 0, y: 24, scale: 0.97 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          transition={{ duration: 0.5, delay: 0.25, ease: [0.2, 0, 0, 1] }}
        >
          {STATS.map(({ label, value, change }) => (
            <Card key={label} padding="none" className="flex flex-col p-4">
              <span className="text-caption text-muted-foreground">{label}</span>
              <p className="text-heading-3 font-semibold text-foreground">{value}</p>
              <span className="inline-flex items-center gap-1 text-caption font-medium text-success">
                <CheckCircle2 className="size-3" /> {change}
              </span>
            </Card>
          ))}
          <Card padding="none" className="min-w-0 p-4">
            <span className="text-caption font-medium text-muted-foreground">Weekly replies</span>
            <LineChart
              data={chartData}
              config={chartConfig}
              xKey="week"
              height={180}
              showLegend={false}
            />
          </Card>
        </motion.div>
      </div>
    </section>
  );
}

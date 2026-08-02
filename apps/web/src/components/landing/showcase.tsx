"use client";

import { motion } from "framer-motion";
import { useState } from "react";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { StatusBadge } from "@/components/ui/status-badge";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { BarChart } from "@/components/charts/bar-chart";
import { LineChart } from "@/components/charts/line-chart";
import type { ChartConfig } from "@/components/charts/chart-container";
import {
  BarChart3,
  Building2,
  Inbox,
  LayoutDashboard,
  Search,
  Target,
  Users,
  Workflow as WorkflowIcon,
  type IconComponent,
} from "@/icons";
import { getInitials } from "@/lib/utils";
import { fadeInUp } from "@/motion/variants";
import { SectionHeading } from "./section-heading";

const revenueData = [
  { month: "Feb", pipeline: 82 },
  { month: "Mar", pipeline: 96 },
  { month: "Apr", pipeline: 110 },
  { month: "May", pipeline: 128 },
  { month: "Jun", pipeline: 152 },
  { month: "Jul", pipeline: 181 },
];
const revenueConfig: ChartConfig = { pipeline: { label: "Pipeline ($K)", color: "hsl(var(--chart-1))" } };

const campaignData = [
  { name: "Outbound Q3", replied: 42, booked: 14 },
  { name: "Re-engage", replied: 31, booked: 9 },
  { name: "Series B leads", replied: 55, booked: 21 },
  { name: "Warm intros", replied: 24, booked: 11 },
];
const campaignConfig: ChartConfig = {
  replied: { label: "Replied", color: "hsl(var(--chart-2))" },
  booked: { label: "Meetings booked", color: "hsl(var(--chart-1))" },
};

const LEADS = [
  { name: "Elena Marsh", company: "Northwind Retail", title: "VP Sales", score: 94, status: "Hot" as const },
  { name: "Rahul Patel", company: "Cascade Robotics", title: "Head of RevOps", score: 88, status: "Hot" as const },
  { name: "Julia Ferreira", company: "Beacon Health", title: "Director, Growth", score: 76, status: "Warm" as const },
  { name: "Tom Alden", company: "Fintrust Bank", title: "CRO", score: 61, status: "Warm" as const },
  { name: "Sara Kim", company: "Lumen Analytics", title: "VP Marketing", score: 48, status: "New" as const },
];

const leadStatusTone: Record<string, "danger" | "warning" | "info"> = {
  Hot: "danger",
  Warm: "warning",
  New: "info",
};

const CAMPAIGNS = [
  { name: "Outbound — Series B SaaS", enrolled: 412, replyRate: 21, tone: "success" as const },
  { name: "Re-engagement — Dormant leads", enrolled: 268, replyRate: 14, tone: "info" as const },
  { name: "Event follow-up — SaaStr", enrolled: 154, replyRate: 33, tone: "success" as const },
  { name: "Inbound trial nudge", enrolled: 96, replyRate: 27, tone: "success" as const },
];

const INBOX = [
  { name: "Marcus Webb", company: "Iron Peak Logistics", snippet: "This looks great — can we grab 20 minutes Thursday?", time: "2m", unread: true },
  { name: "Priya Chandra", company: "Solace Health", snippet: "Thanks for the case study, forwarding to my team.", time: "18m", unread: true },
  { name: "Owen Frost", company: "Baseline Robotics", snippet: "Not the right time, but circle back in Q1.", time: "1h", unread: false },
  { name: "Nina Volkov", company: "Marigold Foods", snippet: "Who else should be on this call from your side?", time: "3h", unread: false },
];

const TABS: { value: string; label: string; icon: IconComponent }[] = [
  { value: "dashboard", label: "Dashboard", icon: LayoutDashboard },
  { value: "leads", label: "Leads", icon: Users },
  { value: "research", label: "Research", icon: Search },
  { value: "campaigns", label: "Campaigns", icon: WorkflowIcon },
  { value: "analytics", label: "Analytics", icon: BarChart3 },
  { value: "inbox", label: "Inbox", icon: Inbox },
];

function Panel({ children }: { children: React.ReactNode }): React.ReactElement {
  return (
    <motion.div initial="hidden" animate="visible" variants={fadeInUp}>
      {children}
    </motion.div>
  );
}

export function Showcase(): React.ReactElement {
  const [tab, setTab] = useState("dashboard");

  return (
    <section className="py-20 sm:py-28">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          eyebrow="Product tour"
          title="One workspace for your entire outbound motion."
          description="See how leads, research, campaigns, and reporting come together in a single, connected product."
        />

        <div className="mt-12">
          <Tabs value={tab} onValueChange={setTab}>
            <div className="flex justify-center">
              <TabsList className="h-auto flex-wrap justify-center gap-1 bg-muted/70 p-1.5">
                {TABS.map(({ value, label, icon: Icon }) => (
                  <TabsTrigger key={value} value={value} className="gap-1.5 px-3.5 py-1.5">
                    <Icon className="size-3.5" />
                    {label}
                  </TabsTrigger>
                ))}
              </TabsList>
            </div>

            <Card padding="lg" className="mt-6 overflow-hidden shadow-floating">
              <TabsContent value="dashboard" className="mt-0">
                <Panel>
                  <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
                    {[
                      { label: "Pipeline value", value: "$181K", change: "+18.6%" },
                      { label: "Meetings booked", value: "128", change: "+32%" },
                      { label: "Reply rate", value: "18.4%", change: "+5.1pt" },
                      { label: "Active campaigns", value: "9", change: "+2" },
                    ].map((m) => (
                      <div key={m.label} className="rounded-md border border-border p-4">
                        <span className="text-body-sm text-muted-foreground">{m.label}</span>
                        <p className="mt-1 text-heading-3 font-semibold text-foreground">{m.value}</p>
                        <span className="text-caption font-medium text-success">{m.change}</span>
                      </div>
                    ))}
                  </div>
                  <div className="mt-4 rounded-md border border-border p-4">
                    <span className="text-body-sm font-medium text-foreground">Pipeline growth</span>
                    <LineChart data={revenueData} config={revenueConfig} xKey="month" height={220} showLegend={false} />
                  </div>
                </Panel>
              </TabsContent>

              <TabsContent value="leads" className="mt-0">
                <Panel>
                  <div className="flex flex-col divide-y divide-border rounded-md border border-border">
                    {LEADS.map((lead) => (
                      <div key={lead.name} className="flex items-center gap-4 p-4">
                        <Avatar size="sm" fallback={getInitials(lead.name)} />
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-body-sm font-semibold text-foreground">{lead.name}</p>
                          <p className="truncate text-caption text-muted-foreground">{lead.title} · {lead.company}</p>
                        </div>
                        <StatusBadge tone={leadStatusTone[lead.status]} className="hidden sm:inline-flex">
                          {lead.status}
                        </StatusBadge>
                        <div className="flex w-20 items-center gap-2">
                          <Progress value={lead.score} className="h-1.5" />
                          <span className="w-7 text-right text-caption font-medium tabular-nums text-foreground">
                            {lead.score}
                          </span>
                        </div>
                      </div>
                    ))}
                  </div>
                </Panel>
              </TabsContent>

              <TabsContent value="research" className="mt-0">
                <Panel>
                  <div className="grid grid-cols-1 gap-4 lg:grid-cols-[1fr_1.2fr]">
                    <div className="flex flex-col gap-3 rounded-md border border-border p-4">
                      <div className="flex items-center gap-3">
                        <span className="flex size-11 items-center justify-center rounded-md bg-accent text-accent-foreground">
                          <Building2 className="size-5" />
                        </span>
                        <div>
                          <p className="text-body-md font-semibold text-foreground">Cascade Robotics</p>
                          <p className="text-caption text-muted-foreground">Industrial automation · Series C</p>
                        </div>
                      </div>
                      <dl className="grid grid-cols-2 gap-3 text-body-sm">
                        <div>
                          <dt className="text-caption text-muted-foreground">Headcount</dt>
                          <dd className="font-medium text-foreground">420 employees</dd>
                        </div>
                        <div>
                          <dt className="text-caption text-muted-foreground">Recent signal</dt>
                          <dd className="font-medium text-foreground">Raised $60M, Series C</dd>
                        </div>
                        <div>
                          <dt className="text-caption text-muted-foreground">Tech stack</dt>
                          <dd className="font-medium text-foreground">Salesforce, Snowflake</dd>
                        </div>
                        <div>
                          <dt className="text-caption text-muted-foreground">Hiring</dt>
                          <dd className="font-medium text-foreground">12 open RevOps roles</dd>
                        </div>
                      </dl>
                    </div>
                    <div className="flex flex-col gap-2 rounded-md border border-border p-4">
                      <span className="text-body-sm font-semibold text-foreground">AI-detected pain points</span>
                      {[
                        "Manual lead routing is slowing down a fast-growing pipeline",
                        "No unified view of outbound performance across 4 regional teams",
                        "Recently posted 3 RevOps roles — signals scaling friction",
                      ].map((point) => (
                        <div key={point} className="flex items-start gap-2 rounded-md bg-muted/60 p-2.5 text-body-sm text-muted-foreground">
                          <Target className="mt-0.5 size-3.5 shrink-0 text-primary" />
                          {point}
                        </div>
                      ))}
                    </div>
                  </div>
                </Panel>
              </TabsContent>

              <TabsContent value="campaigns" className="mt-0">
                <Panel>
                  <div className="flex flex-col gap-3">
                    {CAMPAIGNS.map((c) => (
                      <div key={c.name} className="flex flex-col gap-2 rounded-md border border-border p-4 sm:flex-row sm:items-center sm:justify-between">
                        <div>
                          <p className="text-body-sm font-semibold text-foreground">{c.name}</p>
                          <p className="text-caption text-muted-foreground">{c.enrolled} leads enrolled</p>
                        </div>
                        <div className="flex items-center gap-2">
                          <Badge variant={c.tone === "success" ? "success" : "info"}>{c.replyRate}% reply rate</Badge>
                        </div>
                      </div>
                    ))}
                  </div>
                  <div className="mt-4 rounded-md border border-border p-4">
                    <span className="text-body-sm font-medium text-foreground">Replies vs. meetings booked</span>
                    <BarChart data={campaignData} config={campaignConfig} xKey="name" height={220} />
                  </div>
                </Panel>
              </TabsContent>

              <TabsContent value="analytics" className="mt-0">
                <Panel>
                  <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
                    {[
                      { label: "Open rate", value: "62.1%" },
                      { label: "Reply rate", value: "18.4%" },
                      { label: "Meetings booked", value: "128" },
                      { label: "Avg. response time", value: "3.2h" },
                    ].map((m) => (
                      <div key={m.label} className="rounded-md border border-border p-4">
                        <span className="text-body-sm text-muted-foreground">{m.label}</span>
                        <p className="mt-1 text-heading-3 font-semibold text-foreground">{m.value}</p>
                      </div>
                    ))}
                  </div>
                  <div className="mt-4 rounded-md border border-border p-4">
                    <span className="text-body-sm font-medium text-foreground">Campaign performance</span>
                    <BarChart data={campaignData} config={campaignConfig} xKey="name" height={220} />
                  </div>
                </Panel>
              </TabsContent>

              <TabsContent value="inbox" className="mt-0">
                <Panel>
                  <div className="flex flex-col divide-y divide-border rounded-md border border-border">
                    {INBOX.map((msg) => (
                      <div key={msg.name} className="flex items-start gap-3 p-4">
                        <Avatar size="sm" fallback={getInitials(msg.name)} status={msg.unread ? "online" : undefined} />
                        <div className="min-w-0 flex-1">
                          <div className="flex items-center justify-between gap-2">
                            <p className={`truncate text-body-sm ${msg.unread ? "font-semibold text-foreground" : "font-medium text-muted-foreground"}`}>
                              {msg.name} <span className="font-normal text-muted-foreground">· {msg.company}</span>
                            </p>
                            <span className="shrink-0 text-caption text-muted-foreground">{msg.time}</span>
                          </div>
                          <p className="truncate text-body-sm text-muted-foreground">{msg.snippet}</p>
                        </div>
                        {msg.unread && <span className="mt-1.5 size-2 shrink-0 rounded-full bg-primary" />}
                      </div>
                    ))}
                  </div>
                </Panel>
              </TabsContent>
            </Card>
          </Tabs>
        </div>
      </div>
    </section>
  );
}

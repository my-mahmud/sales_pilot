"use client";

import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ErrorState } from "@/components/ui/error-state";
import { Skeleton } from "@/components/ui/skeleton";
import { AlertTriangle, BarChart3, Bot, Clock3, Mail, MessageSquare, Send, Target, Workflow } from "@/icons";
import { formatInTimeZone } from "@/lib/timezone";
import { useCampaignDashboard } from "../hooks/use-campaign-dashboard";
import type {
  CampaignFunnelCounts,
  CampaignMailboxFunnelRow,
  CampaignStepFunnelRow,
  CampaignStepRunCounts,
} from "../types";

const FUNNEL_STAGES: { key: keyof CampaignFunnelCounts; label: string; color: string }[] = [
  { key: "enrolled", label: "Enrolled", color: "hsl(var(--info))" },
  { key: "in_progress", label: "In progress", color: "hsl(var(--primary))" },
  { key: "replied", label: "Replied", color: "hsl(var(--success))" },
  { key: "meeting_booked", label: "Meeting booked", color: "hsl(var(--success))" },
  { key: "completed", label: "Completed", color: "hsl(var(--muted-foreground))" },
  { key: "opted_out", label: "Opted out", color: "hsl(var(--warning))" },
  { key: "bounced", label: "Bounced", color: "hsl(var(--danger))" },
];

/** The execution pipeline, in the order a step actually moves through it. */
const PIPELINE_STAGES: { key: keyof CampaignStepRunCounts; label: string; icon: typeof Mail }[] = [
  { key: "scheduled", label: "Scheduled", icon: Clock3 },
  { key: "ai_processing", label: "AI processing", icon: Bot },
  { key: "email_generated", label: "Generated", icon: Workflow },
  { key: "sending", label: "Sending", icon: Send },
  { key: "sent", label: "Sent", icon: Mail },
  { key: "failed", label: "Failed", icon: MessageSquare },
];

function StatTile({
  icon: Icon, label, value,
}: {
  icon: typeof Mail;
  label: string;
  value: string;
}): React.ReactElement {
  return (
    <div className="flex flex-col gap-1 rounded-lg border border-border p-4">
      <div className="flex items-center gap-1.5 text-caption text-muted-foreground">
        <Icon className="size-3.5" />
        {label}
      </div>
      <span className="text-heading-4 font-semibold text-foreground">{value}</span>
    </div>
  );
}

export interface CampaignDashboardPanelProps {
  campaignId: string;
  /** Render every instant in the campaign's own timezone, not the browser's. */
  timezone?: string;
  /** Poll while the campaign can still change. */
  live?: boolean;
}

function Num({ value, danger = false }: { value: number; danger?: boolean }): React.ReactElement {
  return (
    <TableCell className={danger && value > 0 ? "text-right tabular-nums font-medium text-danger" : "text-right tabular-nums"}>
      {value}
    </TableCell>
  );
}

function MailboxFunnelTable({ rows }: { rows: CampaignMailboxFunnelRow[] }): React.ReactElement {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Mailbox</TableHead>
          <TableHead className="text-right">Enrolled</TableHead>
          <TableHead className="text-right">Sent</TableHead>
          <TableHead className="text-right">Opened</TableHead>
          <TableHead className="text-right">Replied</TableHead>
          <TableHead className="text-right">Interested</TableHead>
          <TableHead className="text-right">Meetings</TableHead>
          <TableHead className="text-right">Bounced</TableHead>
          <TableHead className="text-right">Unsubscribed</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((row) => (
          <TableRow key={row.mailbox_id ?? "unsent"}>
            <TableCell className={row.mailbox_id ? "font-medium" : "text-muted-foreground"}>{row.mailbox_label}</TableCell>
            <Num value={row.enrolled} />
            <Num value={row.sent} />
            <Num value={row.opened} />
            <Num value={row.replied} />
            <Num value={row.interested} />
            <Num value={row.meeting_booked} />
            <Num value={row.bounced} danger />
            <Num value={row.unsubscribed} />
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function StepFunnelTable({ rows }: { rows: CampaignStepFunnelRow[] }): React.ReactElement {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Step</TableHead>
          <TableHead className="text-right">Sent</TableHead>
          <TableHead className="text-right">Opened</TableHead>
          <TableHead className="text-right">Replied</TableHead>
          <TableHead className="text-right">Bounced</TableHead>
          <TableHead className="text-right">Unsubscribed</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((row) => (
          <TableRow key={row.step_id}>
            <TableCell className="font-medium">Step {row.step_order}</TableCell>
            <Num value={row.sent} />
            <Num value={row.opened} />
            <Num value={row.replied} />
            <Num value={row.bounced} danger />
            <Num value={row.unsubscribed} />
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

export function CampaignDashboardPanel({
  campaignId,
  timezone = "UTC",
  live = false,
}: CampaignDashboardPanelProps): React.ReactElement {
  const { dashboard, isLoading, isError, errorMessage, refetch } = useCampaignDashboard(campaignId, { live });

  if (isLoading) {
    return (
      <div className="flex flex-col gap-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <Skeleton className="h-20 w-full" />
          <Skeleton className="h-20 w-full" />
          <Skeleton className="h-20 w-full" />
        </div>
        <Skeleton className="h-72 w-full" />
      </div>
    );
  }

  if (isError || !dashboard) {
    return <ErrorState title="Couldn't load dashboard" description={errorMessage ?? undefined} onRetry={refetch} />;
  }

  const chartData = FUNNEL_STAGES.map((stage) => ({
    stage: stage.label,
    count: dashboard.funnel[stage.key],
    color: stage.color,
  }));

  const byMailbox = dashboard.by_mailbox ?? [];
  const byStep = dashboard.by_step ?? [];

  return (
    <div className="flex flex-col gap-6">
      {dashboard.auto_paused && dashboard.status === "paused" ? (
        <div role="alert" className="flex gap-3 rounded-lg border border-danger/40 bg-danger-soft/40 p-4">
          <AlertTriangle className="mt-0.5 size-5 shrink-0 text-danger" />
          <div className="flex flex-col gap-1 text-body-sm">
            <p className="font-medium text-foreground">Paused automatically: {dashboard.auto_paused.reason}.</p>
            <p className="text-muted-foreground">
              Bounced leads came from: {dashboard.auto_paused.lead_sources}. Clean or re-verify that list, then
              resume the campaign.
            </p>
          </div>
        </div>
      ) : null}

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
        <StatTile icon={Target} label="Total enrolled" value={String(dashboard.total_enrolled)} />
        <StatTile icon={Mail} label="Emails sent today" value={String(dashboard.emails_sent)} />
        <StatTile icon={MessageSquare} label="Reply rate" value={`${dashboard.reply_rate.toFixed(1)}%`} />
        <StatTile icon={BarChart3} label="Meeting rate" value={`${dashboard.meeting_rate.toFixed(1)}%`} />
      </div>

      <Card>
        <CardHeader className="flex flex-col gap-1">
          <CardTitle className="flex items-center gap-2">
            <Workflow className="size-4" />
            Execution pipeline
            {dashboard.is_running ? (
              <span className="flex items-center gap-1 text-caption font-normal text-primary">
                <span className="size-1.5 animate-pulse rounded-full bg-primary" />
                running
              </span>
            ) : null}
          </CardTitle>
          <p className="text-caption text-muted-foreground">
            One entry per lead per sequence step. A lead moves through several of these, so they
            don&apos;t add up to the funnel below.
          </p>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
            {PIPELINE_STAGES.map((stage) => (
              <StatTile
                key={stage.key}
                icon={stage.icon}
                label={stage.label}
                value={String(dashboard.step_runs[stage.key] ?? 0)}
              />
            ))}
          </div>
          <dl className="grid grid-cols-1 gap-3 text-body-sm sm:grid-cols-3">
            <div>
              <dt className="text-caption text-muted-foreground">Campaign start</dt>
              <dd className="text-foreground">{formatInTimeZone(dashboard.scheduled_start_at, timezone)}</dd>
            </div>
            <div>
              <dt className="text-caption text-muted-foreground">Next step fires</dt>
              <dd className="text-foreground">{formatInTimeZone(dashboard.next_action_at, timezone)}</dd>
            </div>
            <div>
              <dt className="text-caption text-muted-foreground">Last activity</dt>
              <dd className="text-foreground">{formatInTimeZone(dashboard.last_activity_at, timezone)}</dd>
            </div>
          </dl>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <BarChart3 className="size-4" />
            Funnel
          </CardTitle>
        </CardHeader>
        <CardContent>
          <div className="h-72 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData} layout="vertical" margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" horizontal={false} />
                <XAxis
                  type="number"
                  allowDecimals={false}
                  tick={{ fontSize: 12, fill: "hsl(var(--muted-foreground))" }}
                  tickLine={false}
                  axisLine={{ stroke: "hsl(var(--border))" }}
                />
                <YAxis
                  type="category"
                  dataKey="stage"
                  width={110}
                  tick={{ fontSize: 12, fill: "hsl(var(--muted-foreground))" }}
                  tickLine={false}
                  axisLine={false}
                />
                <Tooltip
                  contentStyle={{
                    backgroundColor: "hsl(var(--card))",
                    border: "1px solid hsl(var(--border))",
                    borderRadius: "8px",
                    fontSize: "13px",
                  }}
                />
                <Bar dataKey="count" radius={[0, 4, 4, 0]} maxBarSize={28}>
                  {chartData.map((entry) => (
                    <Cell key={entry.stage} fill={entry.color} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </CardContent>
      </Card>

      {byMailbox.length > 0 ? (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Mail className="size-4" />
              By mailbox
            </CardTitle>
          </CardHeader>
          <CardContent className="overflow-x-auto">
            <MailboxFunnelTable rows={byMailbox} />
          </CardContent>
        </Card>
      ) : null}

      {byStep.length > 0 ? (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Workflow className="size-4" />
              By step
            </CardTitle>
          </CardHeader>
          <CardContent className="overflow-x-auto">
            <StepFunnelTable rows={byStep} />
          </CardContent>
        </Card>
      ) : null}
    </div>
  );
}

"use client";

import { format, formatDistanceToNow } from "date-fns";
import Link from "next/link";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Timeline, TimelineItem } from "@/components/ui/timeline";
import {
  Archive,
  ArchiveRestore,
  Building2,
  CalendarDays,
  FileText,
  GitMerge,
  History,
  Link2,
  ListChecks,
  Mail,
  MailCheck,
  MessageSquare,
  MousePointerClick,
  Eye,
  PhoneCall,
  Sparkles,
  StickyNote,
  Target,
  Trash2,
  Undo2,
  UserCog,
  UserPlus,
  Users,
  type IconComponent,
} from "@/icons";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { normalizeApiError } from "@/lib/api/errors";
import { useTimeline } from "../hooks/use-crm";
import type { TimelineActivity, TimelineScope } from "../types";
import { ActivityComposer } from "./activity-composer";

type Tone = "default" | "success" | "warning" | "danger" | "info" | "primary";

const META: Record<string, { icon: IconComponent; tone: Tone }> = {
  contact_created: { icon: UserPlus, tone: "primary" },
  contact_updated: { icon: FileText, tone: "default" },
  contact_archived: { icon: Archive, tone: "warning" },
  contact_restored: { icon: ArchiveRestore, tone: "success" },
  contact_merged: { icon: GitMerge, tone: "info" },
  contact_merge_reverted: { icon: Undo2, tone: "warning" },
  contact_linked: { icon: Link2, tone: "default" },
  contact_unlinked: { icon: Building2, tone: "default" },
  company_relationship_updated: { icon: Building2, tone: "default" },
  company_created: { icon: Building2, tone: "primary" },
  company_updated: { icon: FileText, tone: "default" },
  note_added: { icon: StickyNote, tone: "default" },
  note_updated: { icon: StickyNote, tone: "default" },
  note_deleted: { icon: Trash2, tone: "danger" },
  call_logged: { icon: PhoneCall, tone: "primary" },
  email_sent: { icon: Mail, tone: "info" },
  email_opened: { icon: Eye, tone: "info" },
  email_clicked: { icon: MousePointerClick, tone: "info" },
  email_replied: { icon: MessageSquare, tone: "success" },
  email_bounced: { icon: Mail, tone: "danger" },
  meeting_scheduled: { icon: CalendarDays, tone: "success" },
  meeting_completed: { icon: CalendarDays, tone: "success" },
  meeting_cancelled: { icon: CalendarDays, tone: "warning" },
  email_verification_completed: { icon: MailCheck, tone: "info" },
  enrichment_completed: { icon: Sparkles, tone: "info" },
  icp_score_calculated: { icon: Target, tone: "info" },
  owner_changed: { icon: UserCog, tone: "info" },
  status_changed: { icon: History, tone: "info" },
  list_member_added: { icon: ListChecks, tone: "default" },
  list_member_removed: { icon: ListChecks, tone: "default" },
  lead_created: { icon: Users, tone: "primary" },
};

const FILTERS: { value: string; label: string; types?: string[] }[] = [
  { value: "all", label: "All activity" },
  { value: "notes", label: "Notes", types: ["note_added", "note_updated"] },
  { value: "calls", label: "Calls", types: ["call_logged"] },
  { value: "email", label: "Emails", types: ["email_sent", "email_opened", "email_clicked", "email_replied", "email_bounced"] },
  { value: "meetings", label: "Meetings", types: ["meeting_scheduled", "meeting_completed", "meeting_cancelled", "meeting_proposed"] },
  {
    value: "data",
    label: "Data changes",
    types: [
      "contact_created", "contact_updated", "contact_archived", "contact_restored", "contact_merged",
      "contact_merge_reverted", "contact_linked", "contact_unlinked", "company_relationship_updated", "owner_changed",
      "status_changed", "email_verification_completed", "enrichment_completed", "icp_score_calculated",
      "list_member_added", "list_member_removed",
    ],
  },
];

const PAGE = 25;

function relatedLink(activity: TimelineActivity, scope: TimelineScope): { href: string; label: string } | null {
  const campaignId = activity.metadata?.campaign_id;
  if (activity.entity_type === "meeting" && activity.entity_id) return { href: `/meetings?meeting=${activity.entity_id}`, label: "Open meeting" };
  if (typeof campaignId === "string") return { href: `/campaigns/${campaignId}`, label: "Open campaign" };
  if ((activity.entity_type === "email" || activity.entity_type === "message") && activity.lead_id)
    return { href: `/leads/${activity.lead_id}`, label: "Open lead" };
  if (scope.kind === "company" && activity.contact_id) return { href: `/contacts/${activity.contact_id}`, label: "Open contact" };
  if (scope.kind === "contact" && activity.entity_type === "contact_company_relationship" && activity.company_id)
    return { href: `/companies/${activity.company_id}`, label: "Open company" };
  return null;
}

export interface ActivityTimelineProps {
  scope: TimelineScope;
  /** Company pages can include events of the company's current contacts. */
  allowIncludeContacts?: boolean;
}

/** Shared contact/company timeline with type filter, "load more" and the note/call composer (ACT-01..06). */
export function ActivityTimeline({ scope, allowIncludeContacts = false }: ActivityTimelineProps): React.ReactElement {
  const { hasPermission } = usePermissions();
  const [filter, setFilter] = useState("all");
  const [page, setPage] = useState(1);
  const [includeContacts, setIncludeContacts] = useState(allowIncludeContacts);
  const types = FILTERS.find((f) => f.value === filter)?.types;
  const query = useTimeline(scope, {
    page,
    page_size: PAGE,
    type: types,
    include_contacts: allowIncludeContacts ? includeContacts : undefined,
  });
  const items = query.data?.items ?? [];
  const total = query.data?.total ?? 0;

  return (
    <div className="flex flex-col gap-6">
      {hasPermission("notes.manage") && <ActivityComposer scope={scope} />}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <Select
          value={filter}
          onValueChange={(value) => {
            setFilter(value);
            setPage(1);
          }}
        >
          <SelectTrigger className="w-44" aria-label="Filter activity">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {FILTERS.map((f) => (
              <SelectItem key={f.value} value={f.value}>
                {f.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {allowIncludeContacts && (
          <label className="flex items-center gap-2 text-body-sm text-muted-foreground">
            <Switch
              checked={includeContacts}
              onCheckedChange={(value) => {
                setIncludeContacts(value);
                setPage(1);
              }}
            />
            Include activity of this company&apos;s contacts
          </label>
        )}
      </div>

      {query.isLoading ? (
        <div className="flex flex-col gap-4">
          {Array.from({ length: 4 }).map((_, i) => (
            <Skeleton key={i} className="h-10 w-full" />
          ))}
        </div>
      ) : query.isError ? (
        <ErrorState
          title="Couldn't load the timeline"
          description={`${normalizeApiError(query.error).message} Try again in a moment.`}
          onRetry={() => void query.refetch()}
        />
      ) : items.length === 0 ? (
        <EmptyState
          icon={History}
          title={filter === "all" ? "No activity yet" : "Nothing of this type yet"}
          description={
            filter === "all"
              ? "Emails, replies, meetings, notes and calls will show up here."
              : "Pick another filter to see other activity."
          }
        />
      ) : (
        <>
          <Timeline>
            {items.map((activity, index) => {
              const meta = META[activity.activity_type] ?? { icon: History, tone: "default" as Tone };
              const link = relatedLink(activity, scope);
              return (
                <TimelineItem
                  key={activity.id}
                  icon={meta.icon}
                  tone={meta.tone}
                  isLast={index === items.length - 1}
                  title={
                    <>
                      {activity.summary ?? activity.activity_type.replace(/_/g, " ")}{" "}
                      <span className="font-normal text-muted-foreground">
                        · {activity.actor_name ?? (activity.source === "system" ? "System" : "Someone")}
                      </span>
                    </>
                  }
                  description={
                    activity.body || link ? (
                      <span className="flex flex-col gap-1">
                        {activity.body && <span className="whitespace-pre-wrap text-foreground">{activity.body}</span>}
                        {link && (
                          <Link href={link.href} className="text-caption text-primary hover:underline">
                            {link.label}
                          </Link>
                        )}
                      </span>
                    ) : undefined
                  }
                  timestamp={
                    <time dateTime={activity.occurred_at} title={format(new Date(activity.occurred_at), "PPpp")}>
                      {formatDistanceToNow(new Date(activity.occurred_at), { addSuffix: true })}
                    </time>
                  }
                />
              );
            })}
          </Timeline>
          {total > PAGE && (
            <div className="flex items-center justify-between gap-2 border-t border-border pt-4">
              <span className="text-caption text-muted-foreground">
                {(page - 1) * PAGE + 1}–{Math.min(page * PAGE, total)} of {total}
              </span>
              <div className="flex gap-2">
                <Button variant="outline" size="sm" disabled={page === 1} onClick={() => setPage((p) => p - 1)}>
                  Newer
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={page * PAGE >= total}
                  isLoading={query.isFetching}
                  onClick={() => setPage((p) => p + 1)}
                >
                  Older
                </Button>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}

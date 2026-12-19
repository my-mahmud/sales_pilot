"use client";

import { formatDistanceToNowStrict } from "date-fns";
import { Skeleton } from "@/components/ui/skeleton";
import { Activity, Calendar, Mail, MailOpen, Reply, Send, Sparkles, Users, type IconComponent } from "@/icons";
import { cn } from "@/lib/utils";
import type { RecentActivityItem } from "../../types";
import { Panel } from "./panel";

type Tone = "primary" | "info" | "success" | "warning";

/** Picks an icon from the activity type's wording; the summary text itself is already a sentence. */
function look(type: string): { icon: IconComponent; tone: Tone } {
  const t = type.toLowerCase();
  if (t.includes("repl")) return { icon: Reply, tone: "success" };
  if (t.includes("meeting")) return { icon: Calendar, tone: "warning" };
  if (t.includes("open")) return { icon: MailOpen, tone: "info" };
  if (t.includes("email") || t.includes("sent")) return { icon: Mail, tone: "info" };
  if (t.includes("campaign")) return { icon: Send, tone: "primary" };
  if (t.includes("ai") || t.includes("research") || t.includes("generat")) return { icon: Sparkles, tone: "primary" };
  if (t.includes("lead") || t.includes("contact")) return { icon: Users, tone: "primary" };
  return { icon: Activity, tone: "info" };
}

const TONE: Record<Tone, string> = {
  primary: "bg-accent text-accent-foreground",
  info: "bg-info-soft text-info",
  success: "bg-success-soft text-success",
  warning: "bg-warning-soft text-warning",
};

export interface RecentActivityCardProps {
  activity: RecentActivityItem[] | undefined;
  isLoading: boolean;
  index?: number;
  className?: string;
}

export function RecentActivityCard({ activity, isLoading, index, className }: RecentActivityCardProps): React.ReactElement {
  const items = (activity ?? []).slice(0, 6);

  return (
    <Panel title="Recent activity" index={index} className={className}>
      {isLoading ? (
        <div className="flex flex-col gap-4">
          {Array.from({ length: 5 }, (_, i) => (
            <div key={i} className="flex items-center gap-3">
              <Skeleton className="size-8 rounded-full" />
              <Skeleton className="h-4 flex-1" />
            </div>
          ))}
        </div>
      ) : items.length === 0 ? (
        <p className="flex flex-1 items-center justify-center py-8 text-center text-body-sm text-muted-foreground">
          Activity from your campaigns, leads and inbox will show up here.
        </p>
      ) : (
        <ol className="flex flex-col gap-4">
          {items.map((item) => {
            const { icon: Icon, tone } = look(item.activity_type);
            return (
              <li key={item.id} className="flex items-start gap-3">
                <span className={cn("flex size-8 shrink-0 items-center justify-center rounded-full", TONE[tone])}>
                  <Icon className="size-3.5" />
                </span>
                <div className="flex min-w-0 flex-1 flex-col">
                  <p className="line-clamp-2 text-body-sm text-foreground">
                    {item.actor_name && <span className="font-semibold">{item.actor_name} </span>}
                    {item.summary ?? item.activity_type.replaceAll("_", " ")}
                  </p>
                </div>
                <time dateTime={item.occurred_at} className="shrink-0 text-caption text-muted-foreground tabular-nums">
                  {formatDistanceToNowStrict(new Date(item.occurred_at), { addSuffix: true })}
                </time>
              </li>
            );
          })}
        </ol>
      )}
    </Panel>
  );
}

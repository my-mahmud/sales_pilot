"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge } from "@/components/ui/status-badge";
import { MoreHorizontal, Send } from "@/icons";
import type { CampaignPerformanceItem } from "../../types";
import { Panel } from "./panel";

const STATUS_TONE: Record<string, "success" | "warning" | "neutral" | "info" | "primary"> = {
  active: "success",
  paused: "warning",
  draft: "neutral",
  completed: "info",
  archived: "neutral",
};

const sentence = (s: string): string => s.charAt(0).toUpperCase() + s.slice(1).replaceAll("_", " ");

export interface TopCampaignsCardProps {
  campaigns: CampaignPerformanceItem[] | undefined;
  isLoading: boolean;
  index?: number;
  className?: string;
}

export function TopCampaignsCard({ campaigns, isLoading, index, className }: TopCampaignsCardProps): React.ReactElement {
  const router = useRouter();
  const rows = [...(campaigns ?? [])].sort((a, b) => b.reply_rate - a.reply_rate || b.replied_count - a.replied_count).slice(0, 5);

  return (
    <Panel
      title="Top campaigns"
      index={index}
      className={className}
      bodyClassName="px-0 pb-2"
      action={
        <Link href="/campaigns" className="text-body-sm font-medium text-primary hover:text-primary-hover">
          View all
        </Link>
      }
    >
      {isLoading ? (
        <div className="flex flex-col gap-3 px-5 pb-3">
          {Array.from({ length: 4 }, (_, i) => (
            <Skeleton key={i} className="h-10 w-full" />
          ))}
        </div>
      ) : rows.length === 0 ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-3 px-5 py-10 text-center">
          <p className="text-body-sm text-muted-foreground">No campaigns yet. Create one to start reaching leads.</p>
          <Button asChild size="sm">
            <Link href="/campaigns">Go to campaigns</Link>
          </Button>
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[36rem] text-body-sm">
            <thead>
              <tr className="border-y border-border bg-secondary/60 text-left text-caption font-medium text-muted-foreground">
                <th scope="col" className="px-5 py-2.5 font-medium">Campaign</th>
                <th scope="col" className="px-3 py-2.5 text-right font-medium">Enrolled</th>
                <th scope="col" className="px-3 py-2.5 text-right font-medium">Replies</th>
                <th scope="col" className="px-3 py-2.5 text-right font-medium">Reply rate</th>
                <th scope="col" className="px-3 py-2.5 text-right font-medium">Meetings</th>
                <th scope="col" className="px-3 py-2.5 font-medium">Status</th>
                <th scope="col" className="w-12 px-3 py-2.5"><span className="sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {rows.map((c) => (
                <tr key={c.campaign_id} className="border-b border-border transition-colors duration-fast last:border-0 hover:bg-secondary/50">
                  <td className="px-5 py-3">
                    <Link href={`/campaigns/${c.campaign_id}`} className="flex items-center gap-3 font-medium text-foreground hover:text-primary">
                      <span className="flex size-8 shrink-0 items-center justify-center rounded-md bg-accent text-accent-foreground">
                        <Send className="size-3.5" />
                      </span>
                      <span className="truncate">{c.campaign_name}</span>
                    </Link>
                  </td>
                  <td className="px-3 py-3 text-right tabular-nums text-foreground">{c.enrolled_count.toLocaleString()}</td>
                  <td className="px-3 py-3 text-right tabular-nums text-foreground">{c.replied_count.toLocaleString()}</td>
                  <td className="px-3 py-3 text-right font-semibold tabular-nums text-foreground">{c.reply_rate.toFixed(1)}%</td>
                  <td className="px-3 py-3 text-right tabular-nums text-foreground">{c.meeting_booked_count.toLocaleString()}</td>
                  <td className="px-3 py-3">
                    <StatusBadge tone={STATUS_TONE[c.status] ?? "neutral"}>{sentence(c.status)}</StatusBadge>
                  </td>
                  <td className="px-3 py-3 text-right">
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <Button variant="ghost" size="icon" className="size-8" aria-label={`Actions for ${c.campaign_name}`}>
                          <MoreHorizontal className="size-4" />
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end">
                        <DropdownMenuItem onSelect={() => router.push(`/campaigns/${c.campaign_id}`)}>Open campaign</DropdownMenuItem>
                        <DropdownMenuItem onSelect={() => router.push("/campaigns")}>All campaigns</DropdownMenuItem>
                      </DropdownMenuContent>
                    </DropdownMenu>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

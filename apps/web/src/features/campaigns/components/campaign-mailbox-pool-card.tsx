"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useSenderMailboxes } from "@/features/email-sender/hooks/use-sender-mailboxes";
import { Mail } from "@/icons";
import { useCampaignMailboxPool, useSetCampaignMailboxPool } from "../hooks/use-campaign-launch";
import type { CampaignMailboxResponse } from "../types";

const WEIGHTS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10];

export interface CampaignMailboxPoolCardProps {
  campaignId: string;
  /** The older single sending mailbox; used when no pool is chosen. */
  senderMailboxId: string | null;
}

/** Pick the mailboxes this campaign sends from, and how many new leads each
 * takes. A lead stays on the mailbox that sent its first email, so changing
 * the pool only affects leads that haven't been emailed yet. */
export function CampaignMailboxPoolCard({ campaignId, senderMailboxId }: CampaignMailboxPoolCardProps): React.ReactElement {
  const { mailboxes, isLoading: isLoadingMailboxes } = useSenderMailboxes();
  const { pool, isLoading: isLoadingPool } = useCampaignMailboxPool(campaignId);
  const { savePool, isSaving } = useSetCampaignMailboxPool();

  // mailbox_id -> weight, for the mailboxes ticked in the picker.
  const [selected, setSelected] = useState<Record<string, number>>({});

  const saved = useMemo(() => {
    const result: Record<string, number> = {};
    if (pool?.source === "pool") {
      for (const row of pool.mailboxes) result[row.mailbox_id] = row.weight;
    }
    return result;
  }, [pool]);

  useEffect(() => {
    setSelected(saved);
  }, [saved]);

  const usage = useMemo(() => {
    const result: Record<string, CampaignMailboxResponse> = {};
    for (const row of pool?.mailboxes ?? []) result[row.mailbox_id] = row;
    return result;
  }, [pool]);

  const isDirty =
    Object.keys(selected).length !== Object.keys(saved).length ||
    Object.entries(selected).some(([id, weight]) => saved[id] !== weight);

  function toggle(mailboxId: string, checked: boolean): void {
    setSelected((current) => {
      const next = { ...current };
      if (checked) next[mailboxId] = current[mailboxId] ?? 1;
      else delete next[mailboxId];
      return next;
    });
  }

  function setWeight(mailboxId: string, weight: number): void {
    setSelected((current) => ({ ...current, [mailboxId]: weight }));
  }

  async function handleSave(): Promise<void> {
    await savePool({
      campaignId,
      mailboxes: Object.entries(selected).map(([mailbox_id, weight]) => ({ mailbox_id, weight })),
    }).catch(() => undefined);
  }

  const fallbackName = senderMailboxId
    ? (mailboxes.find((mailbox) => mailbox.id === senderMailboxId)?.email_address ?? "the campaign's sending mailbox")
    : "the organization's default mailbox";

  return (
    <Card className="lg:col-span-2">
      <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
        <div className="flex flex-col gap-1">
          <CardTitle>Sending mailboxes</CardTitle>
          <p className="text-body-sm text-muted-foreground">
            New leads are shared across the ticked mailboxes by weight. Each lead stays on the mailbox that sends its
            first email, so follow-ups stay in the same thread.
          </p>
        </div>
        <Button size="sm" onClick={() => void handleSave()} disabled={!isDirty} isLoading={isSaving}>
          Save pool
        </Button>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {isLoadingMailboxes || isLoadingPool ? (
          <>
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-12 w-full" />
          </>
        ) : mailboxes.length === 0 ? (
          <p className="text-body-sm text-muted-foreground">
            No sending mailbox is connected yet.{" "}
            <Link href="/settings/organization" className="text-primary hover:underline">
              Connect one in Organization settings → Sender Mailboxes
            </Link>
            .
          </p>
        ) : (
          <>
            {Object.keys(selected).length === 0 && (
              <p className="text-caption text-muted-foreground">No pool chosen: this campaign sends from {fallbackName}.</p>
            )}
            <ul className="flex flex-col divide-y divide-border rounded-lg border border-border">
              {mailboxes.map((mailbox) => {
                const checked = mailbox.id in selected;
                const row = usage[mailbox.id];
                const limit = row?.daily_limit ?? mailbox.effective_daily_limit ?? mailbox.daily_send_limit;
                const rampCap = row?.ramp_up_daily_cap ?? mailbox.ramp_up_daily_cap ?? null;
                const checkboxId = `pool-mailbox-${mailbox.id}`;
                return (
                  <li key={mailbox.id} className="flex flex-wrap items-center gap-3 px-3 py-2.5">
                    <Checkbox
                      id={checkboxId}
                      checked={checked}
                      onCheckedChange={(value) => toggle(mailbox.id, value === true)}
                    />
                    <label htmlFor={checkboxId} className="flex min-w-0 flex-1 cursor-pointer items-center gap-2">
                      <Mail className="size-4 shrink-0 text-muted-foreground" />
                      <span className="flex min-w-0 flex-col">
                        <span className="truncate text-body-sm font-medium text-foreground">{mailbox.name}</span>
                        {mailbox.email_address && (
                          <span className="truncate text-caption text-muted-foreground">{mailbox.email_address}</span>
                        )}
                      </span>
                    </label>
                    <div className="flex flex-wrap items-center gap-2">
                      {!mailbox.is_active && <Badge variant="danger">Paused</Badge>}
                      {mailbox.is_active && mailbox.health_status === "paused" && (
                        <Badge variant="danger" title={mailbox.health_reason ?? undefined}>
                          Paused by health check
                        </Badge>
                      )}
                      {mailbox.health_status === "warning" && (
                        <Badge variant="warning" title={mailbox.health_reason ?? undefined}>
                          Health warning
                        </Badge>
                      )}
                      {rampCap !== null && <Badge variant="warning">Ramp-up: {rampCap}/day</Badge>}
                      {limit != null && (
                        <span className="text-caption text-muted-foreground">
                          {row ? `${row.sent_today}/${limit} sent today` : `${limit}/day`}
                          {row && row.assigned_leads > 0 ? ` · ${row.assigned_leads} leads` : ""}
                        </span>
                      )}
                      <Select
                        value={String(selected[mailbox.id] ?? 1)}
                        onValueChange={(value) => setWeight(mailbox.id, Number(value))}
                        disabled={!checked}
                      >
                        <SelectTrigger className="h-8 w-28" aria-label={`Weight for ${mailbox.name}`}>
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          {WEIGHTS.map((weight) => (
                            <SelectItem key={weight} value={String(weight)}>
                              Weight {weight}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                    </div>
                  </li>
                );
              })}
            </ul>
          </>
        )}
      </CardContent>
    </Card>
  );
}

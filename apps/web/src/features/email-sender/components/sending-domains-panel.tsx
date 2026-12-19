"use client";

import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Globe, RefreshCw } from "@/icons";
import {
  useCheckSendingDomain,
  useCheckSendingDomains,
  useSendingDomains,
  useUpdateSendingDomain,
} from "../hooks/use-mailbox-health";
import type { DnsCheckStatus, SendingDomainResponse } from "../types";

const RECORDS: { key: string; label: string }[] = [
  { key: "spf", label: "SPF" },
  { key: "dkim", label: "DKIM" },
  { key: "dmarc", label: "DMARC" },
  { key: "mx", label: "MX" },
];

const STATUS_BADGE: Record<DnsCheckStatus, { variant: "success" | "warning" | "danger" | "outline"; label: string }> = {
  pass: { variant: "success", label: "Pass" },
  warn: { variant: "warning", label: "Warning" },
  fail: { variant: "danger", label: "Fail" },
  unknown: { variant: "outline", label: "Not checked" },
};

function formatWhen(iso: string | null): string {
  if (!iso) return "never";
  const ms = Date.parse(iso);
  if (Number.isNaN(ms)) return "never";
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(new Date(ms));
}

function SelectorEditor({ domain }: { domain: SendingDomainResponse }): React.ReactElement {
  const [value, setValue] = useState((domain.dkim_selectors ?? []).join(", "));
  const { update, isUpdating } = useUpdateSendingDomain();

  async function save(): Promise<void> {
    const selectors = value
      .split(/[\s,]+/)
      .map((selector) => selector.trim())
      .filter(Boolean);
    try {
      await update({ domainId: domain.id, payload: { dkim_selectors: selectors.length ? selectors : null } });
    } catch {
      // toasted by the hook
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      <Input
        className="h-8 max-w-xs"
        placeholder="DKIM selector, e.g. google"
        value={value}
        onChange={(event) => setValue(event.target.value)}
        aria-label={`DKIM selectors for ${domain.domain}`}
      />
      <Button variant="outline" size="sm" onClick={() => void save()} disabled={isUpdating}>
        Save selector
      </Button>
      <span className="text-caption text-muted-foreground">Blank uses the common ones (google, default, selector1…).</span>
    </div>
  );
}

function DomainCard({ domain }: { domain: SendingDomainResponse }): React.ReactElement {
  const { check, checkingId } = useCheckSendingDomain();
  const badge = STATUS_BADGE[domain.status] ?? STATUS_BADGE.unknown;
  const lookupError = domain.checks.error;

  return (
    <Card>
      <CardContent className="flex flex-col gap-4 pt-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <span className="font-medium text-foreground">{domain.domain}</span>
            <Badge variant={badge.variant}>{badge.label}</Badge>
          </div>
          <div className="flex items-center gap-3">
            <span className="text-caption text-muted-foreground">Checked {formatWhen(domain.last_checked_at)}</span>
            <Button variant="outline" size="sm" onClick={() => check(domain.id)} disabled={checkingId === domain.id}>
              <RefreshCw className="size-4" />
              {checkingId === domain.id ? "Checking…" : "Check now"}
            </Button>
          </div>
        </div>

        <ul className="flex flex-col divide-y divide-border rounded-lg border border-border">
          {RECORDS.map((record) => {
            const result = domain.checks[record.key];
            const status: DnsCheckStatus = result?.status ?? "unknown";
            const rowBadge = STATUS_BADGE[status] ?? STATUS_BADGE.unknown;
            return (
              <li
                key={record.key}
                className={
                  status === "fail"
                    ? "flex items-start gap-3 bg-danger-soft/40 p-3"
                    : status === "pass"
                      ? "flex items-start gap-3 bg-success-soft/30 p-3"
                      : "flex items-start gap-3 p-3"
                }
              >
                <span className="w-14 shrink-0 font-medium text-foreground">{record.label}</span>
                <Badge variant={rowBadge.variant} size="sm" className="shrink-0">
                  {rowBadge.label}
                </Badge>
                <span className="text-body-sm text-muted-foreground">{result?.detail ?? "Not checked yet."}</span>
              </li>
            );
          })}
        </ul>
        {lookupError ? <p className="text-caption text-warning">{lookupError.detail} Showing the last good result.</p> : null}

        <SelectorEditor domain={domain} />
      </CardContent>
    </Card>
  );
}

/** Sending domains: SPF / DKIM / DMARC / MX per domain the org sends from.
 * Checked every 6 hours by the backend; "Check now" runs it on demand. */
export function SendingDomainsPanel(): React.ReactElement {
  const { domains, isLoading, isError, errorMessage, refetch } = useSendingDomains();
  const { checkAll, isCheckingAll } = useCheckSendingDomains();

  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3">
        <div className="flex flex-col gap-1.5">
          <CardTitle className="flex items-center gap-2">
            <Globe className="size-4" />
            Sending domains
          </CardTitle>
          <CardDescription>
            DNS records receivers check before trusting your mail. A failing domain blocks campaign launch.
          </CardDescription>
        </div>
        <Button variant="outline" size="sm" onClick={checkAll} disabled={isCheckingAll}>
          <RefreshCw className="size-4" />
          {isCheckingAll ? "Checking…" : "Check all"}
        </Button>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {isLoading ? (
          <Skeleton className="h-48 w-full" />
        ) : isError ? (
          <ErrorState title="Couldn't load sending domains" description={errorMessage ?? undefined} onRetry={refetch} />
        ) : domains.length === 0 ? (
          <EmptyState
            icon={Globe}
            title="No sending domains"
            description="Connect a sender mailbox and its domain shows up here."
          />
        ) : (
          domains.map((domain) => <DomainCard key={domain.id} domain={domain} />)
        )}
      </CardContent>
    </Card>
  );
}

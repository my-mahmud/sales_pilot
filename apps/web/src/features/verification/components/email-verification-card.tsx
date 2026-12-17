"use client";

import { format } from "date-fns";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ChevronDown, ChevronUp, MailCheck } from "@/icons";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { useVerificationSummary } from "../hooks/use-verification";
import type { VerificationTarget } from "../types";
import { StepTimeline } from "./step-timeline";
import { VerificationBadge } from "./verification-badge";
import { VerifyEmailDialog } from "./verify-email-dialog";

export interface EmailVerificationCardProps {
  target: VerificationTarget;
  id: string;
  email: string | null | undefined;
}

/** Lead/contact sidebar card: current verdict, "Verify" button, latest
 * step-by-step result and earlier runs. */
export function EmailVerificationCard({ target, id, email }: EmailVerificationCardProps): React.ReactElement {
  const { hasPermission } = usePermissions();
  const canRun = hasPermission("verification.run");
  const summary = useVerificationSummary(target, id, !!email);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const data = summary.data;
  const earlier = (data?.history ?? []).slice(1);

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between gap-2 space-y-0">
        <CardTitle>Email verification</CardTitle>
        {canRun && email && (
          <Button size="sm" variant="outline" onClick={() => setDialogOpen(true)}>
            <MailCheck className="size-4" />
            Verify
          </Button>
        )}
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {!email ? (
          <p className="text-body-sm text-muted-foreground">No email address to verify.</p>
        ) : summary.isLoading ? (
          <Skeleton className="h-20 w-full" />
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <VerificationBadge status={data?.status} verifiedAt={data?.verified_at} verifiedBy={data?.verified_by} />
              {data?.verified_at && (
                <span className="text-caption text-muted-foreground">
                  {format(new Date(data.verified_at), "d MMM yyyy")}
                </span>
              )}
            </div>
            {data?.latest_run ? (
              <StepTimeline run={data.latest_run} />
            ) : (
              <p className="text-body-sm text-muted-foreground">
                Not checked yet. Verify to see whether the address can receive mail.
              </p>
            )}
            {earlier.length > 0 && (
              <div className="flex flex-col gap-2">
                <button
                  type="button"
                  className="flex items-center gap-1 self-start text-caption font-medium text-muted-foreground hover:text-foreground"
                  onClick={() => setShowHistory((v) => !v)}
                >
                  {showHistory ? <ChevronUp className="size-3.5" /> : <ChevronDown className="size-3.5" />}
                  Earlier checks ({earlier.length})
                </button>
                {showHistory &&
                  earlier.map((run) => (
                    <div key={run.id} className="flex items-center justify-between gap-2 text-caption">
                      <VerificationBadge status={run.final_status ?? (run.status === "completed" ? "error" : "pending")} />
                      <span className="truncate text-muted-foreground">
                        {["Basic checks", ...run.steps.slice(1).map((s) => s.label)].join(" → ")}
                      </span>
                      <span className="shrink-0 text-muted-foreground">
                        {format(new Date(run.created_at), "d MMM, HH:mm")}
                      </span>
                    </div>
                  ))}
              </div>
            )}
          </>
        )}
      </CardContent>
      <VerifyEmailDialog
        open={dialogOpen}
        onOpenChange={setDialogOpen}
        target={target}
        ids={[id]}
        onFinished={() => void summary.refetch()}
      />
    </Card>
  );
}

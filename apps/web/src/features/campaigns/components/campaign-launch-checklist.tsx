"use client";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { CheckCircle2, XCircle } from "@/icons";
import type { LaunchChecklistResponse } from "../types";

export interface CampaignLaunchChecklistProps {
  checklist: LaunchChecklistResponse | undefined;
  isLoading: boolean;
}

/** The checks Activate waits for. The server runs the same list and refuses
 * to activate while any of them fails. */
export function CampaignLaunchChecklist({ checklist, isLoading }: CampaignLaunchChecklistProps): React.ReactElement {
  return (
    <Card className="lg:col-span-2">
      <CardHeader className="flex flex-row items-center justify-between gap-3">
        <CardTitle>Launch checklist</CardTitle>
        {checklist && (
          <Badge variant={checklist.ready ? "success" : "warning"}>
            {checklist.ready ? "Ready to activate" : "Not ready yet"}
          </Badge>
        )}
      </CardHeader>
      <CardContent>
        {isLoading || !checklist ? (
          <div className="flex flex-col gap-2">
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </div>
        ) : (
          <ul className="flex flex-col gap-3">
            {checklist.items.map((item) => (
              <li key={item.key} className="flex items-start gap-3">
                {item.passed ? (
                  <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-success" aria-label="Passed" />
                ) : (
                  <XCircle className="mt-0.5 size-4 shrink-0 text-danger" aria-label="Not passed" />
                )}
                <div className="flex flex-col">
                  <span className="text-body-sm font-medium text-foreground">{item.label}</span>
                  <span className="text-body-sm text-muted-foreground">{item.detail}</span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

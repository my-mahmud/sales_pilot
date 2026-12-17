"use client";

import { format } from "date-fns";
import Link from "next/link";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { AlertTriangle, ExternalLink } from "@/icons";
import { useEnrichmentView } from "../hooks/use-icp";
import {
  ENRICHMENT_STATUS_LABELS,
  formatFieldValue,
  SOURCE_TYPE_LABELS,
  type FieldProvenance,
  type IcpRecordType,
} from "../types";

const FIELD_LABELS: Record<string, string> = {
  industry: "Industry",
  employee_count: "Employees",
  country: "Country",
  city: "City",
  website: "Website",
  domain: "Domain",
  seniority: "Seniority",
  department: "Department",
  annual_revenue: "Revenue",
  linkedin_url: "LinkedIn",
  technologies: "Technologies",
  description: "Description",
};

const SOURCE_VARIANT: Record<string, "success" | "info" | "default" | "soft"> = {
  manual_verified: "success",
  provider: "info",
  rule: "default",
  ai_inferred: "soft",
};

export interface EnrichmentCardProps {
  target: IcpRecordType;
  id: string;
}

/** Shows where each enriched value came from (person, provider, rule or AI research). */
export function EnrichmentCard({ target, id }: EnrichmentCardProps): React.ReactElement {
  const view = useEnrichmentView(target, id);
  const data = view.data;

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between gap-2 space-y-0">
        <CardTitle>Enrichment</CardTitle>
        {data?.enrichment_status && (
          <Badge variant={data.enrichment_status === "completed" ? "success" : data.enrichment_status === "failed" ? "danger" : "warning"} size="sm">
            {ENRICHMENT_STATUS_LABELS[data.enrichment_status] ?? data.enrichment_status}
          </Badge>
        )}
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {view.isLoading ? (
          <Skeleton className="h-24 w-full" />
        ) : !data ? (
          <p className="text-body-sm text-muted-foreground">Enrichment details are unavailable.</p>
        ) : (
          <>
            {data.enriched_at ? (
              <p className="text-caption text-muted-foreground">
                Last enriched {format(new Date(data.enriched_at), "d MMM yyyy, HH:mm")}
                {data.company_name ? ` · company: ${data.company_name}` : ""}
              </p>
            ) : (
              <p className="text-body-sm text-muted-foreground">Not enriched yet.</p>
            )}
            {data.open_conflicts > 0 && (
              <Link
                href="/enrichment/conflicts"
                className="flex items-center gap-1.5 rounded-md bg-warning-soft px-2 py-1.5 text-caption font-medium text-warning hover:underline"
              >
                <AlertTriangle className="size-3.5" />
                {data.open_conflicts} value{data.open_conflicts === 1 ? "" : "s"} need review: research disagrees with
                what&apos;s saved
              </Link>
            )}
            <FieldList title="This record" rows={data.fields} />
            <FieldList title="Company" rows={data.company_fields} />
            {data.sources.length > 0 && (
              <div className="flex flex-col gap-1">
                <span className="text-caption font-medium text-foreground">Sources</span>
                {data.sources.slice(0, 5).map((source) => (
                  <a
                    key={source.url}
                    href={source.url}
                    target="_blank"
                    rel="noreferrer noopener"
                    className="flex items-center gap-1 truncate text-caption text-primary hover:underline"
                  >
                    <ExternalLink className="size-3 shrink-0" />
                    <span className="truncate">{source.url}</span>
                  </a>
                ))}
              </div>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}

function FieldList({ title, rows }: { title: string; rows: FieldProvenance[] }): React.ReactElement | null {
  if (rows.length === 0) return null;
  return (
    <div className="flex flex-col gap-1">
      <span className="text-caption font-medium text-foreground">{title}</span>
      <dl className="flex flex-col divide-y divide-border rounded-md border border-border">
        {rows.map((row) => (
          <div key={row.field} className="flex items-center gap-2 px-2.5 py-1.5 text-body-sm">
            <dt className="w-24 shrink-0 text-caption text-muted-foreground">{FIELD_LABELS[row.field] ?? row.field}</dt>
            <dd className="flex-1 truncate text-foreground">{formatFieldValue(row.value)}</dd>
            <Tooltip>
              <TooltipTrigger asChild>
                <span className="inline-flex">
                  <Badge variant={SOURCE_VARIANT[row.source_type] ?? "default"} size="sm">
                    {SOURCE_TYPE_LABELS[row.source_type] ?? row.source_type}
                  </Badge>
                </span>
              </TooltipTrigger>
              <TooltipContent>
                {row.provider ? `${row.provider} · ` : ""}
                {row.confidence != null ? `${Math.round(row.confidence * 100)}% confidence · ` : ""}
                {format(new Date(row.retrieved_at), "d MMM yyyy")}
              </TooltipContent>
            </Tooltip>
          </div>
        ))}
      </dl>
    </div>
  );
}

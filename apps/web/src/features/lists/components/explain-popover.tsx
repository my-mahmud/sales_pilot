"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Skeleton } from "@/components/ui/skeleton";
import { CheckCircle2, X } from "@/icons";
import { normalizeApiError } from "@/lib/api/errors";
import { cn } from "@/lib/utils";
import { useExplain } from "../hooks/use-audiences";
import type { ExplainCondition, ExplainGroup } from "../types";

function actualText(node: ExplainCondition): string {
  if (node.operator === "is_empty" || node.operator === "is_not_empty") return "";
  if (node.actual === null || node.actual === undefined || node.actual === "") return "empty";
  if (typeof node.actual === "boolean") return node.actual ? "yes" : "no";
  if (typeof node.actual === "string" && /^\d{4}-\d{2}-\d{2}T/.test(node.actual)) return new Date(node.actual).toLocaleDateString();
  return String(node.actual);
}

function Node({ node }: { node: ExplainGroup | ExplainCondition }): React.ReactElement {
  if (node.type === "condition") {
    const actual = actualText(node);
    return (
      <li className="flex items-start gap-2">
        {node.matched ? (
          <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-success" aria-label="Met" />
        ) : (
          <X className="mt-0.5 size-4 shrink-0 text-danger" aria-label="Not met" />
        )}
        <span className="text-body-sm text-foreground">
          {node.text}
          {actual && <span className="text-muted-foreground"> (this contact: {actual})</span>}
        </span>
      </li>
    );
  }
  return (
    <li className={cn("flex flex-col gap-1", "rounded-md border border-dashed border-border p-2")}>
      <span className="text-caption font-medium text-muted-foreground">
        {node.op === "and" ? "All of these" : "Any of these"} · {node.matched ? "met" : "not met"}
      </span>
      <ul className="flex flex-col gap-1">
        {node.children.map((child, index) => (
          <Node key={index} node={child} />
        ))}
      </ul>
    </li>
  );
}

/** "Why does this contact match?" for a saved segment (SEG-08). */
export function ExplainPopover({ segmentId, contactId }: { segmentId: string; contactId: string }): React.ReactElement {
  const [open, setOpen] = useState(false);
  const query = useExplain(open ? segmentId : null, open ? contactId : null);

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button size="sm" variant="ghost">
          Why?
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-96" align="end">
        {query.isLoading ? (
          <Skeleton className="h-24 w-full" />
        ) : query.isError ? (
          <p className="text-body-sm text-danger">{normalizeApiError(query.error).message}</p>
        ) : query.data ? (
          <div className="flex flex-col gap-2">
            <p className="text-body-sm font-medium text-foreground">
              {query.data.matches ? "This contact matches because:" : "This contact doesn't match now:"}
            </p>
            {query.data.result.children.length === 0 ? (
              <p className="text-body-sm text-muted-foreground">The segment has no conditions, so every contact matches.</p>
            ) : (
              <ul className="flex flex-col gap-1">
                {query.data.result.children.map((child, index) => (
                  <Node key={index} node={child} />
                ))}
              </ul>
            )}
            {query.data.result.op === "or" && query.data.result.children.length > 1 && (
              <p className="text-caption text-muted-foreground">Any one of these is enough.</p>
            )}
          </div>
        ) : null}
      </PopoverContent>
    </Popover>
  );
}

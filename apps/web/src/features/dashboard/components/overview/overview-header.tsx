"use client";

import { format, subDays } from "date-fns";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { CalendarDays } from "@/icons";

export const RANGE_OPTIONS = [7, 14, 30, 90] as const;
export type RangeDays = (typeof RANGE_OPTIONS)[number];

function greeting(hour: number): string {
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

export interface OverviewHeaderProps {
  firstName: string | undefined;
  days: RangeDays;
  onDaysChange: (days: RangeDays) => void;
}

export function OverviewHeader({ firstName, days, onDaysChange }: OverviewHeaderProps): React.ReactElement {
  const now = new Date();
  const from = subDays(now, days - 1);
  const sameYear = from.getFullYear() === now.getFullYear();
  const rangeText = `${format(from, sameYear ? "MMM d" : "MMM d, yyyy")} – ${format(now, "MMM d, yyyy")}`;

  return (
    <div className="flex flex-col gap-4 md:flex-row md:items-end md:justify-between">
      <div className="flex flex-col gap-1">
        <h1 className="text-[1.625rem] font-bold leading-tight tracking-tight text-foreground">
          {greeting(now.getHours())}
          {firstName ? `, ${firstName}` : ""} <span aria-hidden="true">👋</span>
        </h1>
        <p className="text-body-md text-muted-foreground">Here&apos;s what&apos;s happening with your outreach today.</p>
      </div>

      <Select value={String(days)} onValueChange={(v) => onDaysChange(Number(v) as RangeDays)}>
        <SelectTrigger className="h-10 w-full gap-2 bg-card md:w-auto" aria-label="Date range">
          <CalendarDays className="size-4 text-muted-foreground" />
          <SelectValue>
            <span className="tabular-nums">{rangeText}</span>
          </SelectValue>
        </SelectTrigger>
        <SelectContent align="end">
          {RANGE_OPTIONS.map((d) => (
            <SelectItem key={d} value={String(d)}>
              Last {d} days
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}

"use client";

import { useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { PhoneCall, StickyNote } from "@/icons";
import { normalizeApiError } from "@/lib/api/errors";
import { useLogActivity } from "../hooks/use-crm";
import { CALL_OUTCOME_LABELS, type CallOutcome, type TimelineScope } from "../types";

/** Note and call-log form above a timeline (ACT-03). */
export function ActivityComposer({ scope }: { scope: TimelineScope }): React.ReactElement {
  const log = useLogActivity(scope);
  const [type, setType] = useState<"note" | "call">("note");
  const [content, setContent] = useState("");
  const [outcome, setOutcome] = useState<CallOutcome>("connected");
  const [direction, setDirection] = useState<"outbound" | "inbound">("outbound");
  const [minutes, setMinutes] = useState("");
  const [when, setWhen] = useState("");
  const [error, setError] = useState<string | null>(null);
  // One key per draft: a double click or a retry after a timeout creates one activity.
  const draftKey = useRef(crypto.randomUUID());

  async function submit(event: React.FormEvent): Promise<void> {
    event.preventDefault();
    setError(null);
    if (!content.trim()) {
      setError(type === "call" ? "Add a short summary of the call." : "Write something first.");
      return;
    }
    const duration = minutes ? Number(minutes) : null;
    if (duration !== null && (!Number.isFinite(duration) || duration < 0)) {
      setError("Duration must be a number of minutes.");
      return;
    }
    try {
      await log.mutateAsync({
        type,
        content: content.trim(),
        idempotency_key: draftKey.current,
        ...(type === "call"
          ? {
              call: { direction, outcome, duration_minutes: duration },
              occurred_at: when ? new Date(when).toISOString() : undefined,
            }
          : {}),
      });
      setContent("");
      setMinutes("");
      setWhen("");
      draftKey.current = crypto.randomUUID();
    } catch (err) {
      setError(`${normalizeApiError(err).message} Your text is still here, so you can try again.`);
    }
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-3 rounded-md border border-border p-12">
      <Tabs
        value={type}
        onValueChange={(value) => {
          setType(value as "note" | "call");
          draftKey.current = crypto.randomUUID();
        }}
      >
        <TabsList>
          <TabsTrigger value="note">
            <StickyNote className="size-4" />
            Note
          </TabsTrigger>
          <TabsTrigger value="call">
            <PhoneCall className="size-4" />
            Log a call
          </TabsTrigger>
        </TabsList>
      </Tabs>
      <Textarea
        value={content}
        onChange={(e) => setContent(e.target.value)}
        placeholder={type === "call" ? "What was discussed? Next steps?" : "Add a note for your team..."}
        rows={3}
        maxLength={20000}
        aria-label={type === "call" ? "Call summary" : "Note"}
      />
      {type === "call" && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
          <div className="flex flex-col gap-1">
            <Label>Outcome</Label>
            <Select value={outcome} onValueChange={(v) => setOutcome(v as CallOutcome)}>
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {Object.entries(CALL_OUTCOME_LABELS).map(([value, label]) => (
                  <SelectItem key={value} value={value}>
                    {label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="flex flex-col gap-1">
            <Label>Direction</Label>
            <Select value={direction} onValueChange={(v) => setDirection(v as "outbound" | "inbound")}>
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="outbound">Outbound</SelectItem>
                <SelectItem value="inbound">Inbound</SelectItem>
              </SelectContent>
            </Select>
          </div>
          <div className="flex flex-col gap-1">
            <Label htmlFor="call-minutes">Minutes</Label>
            <Input id="call-minutes" inputMode="numeric" value={minutes} onChange={(e) => setMinutes(e.target.value)} placeholder="e.g. 15" />
          </div>
          <div className="flex flex-col gap-1">
            <Label htmlFor="call-when">When</Label>
            <Input id="call-when" type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} />
          </div>
        </div>
      )}
      {error && <p className="text-body-sm text-danger">{error}</p>}
      <div className="flex justify-end">
        <Button type="submit" size="sm" isLoading={log.isPending}>
          {type === "call" ? "Log call" : "Add note"}
        </Button>
      </div>
    </form>
  );
}

"use client";

import { useEffect, useState } from "react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { MultiSelect, type MultiSelectOption } from "@/components/ui/multi-select";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { CheckCircle2, ShieldAlert } from "@/icons";
import { useLeads } from "@/features/leads/hooks/use-leads";
import { useLists, useSegments } from "@/features/lists/hooks/use-audiences";
import { useStartVerification } from "@/features/verification/hooks/use-verification";
import { useCampaign } from "../hooks/use-campaign";
import { useEnrollAudience, useEnrollPreflight } from "../hooks/use-campaign-enrollment";
import {
  type AudienceRules,
  type AudienceSourceRequest,
  DEFAULT_AUDIENCE_RULES,
  type PreflightResponse,
} from "../types";

type SourceTab = "ids" | "list" | "segment";

const RECENT_CONTACT_CHOICES = [0, 14, 30, 60, 90];

export interface EnrollLeadsDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  campaignId: string;
}

/** Pick an audience (leads, a list or a segment), see the pre-flight report
 * (who is ready and why the rest are left out), then enroll only the ready
 * leads. The rules used are saved on the campaign, and the scheduler applies
 * the same ones again right before each send. */
export function EnrollLeadsDialog({ open, onOpenChange, campaignId }: EnrollLeadsDialogProps): React.ReactElement {
  const [tab, setTab] = useState<SourceTab>("ids");
  const [leadIds, setLeadIds] = useState<string[]>([]);
  const [listId, setListId] = useState<string>("");
  const [segmentId, setSegmentId] = useState<string>("");
  const [rules, setRules] = useState<AudienceRules>(DEFAULT_AUDIENCE_RULES);

  const { campaign } = useCampaign(campaignId);
  const { leads, isLoading: leadsLoading } = useLeads({ page_size: 100, archived: false });
  const lists = useLists({ page: 1, page_size: 200 }, open && tab === "list");
  const segments = useSegments({ page: 1, page_size: 200 }, open && tab === "segment");
  const { runPreflight, report, reset, isChecking } = useEnrollPreflight();
  const { enrollAudience, isEnrolling } = useEnrollAudience();
  const { bulk: verifyBulk } = useStartVerification("lead");

  // Start from the campaign's saved rules each time the dialog opens.
  useEffect(() => {
    if (open) setRules(campaign?.audience_rules ?? DEFAULT_AUDIENCE_RULES);
  }, [open, campaign?.audience_rules]);

  const options: MultiSelectOption[] = leads.map((lead) => ({
    value: lead.id,
    label: lead.company_name ? `${lead.full_name} (${lead.company_name})` : lead.full_name,
  }));

  function source(): AudienceSourceRequest | null {
    if (tab === "ids") return leadIds.length ? { source: "ids", lead_ids: leadIds, rules } : null;
    if (tab === "list") return listId ? { source: "list", source_id: listId, rules } : null;
    return segmentId ? { source: "segment", source_id: segmentId, rules } : null;
  }

  // Any change to the selection or the rules makes the old report stale.
  function changed<T>(setter: (value: T) => void): (value: T) => void {
    return (value) => {
      setter(value);
      reset();
    };
  }

  function setRule<K extends keyof AudienceRules>(key: K, value: AudienceRules[K]): void {
    setRules((current) => ({ ...current, [key]: value }));
    reset();
  }

  async function check(): Promise<void> {
    const payload = source();
    if (!payload) return;
    await runPreflight({ campaignId, payload }).catch(() => undefined);
  }

  async function verifyNow(ids: string[]): Promise<void> {
    try {
      await verifyBulk.mutateAsync({ ids, pipeline: { mode: "default", steps: [], stop_rule: null, force: false } });
      reset();
    } catch {
      // toasted by the hook
    }
  }

  async function handleEnroll(): Promise<void> {
    const payload = source();
    if (!payload) return;
    try {
      await enrollAudience({ campaignId, payload });
      setLeadIds([]);
      reset();
      onOpenChange(false);
    } catch {
      // toasted by the hook
    }
  }

  const hasSelection = source() !== null;

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) reset();
        onOpenChange(next);
      }}
    >
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>Enroll leads</DialogTitle>
          <DialogDescription>
            Choose who to email. Each lead is checked first; only ready leads are enrolled.
          </DialogDescription>
        </DialogHeader>

        <div className="flex flex-col gap-4">
          <Tabs value={tab} onValueChange={(value) => changed(setTab)(value as SourceTab)}>
            <TabsList>
              <TabsTrigger value="ids">Pick leads</TabsTrigger>
              <TabsTrigger value="list">From a list</TabsTrigger>
              <TabsTrigger value="segment">From a segment</TabsTrigger>
            </TabsList>
          </Tabs>

          {tab === "ids" && (
            <MultiSelect
              options={options}
              values={leadIds}
              onValuesChange={changed(setLeadIds)}
              placeholder="Select leads..."
              disabled={leadsLoading}
            />
          )}
          {tab === "list" && (
            <Select value={listId} onValueChange={changed(setListId)}>
              <SelectTrigger>
                <SelectValue placeholder={lists.isLoading ? "Loading lists..." : "Choose a list"} />
              </SelectTrigger>
              <SelectContent>
                {(lists.data?.items ?? []).map((item) => (
                  <SelectItem key={item.id} value={item.id}>
                    {item.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}
          {tab === "segment" && (
            <Select value={segmentId} onValueChange={changed(setSegmentId)}>
              <SelectTrigger>
                <SelectValue placeholder={segments.isLoading ? "Loading segments..." : "Choose a segment"} />
              </SelectTrigger>
              <SelectContent>
                {(segments.data?.items ?? []).map((item) => (
                  <SelectItem key={item.id} value={item.id}>
                    {item.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          )}

          <fieldset className="grid gap-3 rounded-lg border border-border p-3 sm:grid-cols-2">
            <legend className="px-1 text-caption text-muted-foreground">Rules</legend>
            <RuleSwitch
              label="Only verified addresses"
              checked={rules.require_verified}
              onChange={(value) => setRule("require_verified", value)}
            />
            <RuleSwitch
              label="Include catch-all domains"
              checked={rules.allow_catch_all}
              disabled={!rules.require_verified}
              onChange={(value) => setRule("allow_catch_all", value)}
            />
            <RuleSwitch
              label="Skip role addresses (info@, sales@)"
              checked={rules.skip_role_addresses}
              onChange={(value) => setRule("skip_role_addresses", value)}
            />
            <RuleSwitch
              label="Skip leads active in another campaign"
              checked={rules.skip_active_elsewhere}
              onChange={(value) => setRule("skip_active_elsewhere", value)}
            />
            <label className="flex items-center justify-between gap-2 text-body-sm text-foreground sm:col-span-2">
              Skip leads emailed in the last
              <Select
                value={String(rules.recent_contact_days)}
                onValueChange={(value) => setRule("recent_contact_days", Number(value))}
              >
                <SelectTrigger className="w-32">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {RECENT_CONTACT_CHOICES.map((days) => (
                    <SelectItem key={days} value={String(days)}>
                      {days === 0 ? "Off" : `${days} days`}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </label>
          </fieldset>

          {report && (
            <PreflightReport
              report={report}
              onVerify={(ids) => void verifyNow(ids)}
              isVerifying={verifyBulk.isPending}
            />
          )}
        </div>

        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          {report ? (
            <Button
              type="button"
              onClick={() => void handleEnroll()}
              isLoading={isEnrolling}
              disabled={report.ready_count === 0}
            >
              Enroll {report.ready_count} ready lead{report.ready_count === 1 ? "" : "s"}
            </Button>
          ) : (
            <Button type="button" onClick={() => void check()} isLoading={isChecking} disabled={!hasSelection}>
              Check audience
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function RuleSwitch({
  label,
  checked,
  disabled,
  onChange,
}: {
  label: string;
  checked: boolean;
  disabled?: boolean;
  onChange: (value: boolean) => void;
}): React.ReactElement {
  return (
    <label className="flex items-center justify-between gap-2 text-body-sm text-foreground">
      {label}
      <Switch checked={checked} disabled={disabled} onCheckedChange={onChange} />
    </label>
  );
}

function PreflightReport({
  report,
  onVerify,
  isVerifying,
}: {
  report: PreflightResponse;
  onVerify: (ids: string[]) => void;
  isVerifying: boolean;
}): React.ReactElement {
  const verifiable = report.needs_verification_lead_ids;
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-border p-3">
      <p className="text-body-sm text-muted-foreground">Selected: {report.total_selected}</p>
      <p className="flex items-center gap-2 text-body-md font-medium text-foreground">
        <CheckCircle2 className="size-4 text-success" />
        {report.ready_count} ready to email
      </p>
      {report.excluded.map((group) => (
        <details key={group.reason} className="group text-body-sm">
          <summary className="flex cursor-pointer list-none items-center gap-2 text-foreground">
            <ShieldAlert className="size-4 text-warning" />
            <span className="tabular-nums">{group.count}</span>
            <span>{group.label}</span>
          </summary>
          {group.samples.length > 0 && (
            <ul className="ml-6 mt-1 flex flex-col gap-0.5 text-caption text-muted-foreground">
              {group.samples.map((sample) => (
                <li key={sample.lead_id}>
                  {sample.full_name}
                  {sample.email ? ` · ${sample.email}` : ""}
                </li>
              ))}
              {group.count > group.samples.length && <li>and {group.count - group.samples.length} more</li>}
            </ul>
          )}
        </details>
      ))}
      {verifiable.length > 0 && (
        <Alert variant="info">
          <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
            <span>
              {verifiable.length} lead(s) can become ready once their address is verified. Verification runs in the
              background; check the audience again when it finishes.
            </span>
            <Button size="sm" variant="outline" isLoading={isVerifying} onClick={() => onVerify(verifiable)}>
              Verify {verifiable.length} now
            </Button>
          </AlertDescription>
        </Alert>
      )}
    </div>
  );
}

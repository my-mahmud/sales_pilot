"use client";

import Link from "next/link";
import { Checkbox } from "@/components/ui/checkbox";
import { IconButton } from "@/components/ui/icon-button";
import { Label } from "@/components/ui/label";
import { RadioGroup, RadioGroupItem } from "@/components/ui/radio-group";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { ChevronDown, ChevronUp, Lock } from "@/icons";
import { cn } from "@/lib/utils";
import {
  EXTERNAL_PROVIDERS,
  STOP_RULE_HINTS,
  STOP_RULE_LABELS,
  type ExternalProviderName,
  type PipelineRequest,
  type ProviderStatus,
  type StopRule,
  type VerificationSettings,
} from "../types";

export interface PipelineBuilderProps {
  value: PipelineRequest;
  onChange: (value: PipelineRequest) => void;
  providers: ProviderStatus[];
  settings: VerificationSettings | undefined;
  canCustomize: boolean;
  canForce: boolean;
  canConfigure: boolean;
}

const KIND_HINT: Record<string, string> = { self_hosted: "free", paid: "paid" };

/** Choose how to check: org default, one provider, or an ordered custom chain. */
export function PipelineBuilder({
  value,
  onChange,
  providers,
  settings,
  canCustomize,
  canForce,
  canConfigure,
}: PipelineBuilderProps): React.ReactElement {
  const byName = new Map(providers.map((p) => [p.name, p]));
  const available = EXTERNAL_PROVIDERS.filter((name) => byName.get(name)?.available);
  const defaultSteps = (settings?.default_steps ?? []).filter((name) => byName.get(name)?.available);
  const label = (name: string): string => byName.get(name as ExternalProviderName)?.label ?? name;

  function setMode(mode: PipelineRequest["mode"]): void {
    if (mode === "single") onChange({ ...value, mode, steps: available.slice(0, 1) });
    else if (mode === "custom") onChange({ ...value, mode, steps: defaultSteps.length ? defaultSteps : available });
    else onChange({ ...value, mode, steps: [] });
  }

  // Custom chain: checked providers first (in order), unchecked after.
  const customOrder: ExternalProviderName[] = [
    ...value.steps,
    ...EXTERNAL_PROVIDERS.filter((name) => !value.steps.includes(name)),
  ];

  function toggle(name: ExternalProviderName, checked: boolean): void {
    const steps = checked ? [...value.steps, name] : value.steps.filter((s) => s !== name);
    onChange({ ...value, steps });
  }

  function move(name: ExternalProviderName, direction: -1 | 1): void {
    const steps = [...value.steps];
    const index = steps.indexOf(name);
    const target = index + direction;
    if (index < 0 || target < 0 || target >= steps.length) return;
    [steps[index], steps[target]] = [steps[target]!, steps[index]!];
    onChange({ ...value, steps });
  }

  const effectiveSteps = value.mode === "default" ? defaultSteps : value.steps;
  const showStopRule = effectiveSteps.length > 1;
  const stopRule: StopRule = value.stop_rule ?? settings?.default_stop_rule ?? "stop_on_definitive";

  return (
    <div className="flex flex-col gap-4">
      <RadioGroup value={value.mode} onValueChange={(mode) => setMode(mode as PipelineRequest["mode"])}>
        <ModeOption value="default" title="Use organization default">
          {defaultSteps.length
            ? `Basic checks → ${defaultSteps.map(label).join(" → ")}`
            : "Basic checks only (no provider in the default pipeline is set up)"}
        </ModeOption>
        <ModeOption value="single" title="Single provider" disabled={!canCustomize || available.length === 0}>
          {value.mode === "single" ? (
            <Select
              value={value.steps[0] ?? ""}
              onValueChange={(name) => onChange({ ...value, steps: [name as ExternalProviderName] })}
            >
              <SelectTrigger className="mt-1 w-56" onClick={(event) => event.stopPropagation()}>
                <SelectValue placeholder="Pick a provider" />
              </SelectTrigger>
              <SelectContent>
                {available.map((name) => (
                  <SelectItem key={name} value={name}>
                    {label(name)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          ) : (
            "Check with one provider only, e.g. Hunter"
          )}
        </ModeOption>
        <ModeOption value="custom" title="Custom chain" disabled={!canCustomize || available.length === 0}>
          Pick providers and their order
        </ModeOption>
      </RadioGroup>

      {!canCustomize && (
        <p className="flex items-center gap-1.5 text-caption text-muted-foreground">
          <Lock className="size-3.5" /> Your organization only allows its default pipeline.
        </p>
      )}

      {value.mode === "custom" && (
        <ol className="flex flex-col divide-y divide-border rounded-md border border-border">
          <li className="flex items-center gap-3 px-3 py-2 text-body-sm text-muted-foreground">
            <Checkbox checked disabled aria-label="Basic checks always run" />
            <span className="flex-1">Basic checks</span>
            <span className="text-caption">always first · free</span>
          </li>
          {customOrder.map((name) => {
            const provider = byName.get(name);
            const checked = value.steps.includes(name);
            const position = value.steps.indexOf(name);
            const disabled = !provider?.available;
            return (
              <li key={name} className={cn("flex items-center gap-3 px-3 py-2 text-body-sm", disabled && "opacity-60")}>
                <Checkbox
                  checked={checked}
                  disabled={disabled}
                  onCheckedChange={(v) => toggle(name, !!v)}
                  aria-label={`Use ${label(name)}`}
                />
                <span className="w-6 text-caption text-muted-foreground">{checked ? position + 1 : ""}</span>
                <span className="flex-1 font-medium text-foreground">{label(name)}</span>
                {disabled ? (
                  canConfigure ? (
                    <Link href="/settings/verification" className="text-caption text-primary hover:underline">
                      Set up
                    </Link>
                  ) : (
                    <span className="text-caption text-muted-foreground">not set up</span>
                  )
                ) : (
                  <span className="text-caption text-muted-foreground">{KIND_HINT[provider.kind] ?? ""}</span>
                )}
                <IconButton
                  icon={ChevronUp}
                  aria-label={`Move ${label(name)} up`}
                  variant="ghost"
                  size="sm"
                  disabled={!checked || position === 0}
                  onClick={() => move(name, -1)}
                />
                <IconButton
                  icon={ChevronDown}
                  aria-label={`Move ${label(name)} down`}
                  variant="ghost"
                  size="sm"
                  disabled={!checked || position === value.steps.length - 1}
                  onClick={() => move(name, 1)}
                />
              </li>
            );
          })}
        </ol>
      )}

      {showStopRule && (
        <div className="flex flex-col gap-1.5">
          <Label>When to stop</Label>
          <Select value={stopRule} onValueChange={(rule) => onChange({ ...value, stop_rule: rule as StopRule })}>
            <SelectTrigger>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {(Object.keys(STOP_RULE_LABELS) as StopRule[]).map((rule) => (
                <SelectItem key={rule} value={rule}>
                  {STOP_RULE_LABELS[rule]}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <p className="text-caption text-muted-foreground">{STOP_RULE_HINTS[stopRule]}</p>
        </div>
      )}

      {canForce && (
        <label className="flex items-center gap-2 text-body-sm text-foreground">
          <Checkbox checked={!!value.force} onCheckedChange={(v) => onChange({ ...value, force: !!v })} />
          Re-check even if a fresh result exists
        </label>
      )}
    </div>
  );
}

function ModeOption({
  value,
  title,
  disabled,
  children,
}: {
  value: string;
  title: string;
  disabled?: boolean;
  children: React.ReactNode;
}): React.ReactElement {
  const id = `pipeline-mode-${value}`;
  return (
    <div className={cn("flex items-start gap-3 rounded-md border border-border p-3", disabled && "opacity-60")}>
      <RadioGroupItem value={value} id={id} disabled={disabled} className="mt-0.5" />
      <div className="flex min-w-0 flex-col">
        <Label htmlFor={id} className="cursor-pointer">
          {title}
        </Label>
        <div className="text-caption text-muted-foreground">{children}</div>
      </div>
    </div>
  );
}

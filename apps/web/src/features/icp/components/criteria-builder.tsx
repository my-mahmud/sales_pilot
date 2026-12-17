"use client";

import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { IconButton } from "@/components/ui/icon-button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { MultiSelect } from "@/components/ui/multi-select";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { TagInput } from "@/components/ui/tag-input";
import { Textarea } from "@/components/ui/textarea";
import { ChevronDown, ChevronUp, Plus, Sparkles, Trash2 } from "@/icons";
import {
  CRITERION_TYPE_HINTS,
  CRITERION_TYPE_LABELS,
  DEPARTMENT_LABELS,
  EMAIL_QUALITY_OPTIONS,
  SENIORITY_LABELS,
  type Criterion,
  type CriterionRule,
  type CriterionType,
} from "../types";

export const MAX_CRITERIA = 20;
export const MAX_AI_QUESTIONS = 5;

const DEFAULT_RULES: Record<CriterionType, CriterionRule> = {
  industry: { mode: "any", values: [] },
  company_size: { min: 50, max: 1000 },
  revenue: { min: null, max: null },
  geography: { mode: "any", values: [] },
  seniority: { values: ["director", "vp", "c_level"] },
  department: { values: [] },
  job_title: { mode: "any", values: [] },
  technology: { mode: "any", values: [] },
  email_quality: { accept: ["valid"] },
  custom_field: { key: "", op: "any", values: [] },
  ai_question: { question: "" },
};

export function newCriterion(type: CriterionType): Criterion {
  return { id: null, type, label: null, weight: 5, must_have: false, rule: structuredClone(DEFAULT_RULES[type]) };
}

/** Client-side check that mirrors the server's normalize_rule. Returns a message or null. */
export function criterionProblem(criterion: Criterion): string | null {
  const rule = criterion.rule;
  switch (criterion.type) {
    case "industry":
    case "geography":
    case "job_title":
    case "technology":
    case "seniority":
    case "department":
      return (rule.values ?? []).length === 0 ? "Add at least one value." : null;
    case "company_size":
    case "revenue":
    case "custom_field":
      if (criterion.type === "custom_field") {
        if (!rule.key?.trim()) return "Enter the custom field key.";
        if (rule.op !== "range") return (rule.values ?? []).length === 0 ? "Add at least one value." : null;
      }
      if (rule.min == null && rule.max == null) return "Set a minimum, a maximum or both.";
      if (rule.min != null && rule.max != null && rule.min > rule.max) return "Minimum is above maximum.";
      return null;
    case "email_quality":
      return (rule.accept ?? []).length === 0 ? "Pick at least one accepted result." : null;
    case "ai_question":
      return (rule.question ?? "").trim().length < 5 ? "Write the question (5+ characters)." : null;
    default:
      return null;
  }
}

export interface CriteriaBuilderProps {
  value: Criterion[];
  onChange: (value: Criterion[]) => void;
  disabled?: boolean;
}

export function CriteriaBuilder({ value, onChange, disabled }: CriteriaBuilderProps): React.ReactElement {
  const aiCount = value.filter((c) => c.type === "ai_question").length;

  function update(index: number, next: Criterion): void {
    onChange(value.map((c, i) => (i === index ? next : c)));
  }

  function move(index: number, direction: -1 | 1): void {
    const target = index + direction;
    if (target < 0 || target >= value.length) return;
    const next = [...value];
    [next[index], next[target]] = [next[target]!, next[index]!];
    onChange(next);
  }

  function add(type: CriterionType): void {
    onChange([...value, newCriterion(type)]);
  }

  return (
    <div className="flex flex-col gap-3">
      {value.length === 0 && (
        <p className="rounded-md border border-dashed border-border p-4 text-center text-body-sm text-muted-foreground">
          No criteria yet. Add the facts that make a record a good fit, like industry, size or seniority.
        </p>
      )}
      {value.map((criterion, index) => (
        <CriterionRow
          key={criterion.id ?? `new-${index}`}
          criterion={criterion}
          disabled={disabled}
          isFirst={index === 0}
          isLast={index === value.length - 1}
          onChange={(next) => update(index, next)}
          onRemove={() => onChange(value.filter((_, i) => i !== index))}
          onMove={(direction) => move(index, direction)}
        />
      ))}
      <div className="flex flex-wrap items-center gap-2">
        <Select
          value=""
          onValueChange={(type) => add(type as CriterionType)}
          disabled={disabled || value.length >= MAX_CRITERIA}
        >
          <SelectTrigger className="w-60">
            <span className="flex items-center gap-1.5">
              <Plus className="size-4" /> Add criterion
            </span>
          </SelectTrigger>
          <SelectContent>
            {(Object.keys(CRITERION_TYPE_LABELS) as CriterionType[]).map((type) => (
              <SelectItem
                key={type}
                value={type}
                disabled={type === "ai_question" && aiCount >= MAX_AI_QUESTIONS}
              >
                {CRITERION_TYPE_LABELS[type]}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <span className="text-caption text-muted-foreground">
          {value.length}/{MAX_CRITERIA} criteria · {aiCount}/{MAX_AI_QUESTIONS} AI questions
        </span>
      </div>
    </div>
  );
}

function CriterionRow({
  criterion,
  disabled,
  isFirst,
  isLast,
  onChange,
  onRemove,
  onMove,
}: {
  criterion: Criterion;
  disabled?: boolean;
  isFirst: boolean;
  isLast: boolean;
  onChange: (value: Criterion) => void;
  onRemove: () => void;
  onMove: (direction: -1 | 1) => void;
}): React.ReactElement {
  const problem = criterionProblem(criterion);
  const setRule = (patch: Partial<CriterionRule>): void => onChange({ ...criterion, rule: { ...criterion.rule, ...patch } });
  const isAi = criterion.type === "ai_question";

  return (
    <div className="flex flex-col gap-3 rounded-lg border border-border p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="flex items-center gap-1.5 text-body-sm font-semibold text-foreground">
          {isAi && <Sparkles className="size-4 text-primary" />}
          {CRITERION_TYPE_LABELS[criterion.type]}
        </span>
        <Input
          className="h-8 max-w-56 flex-1"
          placeholder="Label (optional)"
          value={criterion.label ?? ""}
          disabled={disabled}
          onChange={(event) => onChange({ ...criterion, label: event.target.value || null })}
        />
        <div className="ml-auto flex items-center gap-1">
          <IconButton icon={ChevronUp} aria-label="Move up" variant="ghost" size="sm" disabled={disabled || isFirst} onClick={() => onMove(-1)} />
          <IconButton icon={ChevronDown} aria-label="Move down" variant="ghost" size="sm" disabled={disabled || isLast} onClick={() => onMove(1)} />
          <IconButton icon={Trash2} aria-label="Remove criterion" variant="ghost" size="sm" disabled={disabled} onClick={onRemove} />
        </div>
      </div>
      <p className="text-caption text-muted-foreground">{CRITERION_TYPE_HINTS[criterion.type]}</p>

      <RuleEditor criterion={criterion} setRule={setRule} disabled={disabled} />

      <div className="flex flex-wrap items-center gap-4">
        <div className="flex items-center gap-2">
          <Label htmlFor={`w-${criterion.id ?? "new"}`} className="text-caption">
            Weight
          </Label>
          <input
            id={`w-${criterion.id ?? "new"}`}
            type="range"
            min={0}
            max={10}
            step={1}
            value={criterion.weight}
            disabled={disabled}
            onChange={(event) => onChange({ ...criterion, weight: Number(event.target.value) })}
            className="w-32 accent-primary"
          />
          <span className="w-5 text-caption font-medium text-foreground">{criterion.weight}</span>
        </div>
        <label className="flex items-center gap-2 text-caption">
          <Checkbox
            checked={criterion.must_have}
            disabled={disabled}
            onCheckedChange={(v) => onChange({ ...criterion, must_have: !!v })}
          />
          Must-have (a clear miss caps the score at 30)
        </label>
      </div>
      {problem && <p className="text-caption text-danger">{problem}</p>}
    </div>
  );
}

function ModeSelect({
  value,
  options,
  onChange,
  disabled,
}: {
  value: string;
  options: Record<string, string>;
  onChange: (value: string) => void;
  disabled?: boolean;
}): React.ReactElement {
  return (
    <Select value={value} onValueChange={onChange} disabled={disabled}>
      <SelectTrigger className="h-9 w-44">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {Object.entries(options).map(([key, label]) => (
          <SelectItem key={key} value={key}>
            {label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

function NumberField({
  label,
  value,
  onChange,
  disabled,
}: {
  label: string;
  value: number | null | undefined;
  onChange: (value: number | null) => void;
  disabled?: boolean;
}): React.ReactElement {
  return (
    <div className="flex flex-col gap-1">
      <Label className="text-caption">{label}</Label>
      <Input
        type="number"
        min={0}
        className="h-9 w-36"
        placeholder="Any"
        value={value ?? ""}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value === "" ? null : Math.max(0, Number(event.target.value)))}
      />
    </div>
  );
}

function RuleEditor({
  criterion,
  setRule,
  disabled,
}: {
  criterion: Criterion;
  setRule: (patch: Partial<CriterionRule>) => void;
  disabled?: boolean;
}): React.ReactElement {
  const rule = criterion.rule;
  const values = rule.values ?? [];

  switch (criterion.type) {
    case "industry":
    case "geography":
    case "job_title":
    case "technology": {
      const modes: Record<string, string> =
        criterion.type === "technology"
          ? { any: "Uses any of", all: "Uses all of", none: "Uses none of" }
          : { any: "Is one of", none: "Is not one of" };
      const placeholder =
        criterion.type === "industry"
          ? "e.g. SaaS, Fintech. Press Enter"
          : criterion.type === "geography"
            ? "Country name or code, e.g. US, Germany"
            : criterion.type === "job_title"
              ? "Keyword in the title, e.g. growth"
              : "e.g. HubSpot, Salesforce";
      return (
        <div className="flex flex-wrap items-start gap-2">
          <ModeSelect value={rule.mode ?? "any"} options={modes} onChange={(mode) => setRule({ mode: mode as CriterionRule["mode"] })} disabled={disabled} />
          <TagInput className="min-w-64 flex-1" tags={values} onTagsChange={(next) => setRule({ values: next })} placeholder={placeholder} disabled={disabled} maxTags={50} />
        </div>
      );
    }
    case "company_size":
    case "revenue":
      return (
        <div className="flex flex-wrap gap-3">
          <NumberField label={criterion.type === "revenue" ? "Min revenue (USD)" : "Min employees"} value={rule.min} onChange={(min) => setRule({ min })} disabled={disabled} />
          <NumberField label={criterion.type === "revenue" ? "Max revenue (USD)" : "Max employees"} value={rule.max} onChange={(max) => setRule({ max })} disabled={disabled} />
        </div>
      );
    case "seniority":
    case "department": {
      const labels = criterion.type === "seniority" ? SENIORITY_LABELS : DEPARTMENT_LABELS;
      return (
        <MultiSelect
          options={Object.entries(labels).map(([value, label]) => ({ value, label }))}
          values={values}
          onValuesChange={(next) => setRule({ values: next })}
          placeholder={criterion.type === "seniority" ? "Pick seniority levels" : "Pick departments"}
          disabled={disabled}
        />
      );
    }
    case "email_quality":
      return (
        <div className="flex flex-wrap gap-4">
          {EMAIL_QUALITY_OPTIONS.map((option) => {
            const accept = rule.accept ?? [];
            return (
              <label key={option} className="flex items-center gap-2 text-body-sm">
                <Checkbox
                  checked={accept.includes(option)}
                  disabled={disabled}
                  onCheckedChange={(v) => setRule({ accept: v ? [...accept, option] : accept.filter((a) => a !== option) })}
                />
                {option === "catch_all" ? "Catch-all" : option[0]!.toUpperCase() + option.slice(1)}
              </label>
            );
          })}
        </div>
      );
    case "custom_field":
      return (
        <div className="flex flex-wrap items-end gap-2">
          <div className="flex flex-col gap-1">
            <Label className="text-caption">Field key</Label>
            <Input className="h-9 w-44" value={rule.key ?? ""} disabled={disabled} placeholder="e.g. plan" onChange={(event) => setRule({ key: event.target.value })} />
          </div>
          <ModeSelect value={rule.op ?? "any"} options={{ any: "Is one of", range: "Number in range" }} onChange={(op) => setRule({ op: op as CriterionRule["op"] })} disabled={disabled} />
          {rule.op === "range" ? (
            <>
              <NumberField label="Min" value={rule.min} onChange={(min) => setRule({ min })} disabled={disabled} />
              <NumberField label="Max" value={rule.max} onChange={(max) => setRule({ max })} disabled={disabled} />
            </>
          ) : (
            <TagInput className="min-w-64 flex-1" tags={values} onTagsChange={(next) => setRule({ values: next })} placeholder="Accepted values" disabled={disabled} />
          )}
        </div>
      );
    case "ai_question":
      return (
        <div className="flex flex-col gap-1">
          <Textarea
            rows={2}
            maxLength={500}
            value={rule.question ?? ""}
            disabled={disabled}
            placeholder="e.g. Does this company sell to other businesses with a sales team of 5 or more?"
            onChange={(event) => setRule({ question: event.target.value })}
          />
          <p className="text-caption text-muted-foreground">
            Answered strong / partial / none from the company research and the record. Each answer costs a fraction
            of a cent and is cached.
          </p>
        </div>
      );
    default:
      return <Button variant="ghost" disabled>Unsupported</Button>;
  }
}

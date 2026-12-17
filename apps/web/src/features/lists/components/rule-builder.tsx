"use client";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { MultiSelect } from "@/components/ui/multi-select";
import { Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectTrigger, SelectValue } from "@/components/ui/select";
import { TagInput } from "@/components/ui/tag-input";
import { Plus, Trash2 } from "@/icons";
import { useOrganizationMembers } from "@/features/organizations/hooks/use-organization-members";
import { cn } from "@/lib/utils";
import { useLists } from "../hooks/use-audiences";
import { countConditions, isComplete, MULTI_VALUE_OPERATORS, VALUELESS_OPERATORS } from "../utils/rules";
import { GROUP_LABELS, isGroup, type SegmentCondition, type SegmentField, type SegmentGroup, type SegmentNode } from "../types";

/** Same depth limit as the API (services/segments/rules.py MAX_DEPTH). */
const MAX_DEPTH = 4;
const NO_VALUE = VALUELESS_OPERATORS;
const MULTI = MULTI_VALUE_OPERATORS;
const RELATIVE = /^-(\d{1,4})d$/;

export { countConditions, isComplete };

function defaultValue(field: SegmentField, operator: string): unknown {
  if (NO_VALUE.has(operator)) return undefined;
  if (MULTI.has(operator)) return [];
  if (field.type === "boolean") return true;
  if (field.type === "date") return "-30d";
  return "";
}

function newCondition(field: SegmentField): SegmentCondition {
  const operator = field.operators[0]?.key ?? "eq";
  return { field: field.key, operator, value: defaultValue(field, operator) };
}

// ─── Value editors ──────────────────────────────────────────────────────────

function DateValue({ value, onChange }: { value: unknown; onChange: (value: string) => void }): React.ReactElement {
  const text = typeof value === "string" ? value : "";
  const relative = RELATIVE.exec(text);
  const mode = text && !relative ? "date" : "relative";
  return (
    <div className="flex items-center gap-2">
      <Select value={mode} onValueChange={(next) => onChange(next === "relative" ? "-30d" : new Date().toISOString().slice(0, 10))}>
        <SelectTrigger className="w-32">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="relative">Days ago</SelectItem>
          <SelectItem value="date">A date</SelectItem>
        </SelectContent>
      </Select>
      {mode === "relative" ? (
        <Input
          type="number"
          min={0}
          max={9999}
          className="w-24"
          aria-label="Days ago"
          value={relative ? relative[1] : ""}
          onChange={(event) => onChange(event.target.value ? `-${Math.max(0, Math.floor(Number(event.target.value)))}d` : "")}
        />
      ) : (
        <Input type="date" className="w-40" aria-label="Date" value={text.slice(0, 10)} onChange={(event) => onChange(event.target.value)} />
      )}
    </div>
  );
}

function ValueEditor({ field, condition, onChange }: { field: SegmentField; condition: SegmentCondition; onChange: (value: unknown) => void }): React.ReactElement | null {
  const { members } = useOrganizationMembers();
  const lists = useLists({ page: 1, page_size: 100 }, field.type === "lists");
  const op = condition.operator;
  if (NO_VALUE.has(op)) return null;
  const multi = MULTI.has(op);

  if (field.type === "enum" || field.type === "user" || field.type === "lists") {
    const options =
      field.type === "enum"
        ? field.choices.map((c) => ({ value: c.value, label: c.label }))
        : field.type === "user"
          ? members.map((m) => ({ value: m.id, label: m.full_name || m.email }))
          : (lists.data?.items ?? []).map((l) => ({ value: l.id, label: l.name }));
    if (multi) {
      return (
        <MultiSelect
          options={options}
          values={Array.isArray(condition.value) ? (condition.value as string[]) : []}
          onValuesChange={onChange}
          placeholder="Pick values"
          className="w-56"
        />
      );
    }
    return (
      <Select value={typeof condition.value === "string" && condition.value ? condition.value : undefined} onValueChange={onChange}>
        <SelectTrigger className="w-56">
          <SelectValue placeholder="Pick a value" />
        </SelectTrigger>
        <SelectContent>
          {options.map((option) => (
            <SelectItem key={option.value} value={option.value}>
              {option.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    );
  }
  if (field.type === "boolean") {
    return (
      <Select value={condition.value === false ? "no" : "yes"} onValueChange={(next) => onChange(next === "yes")}>
        <SelectTrigger className="w-28">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value="yes">Yes</SelectItem>
          <SelectItem value="no">No</SelectItem>
        </SelectContent>
      </Select>
    );
  }
  if (field.type === "date") return <DateValue value={condition.value} onChange={onChange} />;
  if (multi || field.type === "tags") {
    return (
      <TagInput
        tags={Array.isArray(condition.value) ? (condition.value as string[]) : []}
        onTagsChange={onChange}
        placeholder="Type and press Enter"
        className="min-w-56"
      />
    );
  }
  if (field.type === "number") {
    return (
      <Input
        type="number"
        className="w-32"
        aria-label="Value"
        min={field.min ?? undefined}
        max={field.max ?? undefined}
        value={condition.value === "" || condition.value === undefined ? "" : String(condition.value)}
        onChange={(event) => onChange(event.target.value === "" ? "" : Number(event.target.value))}
      />
    );
  }
  return (
    <Input
      className="w-56"
      aria-label="Value"
      maxLength={255}
      value={typeof condition.value === "string" ? condition.value : ""}
      onChange={(event) => onChange(event.target.value)}
    />
  );
}

// ─── Condition and group ────────────────────────────────────────────────────

function ConditionRow({
  condition,
  fields,
  onChange,
  onRemove,
  disabled,
}: {
  condition: SegmentCondition;
  fields: SegmentField[];
  onChange: (next: SegmentCondition) => void;
  onRemove: () => void;
  disabled?: boolean;
}): React.ReactElement {
  const field = fields.find((f) => f.key === condition.field);
  const grouped = (Object.keys(GROUP_LABELS) as SegmentField["group"][]).map((group) => ({
    group,
    items: fields.filter((f) => f.group === group),
  }));

  return (
    <div className="flex flex-wrap items-center gap-2 rounded-md border border-border bg-card p-2">
      <Select
        value={condition.field}
        disabled={disabled}
        onValueChange={(key) => {
          const next = fields.find((f) => f.key === key);
          if (next) onChange(newCondition(next));
        }}
      >
        <SelectTrigger className="w-48" aria-label="Field">
          <SelectValue placeholder="Field" />
        </SelectTrigger>
        <SelectContent>
          {grouped
            .filter((g) => g.items.length > 0)
            .map((g) => (
              <SelectGroup key={g.group}>
                <SelectLabel>{GROUP_LABELS[g.group]}</SelectLabel>
                {g.items.map((f) => (
                  <SelectItem key={f.key} value={f.key}>
                    {f.label}
                  </SelectItem>
                ))}
              </SelectGroup>
            ))}
        </SelectContent>
      </Select>
      {field && (
        <Select
          value={condition.operator}
          disabled={disabled}
          onValueChange={(operator) => {
            const keepValue = MULTI.has(operator) === MULTI.has(condition.operator) && !NO_VALUE.has(condition.operator);
            onChange({ ...condition, operator, value: keepValue ? condition.value : defaultValue(field, operator) });
          }}
        >
          <SelectTrigger className="w-36" aria-label="Operator">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {field.operators.map((o) => (
              <SelectItem key={o.key} value={o.key}>
                {o.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      )}
      {field && <ValueEditor field={field} condition={condition} onChange={(value) => onChange({ ...condition, value })} />}
      <Button type="button" size="sm" variant="ghost" aria-label="Remove condition" className="ml-auto" disabled={disabled} onClick={onRemove}>
        <Trash2 className="size-4" />
      </Button>
    </div>
  );
}

function GroupEditor({
  group,
  fields,
  depth,
  onChange,
  onRemove,
  disabled,
}: {
  group: SegmentGroup;
  fields: SegmentField[];
  depth: number;
  onChange: (next: SegmentGroup) => void;
  onRemove?: () => void;
  disabled?: boolean;
}): React.ReactElement {
  const setChild = (index: number, child: SegmentNode | null): void => {
    const conditions = [...group.conditions];
    if (child === null) conditions.splice(index, 1);
    else conditions[index] = child;
    onChange({ ...group, conditions });
  };
  const firstField = fields[0];

  return (
    <div className={cn("flex flex-col gap-2 rounded-lg p-3", depth > 0 ? "border border-dashed border-border bg-muted/40" : "")}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-body-sm text-muted-foreground">Match</span>
        <div className="inline-flex rounded-md border border-border p-0.5" role="radiogroup" aria-label="Group logic">
          {(["and", "or"] as const).map((op) => (
            <button
              key={op}
              type="button"
              role="radio"
              aria-checked={group.op === op}
              disabled={disabled}
              onClick={() => onChange({ ...group, op })}
              className={cn(
                "rounded px-2 py-1 text-caption font-medium",
                group.op === op ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted",
              )}
            >
              {op === "and" ? "All of these" : "Any of these"}
            </button>
          ))}
        </div>
        {onRemove && (
          <Button type="button" size="sm" variant="ghost" className="ml-auto" disabled={disabled} onClick={onRemove}>
            <Trash2 className="size-4" />
            Remove group
          </Button>
        )}
      </div>

      {group.conditions.length === 0 && (
        <p className="text-body-sm text-muted-foreground">
          {depth === 0 ? "No conditions yet: every contact matches." : "Empty group: it doesn't change who matches."}
        </p>
      )}

      {group.conditions.map((child, index) => (
        <div key={index} className="flex flex-col gap-2">
          {index > 0 && <span className="pl-2 text-caption font-medium uppercase text-muted-foreground">{group.op}</span>}
          {isGroup(child) ? (
            <GroupEditor
              group={child}
              fields={fields}
              depth={depth + 1}
              disabled={disabled}
              onChange={(next) => setChild(index, next)}
              onRemove={() => setChild(index, null)}
            />
          ) : (
            <ConditionRow
              condition={child}
              fields={fields}
              disabled={disabled}
              onChange={(next) => setChild(index, next)}
              onRemove={() => setChild(index, null)}
            />
          )}
        </div>
      ))}

      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={disabled || !firstField}
          onClick={() => firstField && onChange({ ...group, conditions: [...group.conditions, newCondition(firstField)] })}
        >
          <Plus className="size-4" />
          Add condition
        </Button>
        {depth < MAX_DEPTH - 1 && (
          <Button
            type="button"
            size="sm"
            variant="ghost"
            disabled={disabled || !firstField}
            onClick={() =>
              firstField &&
              onChange({
                ...group,
                conditions: [...group.conditions, { op: group.op === "and" ? "or" : "and", conditions: [newCondition(firstField)] }],
              })
            }
          >
            <Plus className="size-4" />
            Add group
          </Button>
        )}
      </div>
    </div>
  );
}

export interface RuleBuilderProps {
  value: SegmentGroup;
  onChange: (next: SegmentGroup) => void;
  fields: SegmentField[];
  disabled?: boolean;
}

/** Nested AND/OR rule editor over the server's field allow-list (SEG-04, SEG-05). */
export function RuleBuilder({ value, onChange, fields, disabled }: RuleBuilderProps): React.ReactElement {
  return <GroupEditor group={value} fields={fields} depth={0} onChange={onChange} disabled={disabled} />;
}

import type { ContactResponse } from "@/features/contacts/types";

export interface UserRef {
  id: string;
  full_name: string;
}

export interface ContactList {
  id: string;
  name: string;
  description: string | null;
  owner: UserRef | null;
  member_count: number;
  archived_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ListPayload {
  name?: string;
  description?: string | null;
  archived?: boolean;
}

export interface ListAddResult {
  added: number;
  already_members: number;
  skipped: number;
}

export interface ContactListMembership {
  list_id: string;
  list_name: string;
  archived: boolean;
  added_at: string;
  source: string;
  added_by: UserRef | null;
}

// ─── Segments ────────────────────────────────────────────────────────────────

export type SegmentFieldType = "string" | "enum" | "number" | "date" | "boolean" | "user" | "tags" | "lists";

export interface SegmentCondition {
  field: string;
  operator: string;
  value?: unknown;
}

export interface SegmentGroup {
  op: "and" | "or";
  conditions: SegmentNode[];
}

export type SegmentNode = SegmentCondition | SegmentGroup;

export function isGroup(node: SegmentNode): node is SegmentGroup {
  return "conditions" in node;
}

export interface SegmentField {
  key: string;
  label: string;
  type: SegmentFieldType;
  group: "contact" | "company" | "activity" | "membership";
  operators: { key: string; label: string }[];
  choices: { value: string; label: string }[];
  description: string | null;
  min?: number | null;
  max?: number | null;
}

export interface Segment {
  id: string;
  name: string;
  description: string | null;
  rules: SegmentGroup;
  summary: string;
  version: number;
  last_count: number | null;
  last_evaluated_at: string | null;
  owner: UserRef | null;
  archived_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface SegmentPayload {
  name?: string;
  description?: string | null;
  rules?: SegmentGroup;
  archived?: boolean;
}

export interface SegmentPreview {
  count: number;
  capped: boolean;
  cap: number;
  summary: string;
  page: number;
  page_size: number;
  contacts: ContactResponse[];
  duration_ms: number;
}

export interface ExplainCondition {
  type: "condition";
  field: string;
  label: string;
  operator: string;
  value: unknown;
  text: string;
  matched: boolean;
  actual: unknown;
}

export interface ExplainGroup {
  type: "group";
  op: "and" | "or";
  matched: boolean;
  effective: boolean;
  children: (ExplainCondition | ExplainGroup)[];
}

export interface SegmentExplain {
  segment_id: string;
  segment_version: number;
  contact_id: string;
  matches: boolean;
  summary: string;
  result: ExplainGroup;
}

export interface SegmentMatch {
  id: string;
  name: string;
  summary: string;
}

export const GROUP_LABELS: Record<SegmentField["group"], string> = {
  contact: "Contact",
  company: "Primary company",
  activity: "Dates",
  membership: "Lists",
};

export const EMPTY_RULES: SegmentGroup = { op: "and", conditions: [] };

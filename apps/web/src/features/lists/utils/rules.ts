import { isGroup, type SegmentNode } from "../types";

const NO_VALUE = new Set(["is_empty", "is_not_empty"]);
const MULTI = new Set(["in", "not_in"]);

/** A condition with its value filled in; incomplete ones are not sent for preview. */
export function isComplete(node: SegmentNode): boolean {
  if (isGroup(node)) return node.conditions.every(isComplete);
  if (!node.field || !node.operator) return false;
  if (NO_VALUE.has(node.operator)) return true;
  if (MULTI.has(node.operator)) return Array.isArray(node.value) && node.value.length > 0;
  return node.value !== undefined && node.value !== null && node.value !== "";
}

export function countConditions(node: SegmentNode): number {
  return isGroup(node) ? node.conditions.reduce((sum, child) => sum + countConditions(child), 0) : 1;
}

/** Operators that take no value / a list of values. */
export const VALUELESS_OPERATORS = NO_VALUE;
export const MULTI_VALUE_OPERATORS = MULTI;

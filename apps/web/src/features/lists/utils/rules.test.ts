import { describe, expect, it } from "vitest";
import type { SegmentGroup } from "../types";
import { countConditions, isComplete } from "./rules";

describe("segment rule helpers", () => {
  it("treats an empty rule set as complete", () => {
    expect(isComplete({ op: "and", conditions: [] })).toBe(true);
    expect(countConditions({ op: "and", conditions: [] })).toBe(0);
  });

  it("needs a value unless the operator takes none", () => {
    expect(isComplete({ field: "company.industry", operator: "eq", value: "" })).toBe(false);
    expect(isComplete({ field: "company.industry", operator: "eq", value: "SaaS" })).toBe(true);
    expect(isComplete({ field: "company.industry", operator: "is_empty" })).toBe(true);
    expect(isComplete({ field: "contact.icp_score", operator: "gte", value: 0 })).toBe(true);
    expect(isComplete({ field: "contact.is_decision_maker", operator: "eq", value: false })).toBe(true);
  });

  it("needs at least one value for in / not in", () => {
    expect(isComplete({ field: "contact.seniority", operator: "in", value: [] })).toBe(false);
    expect(isComplete({ field: "contact.seniority", operator: "not_in", value: ["vp"] })).toBe(true);
  });

  it("checks and counts nested groups", () => {
    const rules: SegmentGroup = {
      op: "and",
      conditions: [
        { field: "company.industry", operator: "eq", value: "SaaS" },
        { op: "or", conditions: [{ field: "contact.icp_score", operator: "gte", value: 70 }, { field: "contact.country", operator: "eq", value: "" }] },
      ],
    };
    expect(countConditions(rules)).toBe(3);
    expect(isComplete(rules)).toBe(false);
  });
});

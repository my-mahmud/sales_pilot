import { describe, expect, it } from "vitest";
import type { EmailPerformanceAnalyticsResponse } from "../../analytics/types";
import { emailRates, fillDays, toWeekly } from "../utils/email-trend";

const point = (date: string, sent: number) => ({
  date, sent, delivered: sent, opened: 1, clicked: 0, bounced: 0, open_rate: 0, click_rate: 0, bounce_rate: 0,
});

describe("fillDays", () => {
  it("lays out every day of the window and zero-fills the gaps", () => {
    const response = { daily: [point("2026-12-17", 5), point("2026-12-19", 2)] } as EmailPerformanceAnalyticsResponse;
    const days = fillDays(response, 4, new Date("2026-12-19T15:00:00Z"));
    expect(days.map((d) => d.date)).toEqual(["2026-12-16", "2026-12-17", "2026-12-18", "2026-12-19"]);
    expect(days.map((d) => d.sent)).toEqual([0, 5, 0, 2]);
  });
});

describe("toWeekly", () => {
  it("sums into 7-day buckets with the latest week complete", () => {
    const days = fillDays(undefined, 10, new Date("2026-12-19T00:00:00Z")).map((d) => ({ ...d, sent: 1 }));
    const weeks = toWeekly(days);
    expect(weeks.map((w) => w.sent)).toEqual([3, 7]);
    expect(weeks[1]!.date).toBe("2026-12-13");
  });
});

describe("emailRates", () => {
  it("uses delivered for opens and sent for bounces, like the API", () => {
    const r = emailRates({ sent: 100, delivered: 80, opened: 40, clicked: 8, bounced: 20, complained: 1 });
    expect(r.openRate).toBe(0.5);
    expect(r.bounceRate).toBe(0.2);
    expect(r.deliveryRate).toBe(0.8);
    expect(r.spamRate).toBe(0.01);
  });
});

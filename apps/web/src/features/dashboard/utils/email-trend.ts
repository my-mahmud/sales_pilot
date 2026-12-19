import type { EmailPerformanceAnalyticsResponse } from "../../analytics/types";

export interface EmailTotals {
  sent: number;
  delivered: number;
  opened: number;
  clicked: number;
  bounced: number;
  complained: number;
}

export interface EmailTrendPoint {
  /** YYYY-MM-DD (UTC, as the API buckets it) — the first day of the bucket. */
  date: string;
  sent: number;
  opened: number;
  clicked: number;
  bounced: number;
}

export const EMPTY_TOTALS: EmailTotals = { sent: 0, delivered: 0, opened: 0, clicked: 0, bounced: 0, complained: 0 };

export function totalsOf(r: EmailPerformanceAnalyticsResponse | undefined): EmailTotals {
  if (!r) return EMPTY_TOTALS;
  return {
    sent: r.total_sent,
    delivered: r.total_delivered,
    opened: r.total_opened,
    clicked: r.total_clicked,
    bounced: r.total_bounced,
    complained: r.total_complained,
  };
}

export function subtract(a: EmailTotals, b: EmailTotals): EmailTotals {
  return {
    sent: Math.max(0, a.sent - b.sent),
    delivered: Math.max(0, a.delivered - b.delivered),
    opened: Math.max(0, a.opened - b.opened),
    clicked: Math.max(0, a.clicked - b.clicked),
    bounced: Math.max(0, a.bounced - b.bounced),
    complained: Math.max(0, a.complained - b.complained),
  };
}

/** The API only returns days that had events; this lays out every day of the window. */
export function fillDays(response: EmailPerformanceAnalyticsResponse | undefined, days: number, today = new Date()): EmailTrendPoint[] {
  const byDate = new Map((response?.daily ?? []).map((d) => [d.date, d]));
  const points: EmailTrendPoint[] = [];
  const end = Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate());
  for (let i = days - 1; i >= 0; i -= 1) {
    const date = new Date(end - i * 86_400_000).toISOString().slice(0, 10);
    const d = byDate.get(date);
    points.push({ date, sent: d?.sent ?? 0, opened: d?.opened ?? 0, clicked: d?.clicked ?? 0, bounced: d?.bounced ?? 0 });
  }
  return points;
}

/** Sums daily points into consecutive 7-day buckets, labelled by their first day. */
export function toWeekly(points: EmailTrendPoint[]): EmailTrendPoint[] {
  const weeks: EmailTrendPoint[] = [];
  // Bucket from the end so the latest week is always a full 7 days.
  for (let end = points.length; end > 0; end -= 7) {
    const slice = points.slice(Math.max(0, end - 7), end);
    weeks.unshift(
      slice.reduce<EmailTrendPoint>(
        (acc, p) => ({
          date: acc.date,
          sent: acc.sent + p.sent,
          opened: acc.opened + p.opened,
          clicked: acc.clicked + p.clicked,
          bounced: acc.bounced + p.bounced,
        }),
        { date: slice[0]!.date, sent: 0, opened: 0, clicked: 0, bounced: 0 },
      ),
    );
  }
  return weeks;
}

/** Same formulas as the API: opens and clicks over delivered (or sent), bounces and complaints over sent. */
export const emailRates = (t: EmailTotals) => {
  const base = t.delivered || t.sent;
  return {
    openRate: base ? t.opened / base : 0,
    clickRate: base ? t.clicked / base : 0,
    bounceRate: t.sent ? t.bounced / t.sent : 0,
    spamRate: t.sent ? t.complained / t.sent : 0,
    deliveryRate: t.sent ? Math.min(1, t.delivered / t.sent) : 0,
  };
};

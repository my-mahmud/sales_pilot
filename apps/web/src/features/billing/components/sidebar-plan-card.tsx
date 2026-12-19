"use client";

import { differenceInCalendarDays } from "date-fns";
import { motion } from "framer-motion";
import Link from "next/link";
import { useSubscription } from "../hooks/use-subscription";
import { useUsage } from "../hooks/use-usage";

/**
 * The plan summary at the foot of the sidebar: plan name, trial days left
 * (or renewal date), and today's sending allowance from `/billing/usage`.
 * Renders nothing while loading or when the user can't read billing (the
 * endpoint is permission-gated), so it never shows a broken card.
 */
export function SidebarPlanCard(): React.ReactElement | null {
  const { usage, isLoading, isError } = useUsage();
  const { subscription } = useSubscription();

  if (isLoading || isError || !usage) return null;

  const isTrial = usage.subscription_status === "trialing";
  const trialEnd = subscription?.trial_ends_at ? new Date(subscription.trial_ends_at) : null;
  const daysLeft = trialEnd ? Math.max(0, differenceInCalendarDays(trialEnd, new Date())) : null;

  const sent = usage.emails_sent_today;
  const remaining = usage.emails_remaining_today;
  const limit = remaining === null ? null : sent + remaining;
  const percent = limit ? Math.min(100, Math.round((sent / limit) * 100)) : 0;

  let subline: string;
  if (isTrial && daysLeft !== null) subline = `${daysLeft} ${daysLeft === 1 ? "day" : "days"} left in trial`;
  else if (usage.renew_date) subline = `Renews ${new Date(usage.renew_date).toLocaleDateString(undefined, { month: "short", day: "numeric" })}`;
  else subline = usage.billing_cycle === "annual" ? "Billed yearly" : "Billed monthly";

  return (
    <div className="rounded-lg bg-sidebar-card p-4">
      <p className="text-body-md font-semibold text-sidebar-foreground">{usage.plan_name} plan</p>
      <p className="mt-0.5 text-caption text-sidebar-muted">{subline}</p>

      {limit !== null ? (
        <>
          <div
            className="mt-3 h-1.5 overflow-hidden rounded-full bg-sidebar-accent"
            role="progressbar"
            aria-label="Emails sent today"
            aria-valuemin={0}
            aria-valuemax={limit}
            aria-valuenow={sent}
          >
            <motion.div
              className="h-full rounded-full bg-gradient-to-r from-info to-primary"
              initial={{ width: 0 }}
              animate={{ width: `${percent}%` }}
              transition={{ duration: 0.9, ease: [0.22, 1, 0.36, 1], delay: 0.2 }}
            />
          </div>
          <p className="mt-2 text-caption text-sidebar-muted">
            <span className="font-semibold text-sidebar-foreground tabular-nums">{sent.toLocaleString()}</span> /{" "}
            <span className="tabular-nums">{limit.toLocaleString()}</span> emails today
          </p>
        </>
      ) : (
        <p className="mt-3 text-caption text-sidebar-muted">
          <span className="font-semibold text-sidebar-foreground tabular-nums">{sent.toLocaleString()}</span> emails sent
          today, no daily limit
        </p>
      )}

      <Link
        href="/settings/billing"
        className="mt-3 flex h-9 items-center justify-center rounded-md bg-primary text-body-sm font-semibold text-primary-foreground transition-colors duration-fast hover:bg-primary-hover focus-visible:!outline-none focus-visible:ring-2 focus-visible:ring-sidebar-ring"
      >
        {isTrial ? "Upgrade plan" : "Manage plan"}
      </Link>
    </div>
  );
}

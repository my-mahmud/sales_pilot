import { PermissionGuard } from "@/components/guards";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { CurrentPlanCard } from "@/features/billing/components/current-plan-card";
import { InvoiceHistoryTable } from "@/features/billing/components/invoice-history-table";
import { PaymentMethodsList } from "@/features/billing/components/payment-methods-list";
import { PlanComparisonTable } from "@/features/billing/components/plan-comparison-table";
import { UsageDashboard } from "@/features/billing/components/usage-dashboard";

export default function BillingSettingsPage(): React.ReactElement {
  return (
    <PermissionGuard permission="billing.read">
      <div className="flex flex-col gap-6">
        <CurrentPlanCard />

        <Card>
          <CardHeader>
            <CardTitle>Plans</CardTitle>
            <CardDescription>
              Upgrade or downgrade anytime — plan changes take effect immediately with prorated billing.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <PlanComparisonTable />
          </CardContent>
        </Card>

        <PaymentMethodsList />

        <InvoiceHistoryTable />

        <UsageDashboard />
      </div>
    </PermissionGuard>
  );
}

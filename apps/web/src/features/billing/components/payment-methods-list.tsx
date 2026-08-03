"use client";

import { useState } from "react";
import { CreditCard, Trash2 } from "@/icons";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ConfirmDialog, useConfirmDialog } from "@/components/ui/confirm-dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { IconButton } from "@/components/ui/icon-button";
import { Skeleton } from "@/components/ui/skeleton";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { useCreateBillingPortalSession } from "../hooks/use-billing-portal";
import { useDeletePaymentMethod, useSetDefaultPaymentMethod } from "../hooks/use-payment-method-mutations";
import { usePaymentMethods } from "../hooks/use-payment-methods";
import type { PaymentMethodResponse } from "../types";

export function PaymentMethodsList(): React.ReactElement {
  const { paymentMethods, isLoading, isError, errorMessage } = usePaymentMethods();
  const { hasPermission } = usePermissions();
  const canManage = hasPermission("billing.manage");
  const { createBillingPortalSession, isCreating: isOpeningPortal } = useCreateBillingPortalSession();
  const { setDefaultPaymentMethod, isSettingDefault } = useSetDefaultPaymentMethod();
  const { deletePaymentMethod, isDeleting } = useDeletePaymentMethod();
  const removeConfirm = useConfirmDialog();
  const [pendingRemoval, setPendingRemoval] = useState<PaymentMethodResponse | null>(null);

  async function handleConfirmRemove(): Promise<void> {
    if (!pendingRemoval) return;
    await deletePaymentMethod(pendingRemoval.id);
    removeConfirm.close();
    setPendingRemoval(null);
  }

  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between gap-4">
        <div>
          <CardTitle>Payment methods</CardTitle>
          <CardDescription>Cards on file for your subscription, managed via Stripe.</CardDescription>
        </div>
        {canManage && (
          <Button variant="outline" size="sm" onClick={() => createBillingPortalSession()} isLoading={isOpeningPortal}>
            Add payment method
          </Button>
        )}
      </CardHeader>
      <CardContent>
        {isLoading ? (
          <div className="flex flex-col gap-3">
            <Skeleton className="h-14 w-full" />
            <Skeleton className="h-14 w-full" />
          </div>
        ) : isError ? (
          <ErrorState title="Couldn't load payment methods" description={errorMessage ?? undefined} />
        ) : paymentMethods.length === 0 ? (
          <EmptyState
            icon={CreditCard}
            title="No payment methods yet"
            description="Add a card to upgrade your plan."
          />
        ) : (
          <ul className="flex flex-col gap-3">
            {paymentMethods.map((method) => (
              <li
                key={method.id}
                className="flex flex-wrap items-center justify-between gap-4 rounded-lg border border-border p-3"
              >
                <div className="flex items-center gap-3">
                  <span className="flex size-9 items-center justify-center rounded-md bg-muted text-caption font-semibold uppercase text-muted-foreground">
                    {method.brand ?? method.type}
                  </span>
                  <div className="flex flex-col">
                    <span className="text-body-sm font-medium text-foreground">
                      {method.brand ? `${method.brand} •••• ${method.last4}` : `•••• ${method.last4 ?? "----"}`}
                    </span>
                    {method.exp_month && method.exp_year && (
                      <span className="text-caption text-muted-foreground">
                        Expires {String(method.exp_month).padStart(2, "0")}/{method.exp_year}
                      </span>
                    )}
                  </div>
                  {method.is_default && <Badge variant="soft">Default</Badge>}
                </div>
                {canManage && (
                  <div className="flex items-center gap-2">
                    {!method.is_default && (
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => void setDefaultPaymentMethod(method.id)}
                        isLoading={isSettingDefault}
                      >
                        Set default
                      </Button>
                    )}
                    <IconButton
                      icon={Trash2}
                      aria-label="Remove payment method"
                      variant="ghost"
                      size="sm"
                      onClick={() => {
                        setPendingRemoval(method);
                        removeConfirm.open();
                      }}
                    />
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </CardContent>

      <ConfirmDialog
        open={removeConfirm.isOpen}
        onOpenChange={removeConfirm.onOpenChange}
        title="Remove this payment method?"
        description="This card will no longer be available for future charges."
        confirmLabel="Remove"
        isConfirming={isDeleting}
        onConfirm={handleConfirmRemove}
      />
    </Card>
  );
}

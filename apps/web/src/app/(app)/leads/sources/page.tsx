"use client";

import { PermissionGuard } from "@/components/guards";
import { PageLayout } from "@/components/layout/page-layout";
import { BreadcrumbTrail } from "@/components/ui/breadcrumb";
import { PageHeader } from "@/components/ui/page-header";
import { LeadSourcesList } from "@/features/lead-sources/components/lead-sources-list";

export default function LeadSourcesPage(): React.ReactElement {
  return (
    <PageLayout>
      <BreadcrumbTrail items={[{ label: "Leads", href: "/leads" }, { label: "Sheet sources" }]} className="mb-4" />
      <PageHeader
        title="Sheet sources"
        description="Pull new leads from Google Sheets automatically, once a day at the time you choose."
      />
      <PermissionGuard permission="leads.import">
        <LeadSourcesList />
      </PermissionGuard>
    </PageLayout>
  );
}

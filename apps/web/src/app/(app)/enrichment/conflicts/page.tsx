import { PermissionGuard } from "@/components/guards";
import { PageLayout } from "@/components/layout/page-layout";
import { PageHeader } from "@/components/ui/page-header";
import { ConflictsTable } from "@/features/icp/components/conflicts-table";

export default function EnrichmentConflictsPage(): React.ReactElement {
  return (
    <PageLayout>
      <PageHeader
        title="Enrichment review"
        description="Research never overwrites what a person entered. When it disagrees, decide here which value to keep."
      />
      <PermissionGuard permission="enrichment.run">
        <ConflictsTable />
      </PermissionGuard>
    </PageLayout>
  );
}

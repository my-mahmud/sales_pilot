import { PermissionGuard } from "@/components/guards";
import { PageLayout } from "@/components/layout/page-layout";
import { PageHeader } from "@/components/ui/page-header";
import { DuplicatesReview } from "@/features/crm/components/duplicates-review";

export default function DuplicatesPage(): React.ReactElement {
  return (
    <PageLayout>
      <PageHeader title="Duplicates" description="Review contacts that may be the same person, merge them, or mark them as different people." />
      <PermissionGuard permission="duplicates.read">
        <DuplicatesReview />
      </PermissionGuard>
    </PageLayout>
  );
}

import { PermissionGuard } from "@/components/guards";
import { PageLayout } from "@/components/layout/page-layout";
import { PageHeader } from "@/components/ui/page-header";
import { SegmentsOverview } from "@/features/lists/components/segments-overview";

export default function SegmentsPage(): React.ReactElement {
  return (
    <PageLayout>
      <PageHeader
        title="Segments"
        description="Saved rules over your contact data. Who matches is worked out live, so a segment follows every change."
      />
      <PermissionGuard permission="segments.read">
        <SegmentsOverview />
      </PermissionGuard>
    </PageLayout>
  );
}

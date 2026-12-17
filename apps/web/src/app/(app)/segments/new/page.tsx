import { PermissionGuard } from "@/components/guards";
import { PageLayout } from "@/components/layout/page-layout";
import { BreadcrumbTrail } from "@/components/ui/breadcrumb";
import { SegmentEditor } from "@/features/lists/components/segment-editor";

export default function NewSegmentPage(): React.ReactElement {
  return (
    <PageLayout>
      <BreadcrumbTrail items={[{ label: "Segments", href: "/segments" }, { label: "New segment" }]} className="mb-4" />
      <PermissionGuard permission="segments.create">
        <SegmentEditor />
      </PermissionGuard>
    </PageLayout>
  );
}

import { PermissionGuard } from "@/components/guards";
import { PageLayout } from "@/components/layout/page-layout";
import { BreadcrumbTrail } from "@/components/ui/breadcrumb";
import { SegmentEditor } from "@/features/lists/components/segment-editor";

export default async function SegmentPage({ params }: { params: Promise<{ id: string }> }): Promise<React.ReactElement> {
  const { id } = await params;
  return (
    <PageLayout>
      <BreadcrumbTrail items={[{ label: "Segments", href: "/segments" }, { label: "Segment" }]} className="mb-4" />
      <PermissionGuard permission="segments.read">
        <SegmentEditor segmentId={id} />
      </PermissionGuard>
    </PageLayout>
  );
}

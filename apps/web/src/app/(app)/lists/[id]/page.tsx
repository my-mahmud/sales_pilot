import { PermissionGuard } from "@/components/guards";
import { PageLayout } from "@/components/layout/page-layout";
import { BreadcrumbTrail } from "@/components/ui/breadcrumb";
import { ListDetail } from "@/features/lists/components/list-detail";

export default async function ListDetailPage({ params }: { params: Promise<{ id: string }> }): Promise<React.ReactElement> {
  const { id } = await params;
  return (
    <PageLayout>
      <BreadcrumbTrail items={[{ label: "Lists", href: "/lists" }, { label: "List" }]} className="mb-4" />
      <PermissionGuard permission="lists.read">
        <ListDetail listId={id} />
      </PermissionGuard>
    </PageLayout>
  );
}

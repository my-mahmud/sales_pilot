import { PermissionGuard } from "@/components/guards";
import { PageLayout } from "@/components/layout/page-layout";
import { PageHeader } from "@/components/ui/page-header";
import { ListsOverview } from "@/features/lists/components/lists-overview";

export default function ListsPage(): React.ReactElement {
  return (
    <PageLayout>
      <PageHeader
        title="Lists"
        description="Hand-picked groups of contacts. A list only changes when someone adds or removes a contact."
      />
      <PermissionGuard permission="lists.read">
        <ListsOverview />
      </PermissionGuard>
    </PageLayout>
  );
}

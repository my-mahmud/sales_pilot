import { PermissionGuard } from "@/components/guards";
import { PageLayout } from "@/components/layout/page-layout";
import { BreadcrumbTrail } from "@/components/ui/breadcrumb";
import { ContactDetailContent } from "@/features/crm/components/contact-detail-content";

export default async function ContactDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}): Promise<React.ReactElement> {
  const { id } = await params;

  return (
    <PageLayout>
      <BreadcrumbTrail items={[{ label: "Contacts", href: "/contacts" }, { label: "Contact details" }]} className="mb-4" />
      <PermissionGuard permission="contacts.read">
        <ContactDetailContent contactId={id} />
      </PermissionGuard>
    </PageLayout>
  );
}

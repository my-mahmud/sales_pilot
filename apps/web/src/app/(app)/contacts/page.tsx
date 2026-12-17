"use client";

import { useState } from "react";
import { PermissionGuard } from "@/components/guards";
import { PageLayout } from "@/components/layout/page-layout";
import { Button } from "@/components/ui/button";
import { PageHeader } from "@/components/ui/page-header";
import { Plus } from "@/icons";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { ContactFormDrawer } from "@/features/contacts/components/contact-form-drawer";
import { ContactsTable } from "@/features/contacts/components/contacts-table";
import type { ContactResponse } from "@/features/contacts/types";

export default function ContactsPage(): React.ReactElement {
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [editingContact, setEditingContact] = useState<ContactResponse | undefined>(undefined);
  const { hasPermission } = usePermissions();

  function openDrawer(contact?: ContactResponse): void {
    setEditingContact(contact);
    setDrawerOpen(true);
  }

  return (
    <PageLayout>
      <PageHeader
        title="Contacts"
        description="The people you sell to. Leads you add, import or sync from a sheet create a contact here."
        actions={
          hasPermission("contacts.create") ? (
            <Button onClick={() => openDrawer()}>
              <Plus className="size-4" />
              Create contact
            </Button>
          ) : undefined
        }
      />

      <PermissionGuard permission="contacts.read">
        <ContactsTable onEditContact={openDrawer} onCreateContact={() => openDrawer()} />
      </PermissionGuard>

      <ContactFormDrawer open={drawerOpen} onOpenChange={setDrawerOpen} contact={editingContact} />
    </PageLayout>
  );
}

"use client";

import { format, formatDistanceToNow } from "date-fns";
import Link from "next/link";
import { useState } from "react";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorState } from "@/components/ui/error-state";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge } from "@/components/ui/status-badge";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Archive, ArchiveRestore, GitMerge, Linkedin, Mail, MapPin, Pencil, Phone } from "@/icons";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { ContactFormDrawer } from "@/features/contacts/components/contact-form-drawer";
import { useContact, useContactMutations } from "@/features/contacts/hooks/use-contacts";
import { CONTACT_LIFECYCLE_LABELS, CONTACT_SOURCE_LABELS } from "@/features/contacts/types";
import { EnrichmentCard } from "@/features/icp/components/enrichment-card";
import { IcpFitCard } from "@/features/icp/components/icp-fit-card";
import { SENIORITY_LABELS } from "@/features/icp/types";
import { EmailVerificationCard } from "@/features/verification/components/email-verification-card";
import { normalizeApiError } from "@/lib/api/errors";
import { getInitials } from "@/lib/utils";
import { useDuplicates } from "../hooks/use-crm";
import { ActivityTimeline } from "./activity-timeline";
import { ContactAuditPanel } from "./contact-audit-panel";
import { ContactListsPanel } from "./contact-lists-panel";
import { MergeDialog } from "./merge-dialog";
import { ContactCompaniesPanel } from "./relationship-panels";

const LIFECYCLE_TONE: Record<string, "neutral" | "success" | "warning" | "danger" | "info" | "primary"> = {
  new: "info",
  active: "primary",
  qualified: "success",
  disqualified: "danger",
  customer: "success",
};

function Field({ label, children }: { label: string; children: React.ReactNode }): React.ReactElement {
  return (
    <div>
      <dt className="text-caption text-muted-foreground">{label}</dt>
      <dd className="text-body-sm text-foreground">{children || "—"}</dd>
    </div>
  );
}

/** Contact detail (PRD section 10): identity, companies, verification, enrichment, ICP, lists, timeline, audit. */
export function ContactDetailContent({ contactId }: { contactId: string }): React.ReactElement {
  const { hasPermission } = usePermissions();
  const query = useContact(contactId);
  const { archive, restore } = useContactMutations();
  const [editing, setEditing] = useState(false);
  const canReviewDuplicates = hasPermission("duplicates.read");
  const duplicates = useDuplicates({ contact_id: contactId, page: 1, page_size: 5 }, canReviewDuplicates);
  const [mergeCandidateId, setMergeCandidateId] = useState<string | null>(null);

  if (query.isLoading) {
    return (
      <div className="flex flex-col gap-4">
        <Skeleton className="h-24 w-full" />
        <Skeleton className="h-96 w-full" />
      </div>
    );
  }
  if (query.isError || !query.data) {
    const error = normalizeApiError(query.error);
    return (
      <ErrorState
        title={error.status === 404 ? "Contact not found" : "Couldn't load contact"}
        description={
          error.status === 404
            ? "It may have been merged into another contact or deleted. Go back to Contacts and search for the person."
            : error.message
        }
        onRetry={error.status === 404 ? undefined : () => void query.refetch()}
      />
    );
  }

  const contact = query.data;
  const openDuplicates = duplicates.data?.items ?? [];

  return (
    <div className="flex flex-col gap-6">
      <Card>
        <CardContent className="flex flex-wrap items-start justify-between gap-4 pt-6">
          <div className="flex items-center gap-4">
            <Avatar size="xl" fallback={getInitials(contact.full_name || contact.email || "?")} />
            <div className="flex flex-col gap-1">
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-heading-4 font-semibold text-foreground">{contact.full_name || contact.email}</h1>
                <StatusBadge tone={LIFECYCLE_TONE[contact.lifecycle_status] ?? "neutral"}>
                  {CONTACT_LIFECYCLE_LABELS[contact.lifecycle_status] ?? contact.lifecycle_status}
                </StatusBadge>
                {contact.archived_at && <Badge variant="outline">Archived</Badge>}
              </div>
              <p className="text-body-sm text-muted-foreground">
                {[contact.job_title, contact.company?.name].filter(Boolean).join(" at ") || "No title or company"}
              </p>
              <p className="text-caption text-muted-foreground">
                {contact.last_activity_at
                  ? `Last activity ${formatDistanceToNow(new Date(contact.last_activity_at), { addSuffix: true })}`
                  : "No activity yet"}
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {hasPermission("contacts.update") && (
              <Button variant="outline" size="sm" onClick={() => setEditing(true)}>
                <Pencil className="size-4" />
                Edit
              </Button>
            )}
            {hasPermission("contacts.delete") && (
              <Button
                variant="outline"
                size="sm"
                isLoading={archive.isPending || restore.isPending}
                onClick={() => (contact.archived_at ? restore.mutate(contact.id) : archive.mutate(contact.id))}
              >
                {contact.archived_at ? <ArchiveRestore className="size-4" /> : <Archive className="size-4" />}
                {contact.archived_at ? "Restore" : "Archive"}
              </Button>
            )}
          </div>
        </CardContent>
        {openDuplicates.length > 0 && (
          <CardContent className="flex flex-wrap items-center justify-between gap-3 border-t border-border pt-4">
            <p className="text-body-sm text-foreground">
              <GitMerge className="mr-2 inline size-4 text-warning" />
              {openDuplicates.length === 1 ? "1 possible duplicate" : `${openDuplicates.length} possible duplicates`} of this contact.
            </p>
            <Button size="sm" variant="outline" onClick={() => setMergeCandidateId(openDuplicates[0].id)}>
              Review
            </Button>
          </CardContent>
        )}
      </Card>

      <Tabs defaultValue="overview">
        <TabsList>
          <TabsTrigger value="overview">Overview</TabsTrigger>
          <TabsTrigger value="companies">Companies</TabsTrigger>
          <TabsTrigger value="timeline">Timeline</TabsTrigger>
          <TabsTrigger value="lists">Lists &amp; segments</TabsTrigger>
          {hasPermission("contacts.update") && <TabsTrigger value="audit">Audit history</TabsTrigger>}
        </TabsList>

        <TabsContent value="overview">
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
            <div className="flex flex-col gap-6 lg:col-span-2">
              <Card>
                <CardHeader>
                  <CardTitle>Details</CardTitle>
                </CardHeader>
                <CardContent className="flex flex-col gap-4">
                  <div className="flex flex-col gap-2">
                    {contact.email && (
                      <a href={`mailto:${contact.email}`} className="flex items-center gap-2 text-body-sm text-foreground hover:underline">
                        <Mail className="size-4 text-muted-foreground" />
                        {contact.email}
                      </a>
                    )}
                    {contact.phone && (
                      <a href={`tel:${contact.phone}`} className="flex items-center gap-2 text-body-sm text-foreground hover:underline">
                        <Phone className="size-4 text-muted-foreground" />
                        {contact.phone}
                      </a>
                    )}
                    {contact.linkedin_url && (
                      <a href={contact.linkedin_url} target="_blank" rel="noreferrer" className="flex items-center gap-2 text-body-sm text-foreground hover:underline">
                        <Linkedin className="size-4 text-muted-foreground" />
                        LinkedIn
                      </a>
                    )}
                    {contact.country && (
                      <span className="flex items-center gap-2 text-body-sm text-foreground">
                        <MapPin className="size-4 text-muted-foreground" />
                        {contact.country}
                        {contact.timezone ? ` · ${contact.timezone}` : ""}
                      </span>
                    )}
                  </div>
                  <dl className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                    <Field label="Primary company">
                      {contact.company ? (
                        <Link href={`/companies/${contact.company.id}`} className="hover:underline">{contact.company.name}</Link>
                      ) : null}
                    </Field>
                    <Field label="Job title">{contact.job_title}</Field>
                    <Field label="Department">{contact.department}</Field>
                    <Field label="Seniority">{contact.seniority ? (SENIORITY_LABELS[contact.seniority] ?? contact.seniority) : null}</Field>
                    <Field label="Decision maker">{contact.is_decision_maker == null ? null : contact.is_decision_maker ? "Yes" : "No"}</Field>
                    <Field label="Owner">{contact.owner?.full_name ?? "Unassigned"}</Field>
                    <Field label="Source">{contact.source ? (CONTACT_SOURCE_LABELS[contact.source] ?? contact.source) : null}</Field>
                    <Field label="Linked leads">
                      {contact.lead_count > 0 && contact.email ? (
                        <Link href={`/leads?search=${encodeURIComponent(contact.email)}`} className="hover:underline">{contact.lead_count}</Link>
                      ) : (
                        contact.lead_count
                      )}
                    </Field>
                    <Field label="Created">{format(new Date(contact.created_at), "PP")}</Field>
                  </dl>
                </CardContent>
              </Card>
              <EnrichmentCard target="contact" id={contact.id} />
            </div>
            <div className="flex flex-col gap-6">
              <EmailVerificationCard target="contact" id={contact.id} email={contact.email} />
              <IcpFitCard target="contact" id={contact.id} />
            </div>
          </div>
        </TabsContent>

        <TabsContent value="companies">
          <Card>
            <CardContent className="pt-6">
              <ContactCompaniesPanel contactId={contact.id} />
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="timeline">
          <Card>
            <CardContent className="pt-6">
              <ActivityTimeline scope={{ kind: "contact", id: contact.id }} />
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="lists">
          <Card>
            <CardContent className="pt-6">
              <ContactListsPanel contactId={contact.id} />
            </CardContent>
          </Card>
        </TabsContent>

        {hasPermission("contacts.update") && (
          <TabsContent value="audit">
            <Card>
              <CardContent className="pt-6">
                <ContactAuditPanel contactId={contact.id} />
              </CardContent>
            </Card>
          </TabsContent>
        )}
      </Tabs>

      <ContactFormDrawer open={editing} onOpenChange={setEditing} contact={contact} />
      <MergeDialog
        candidateId={mergeCandidateId}
        candidate={openDuplicates.find((d) => d.id === mergeCandidateId) ?? null}
        onOpenChange={(open) => {
          if (!open) setMergeCandidateId(null);
        }}
      />
    </div>
  );
}

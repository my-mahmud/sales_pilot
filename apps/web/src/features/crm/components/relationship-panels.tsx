"use client";

import { format } from "date-fns";
import Link from "next/link";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenuItem } from "@/components/ui/dropdown-menu";
import { EmptyState } from "@/components/ui/empty-state";
import { ErrorState } from "@/components/ui/error-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { SearchInput } from "@/components/ui/search-input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { DataTableRowActions } from "@/components/data-table";
import { Building2, Link2, Plus, Star, Users } from "@/icons";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { useCompanies } from "@/features/companies/hooks/use-companies";
import { useContacts } from "@/features/contacts/hooks/use-contacts";
import { VerificationBadge } from "@/features/verification/components/verification-badge";
import { useDebouncedValue } from "@/hooks/use-debounced-value";
import { normalizeApiError } from "@/lib/api/errors";
import { useCompanyContacts, useContactCompanies, useRelationshipMutations } from "../hooks/use-crm";
import { RELATIONSHIP_TYPE_LABELS, type Relationship, type RelationshipType } from "../types";

function dateRange(rel: Relationship): string {
  const start = rel.started_at ? format(new Date(rel.started_at), "MMM yyyy") : "—";
  const end = rel.ended_at ? format(new Date(rel.ended_at), "MMM yyyy") : "now";
  return `${start} – ${end}`;
}

function RelationshipActions({ rel }: { rel: Relationship }): React.ReactElement | null {
  const { hasPermission } = usePermissions();
  const { update, end } = useRelationshipMutations();
  if (!hasPermission("contacts.update") || !rel.is_current) return null;
  return (
    <DataTableRowActions>
      {!rel.is_primary && (
        <DropdownMenuItem onSelect={() => update.mutate({ id: rel.id, payload: { is_primary: true } })}>
          <Star className="size-4" />
          Make primary
        </DropdownMenuItem>
      )}
      <DropdownMenuItem onSelect={() => end.mutate(rel.id)}>
        <Link2 className="size-4" />
        End relationship
      </DropdownMenuItem>
    </DataTableRowActions>
  );
}

// ─── Contact page: companies ────────────────────────────────────────────────

export function ContactCompaniesPanel({ contactId }: { contactId: string }): React.ReactElement {
  const { hasPermission } = usePermissions();
  const query = useContactCompanies(contactId);
  const [adding, setAdding] = useState(false);
  const rels = query.data ?? [];
  const current = rels.filter((r) => r.is_current);
  const past = rels.filter((r) => !r.is_current);

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between gap-2">
        <p className="text-body-sm text-muted-foreground">
          A contact can work with several companies. The primary one is shown in lists and used for ICP scoring.
        </p>
        {hasPermission("contacts.update") && (
          <Button size="sm" variant="outline" onClick={() => setAdding(true)}>
            <Plus className="size-4" />
            Link company
          </Button>
        )}
      </div>
      {query.isLoading ? (
        <Skeleton className="h-24 w-full" />
      ) : query.isError ? (
        <ErrorState title="Couldn't load companies" description={normalizeApiError(query.error).message} onRetry={() => void query.refetch()} />
      ) : rels.length === 0 ? (
        <EmptyState
          icon={Building2}
          title="No company"
          description="This contact isn't linked to a company. That's fine for individual (B2C) contacts."
        />
      ) : (
        <ul className="flex flex-col divide-y divide-border">
          {[...current, ...past].map((rel) => (
            <li key={rel.id} className="flex items-center justify-between gap-3 py-3">
              <div className="flex min-w-0 flex-col">
                <div className="flex items-center gap-2">
                  {rel.company ? (
                    <Link href={`/companies/${rel.company.id}`} className="truncate text-body-sm font-medium text-foreground hover:underline">
                      {rel.company.name}
                    </Link>
                  ) : (
                    <span className="text-body-sm text-muted-foreground">Deleted company</span>
                  )}
                  {rel.is_primary && <Badge variant="soft">Primary</Badge>}
                  {!rel.is_current && <Badge variant="outline">Past</Badge>}
                </div>
                <span className="text-caption text-muted-foreground">
                  {RELATIONSHIP_TYPE_LABELS[rel.relationship_type] ?? rel.relationship_type}
                  {rel.title ? ` · ${rel.title}` : ""} · {dateRange(rel)}
                </span>
              </div>
              <RelationshipActions rel={rel} />
            </li>
          ))}
        </ul>
      )}
      <LinkDialog open={adding} onOpenChange={setAdding} mode="company" targetId={contactId} hasPrimary={current.some((r) => r.is_primary)} />
    </div>
  );
}

// ─── Company page: contacts ─────────────────────────────────────────────────

export function CompanyContactsPanel({ companyId }: { companyId: string }): React.ReactElement {
  const { hasPermission } = usePermissions();
  const [search, setSearch] = useState("");
  const debounced = useDebouncedValue(search, 350);
  const [includeEnded, setIncludeEnded] = useState(false);
  const [page, setPage] = useState(1);
  const [adding, setAdding] = useState(false);
  const query = useCompanyContacts(companyId, { search: debounced || undefined, include_ended: includeEnded, page, page_size: 25 });
  const rows = query.data?.items ?? [];
  const total = query.data?.total ?? 0;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-3">
          <SearchInput
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
            placeholder="Search contacts..."
            className="w-64"
          />
          <label className="flex items-center gap-2 text-body-sm text-muted-foreground">
            <Switch checked={includeEnded} onCheckedChange={(v) => { setIncludeEnded(v); setPage(1); }} />
            Show past contacts
          </label>
        </div>
        {hasPermission("contacts.update") && (
          <Button size="sm" variant="outline" onClick={() => setAdding(true)}>
            <Plus className="size-4" />
            Link contact
          </Button>
        )}
      </div>
      {query.isLoading ? (
        <Skeleton className="h-32 w-full" />
      ) : query.isError ? (
        <ErrorState title="Couldn't load contacts" description={normalizeApiError(query.error).message} onRetry={() => void query.refetch()} />
      ) : rows.length === 0 ? (
        <EmptyState
          icon={Users}
          title={debounced ? "No contacts match" : "No contacts yet"}
          description={debounced ? "Try a different search." : "Link the people who work here to see them on this page."}
        />
      ) : (
        <ul className="flex flex-col divide-y divide-border">
          {rows.map((rel) => (
            <li key={rel.id} className="flex items-center justify-between gap-3 py-3">
              <div className="flex min-w-0 flex-col">
                <div className="flex items-center gap-2">
                  {rel.contact && (
                    <Link href={`/contacts/${rel.contact.id}`} className="truncate text-body-sm font-medium text-foreground hover:underline">
                      {rel.contact.full_name || rel.contact.email}
                    </Link>
                  )}
                  {rel.is_primary && <Badge variant="soft">Primary company</Badge>}
                  {!rel.is_current && <Badge variant="outline">Past</Badge>}
                  {rel.contact?.archived_at && <Badge variant="outline">Archived</Badge>}
                </div>
                <span className="text-caption text-muted-foreground">
                  {rel.title || rel.contact?.job_title || RELATIONSHIP_TYPE_LABELS[rel.relationship_type]}
                  {rel.contact?.email ? ` · ${rel.contact.email}` : ""} · {dateRange(rel)}
                </span>
              </div>
              <div className="flex items-center gap-2">
                {rel.contact?.email && <VerificationBadge status={rel.contact.email_verification_status} />}
                <RelationshipActions rel={rel} />
              </div>
            </li>
          ))}
        </ul>
      )}
      {total > 25 && (
        <div className="flex items-center justify-end gap-2">
          <span className="text-caption text-muted-foreground">{total} contacts</span>
          <Button size="sm" variant="outline" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</Button>
          <Button size="sm" variant="outline" disabled={page * 25 >= total} onClick={() => setPage(page + 1)}>Next</Button>
        </div>
      )}
      <LinkDialog open={adding} onOpenChange={setAdding} mode="contact" targetId={companyId} hasPrimary={false} />
    </div>
  );
}

// ─── Link dialog ────────────────────────────────────────────────────────────

function LinkDialog({
  open,
  onOpenChange,
  mode,
  targetId,
  hasPrimary,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** "company": pick a company for contact `targetId`; "contact": pick a contact for company `targetId`. */
  mode: "company" | "contact";
  targetId: string;
  hasPrimary: boolean;
}): React.ReactElement {
  const [search, setSearch] = useState("");
  const debounced = useDebouncedValue(search, 300);
  const [picked, setPicked] = useState<{ id: string; label: string } | null>(null);
  const [type, setType] = useState<RelationshipType>("employee");
  const [title, setTitle] = useState("");
  const [primary, setPrimary] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const { linkCompany, linkContact } = useRelationshipMutations();
  const companies = useCompanies({ search: debounced || undefined, page: 1, page_size: 8 });
  const contacts = useContacts({ search: debounced || undefined, page: 1, page_size: 8 });
  const options =
    mode === "company"
      ? companies.companies.map((c) => ({ id: c.id, label: c.name, hint: c.domain ?? c.industry ?? "" }))
      : contacts.contacts.map((c) => ({ id: c.id, label: c.full_name || c.email || "Unnamed", hint: c.email ?? c.job_title ?? "" }));

  function close(next: boolean): void {
    onOpenChange(next);
    if (!next) {
      setSearch("");
      setPicked(null);
      setTitle("");
      setError(null);
    }
  }

  async function save(): Promise<void> {
    if (!picked) return;
    setError(null);
    const payload = {
      relationship_type: type,
      title: title || undefined,
      is_primary: mode === "company" ? (hasPrimary ? primary : true) : primary,
    };
    try {
      if (mode === "company") await linkCompany.mutateAsync({ contactId: targetId, payload: { ...payload, company_id: picked.id } });
      else await linkContact.mutateAsync({ companyId: targetId, payload: { ...payload, contact_id: picked.id } });
      close(false);
    } catch (err) {
      setError(normalizeApiError(err).message);
    }
  }

  return (
    <Dialog open={open} onOpenChange={close}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>{mode === "company" ? "Link a company" : "Link a contact"}</DialogTitle>
          <DialogDescription>
            {mode === "company"
              ? "Pick the company this person works with."
              : "Pick a person who works with this company. They keep any other companies they're linked to."}
          </DialogDescription>
        </DialogHeader>
        <div className="flex flex-col gap-3">
          {picked ? (
            <div className="flex items-center justify-between rounded-md border border-border p-8">
              <span className="text-body-sm font-medium text-foreground">{picked.label}</span>
              <Button variant="ghost" size="sm" onClick={() => setPicked(null)}>Change</Button>
            </div>
          ) : (
            <>
              <SearchInput
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder={mode === "company" ? "Search companies..." : "Search contacts..."}
                autoFocus
              />
              <ul className="flex max-h-64 flex-col overflow-auto rounded-md border border-border">
                {options.length === 0 ? (
                  <li className="p-12 text-body-sm text-muted-foreground">Nothing found. Try another search.</li>
                ) : (
                  options.map((o) => (
                    <li key={o.id}>
                      <button
                        type="button"
                        className="flex w-full flex-col items-start px-12 py-8 text-left hover:bg-muted"
                        onClick={() => setPicked({ id: o.id, label: o.label })}
                      >
                        <span className="text-body-sm text-foreground">{o.label}</span>
                        {o.hint && <span className="text-caption text-muted-foreground">{o.hint}</span>}
                      </button>
                    </li>
                  ))
                )}
              </ul>
            </>
          )}
          <div className="grid grid-cols-2 gap-3">
            <div className="flex flex-col gap-1">
              <Label>Relationship</Label>
              <Select value={type} onValueChange={(v) => setType(v as RelationshipType)}>
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {Object.entries(RELATIONSHIP_TYPE_LABELS).map(([value, label]) => (
                    <SelectItem key={value} value={value}>{label}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="flex flex-col gap-1">
              <Label htmlFor="rel-title">Title there</Label>
              <Input id="rel-title" value={title} onChange={(e) => setTitle(e.target.value)} placeholder="e.g. VP Sales" />
            </div>
          </div>
          {(mode === "contact" || hasPrimary) && (
            <label className="flex items-center gap-2 text-body-sm text-foreground">
              <Switch checked={primary} onCheckedChange={setPrimary} />
              Make this the primary company
            </label>
          )}
          {error && <p className="text-body-sm text-danger">{error}</p>}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => close(false)}>Cancel</Button>
          <Button onClick={() => void save()} disabled={!picked} isLoading={linkCompany.isPending || linkContact.isPending}>
            Link
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

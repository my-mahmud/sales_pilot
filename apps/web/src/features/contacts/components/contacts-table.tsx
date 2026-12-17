"use client";

import { flexRender, getCoreRowModel, useReactTable, type ColumnDef, type SortingState } from "@tanstack/react-table";
import { formatDistanceToNow } from "date-fns";
import Link from "next/link";
import { useMemo, useState } from "react";
import { DataTableColumnHeader, DataTableRowActions, DataTableToolbar } from "@/components/data-table";
import { Avatar } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { DropdownMenuItem } from "@/components/ui/dropdown-menu";
import { EmptyState } from "@/components/ui/empty-state";
import { MultiSelect, type MultiSelectOption } from "@/components/ui/multi-select";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge } from "@/components/ui/status-badge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Archive, ArchiveRestore, Download, ListPlus, MailCheck, Pencil, Target, Users, X } from "@/icons";
import { toast } from "sonner";
import { crmService } from "@/features/crm/services/crm.service";
import { AddToListDialog } from "@/features/lists/components/add-to-list-dialog";
import { normalizeApiError } from "@/lib/api/errors";
import { CompaniesTablePagination } from "@/features/companies/components/companies-table-pagination";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { VerificationBadge } from "@/features/verification/components/verification-badge";
import { EnrichDialog } from "@/features/icp/components/enrich-dialog";
import { IcpBadge } from "@/features/icp/components/icp-badge";
import { SENIORITY_LABELS } from "@/features/icp/types";
import { VerifyEmailDialog } from "@/features/verification/components/verify-email-dialog";
import { STATUS_LABELS } from "@/features/verification/types";
import { useDebouncedValue } from "@/hooks/use-debounced-value";
import { getInitials } from "@/lib/utils";
import { useContactMutations, useContacts } from "../hooks/use-contacts";
import {
  CONTACT_LIFECYCLE_CHOICES,
  CONTACT_LIFECYCLE_LABELS,
  CONTACT_SOURCE_LABELS,
  type ContactResponse,
  type ContactSortField,
  type ContactsQuery,
} from "../types";

const LIFECYCLE_TONE: Record<string, "neutral" | "success" | "warning" | "danger" | "info" | "primary"> = {
  new: "info",
  active: "primary",
  qualified: "success",
  disqualified: "danger",
  customer: "success",
};

const LIFECYCLE_OPTIONS: MultiSelectOption[] = CONTACT_LIFECYCLE_CHOICES.map((status) => ({
  value: status,
  label: CONTACT_LIFECYCLE_LABELS[status],
}));

const SOURCE_OPTIONS: MultiSelectOption[] = Object.entries(CONTACT_SOURCE_LABELS).map(([value, label]) => ({
  value,
  label,
}));

const VERIFICATION_OPTIONS: MultiSelectOption[] = (
  ["valid", "invalid", "risky", "catch_all", "unknown", "error", "unverified"] as const
).map((status) => ({ value: status, label: STATUS_LABELS[status] }));

const SORTABLE: ContactSortField[] = [
  "created_at",
  "updated_at",
  "first_name",
  "last_name",
  "email",
  "lifecycle_status",
  "icp_score",
  "last_activity_at",
];

const COMPANY_OPTIONS: MultiSelectOption[] = [
  { value: "yes", label: "Has a company" },
  { value: "no", label: "No company" },
];

const BAND_OPTIONS: MultiSelectOption[] = [
  { value: "A", label: "Band A" },
  { value: "B", label: "Band B" },
  { value: "C", label: "Band C" },
  { value: "D", label: "Band D" },
  { value: "none", label: "Not scored" },
];

const SENIORITY_OPTIONS: MultiSelectOption[] = [
  ...Object.entries(SENIORITY_LABELS).map(([value, label]) => ({ value, label })),
  { value: "unknown", label: "Unknown" },
];

export interface ContactsTableProps {
  onEditContact: (contact: ContactResponse) => void;
  onCreateContact: () => void;
  /** Only members of this list (list detail page). */
  listId?: string;
  /** Shown as a row action when set (list detail page). */
  onRemoveFromList?: (contact: ContactResponse) => void;
}

export function ContactsTable({ onEditContact, onCreateContact, listId, onRemoveFromList }: ContactsTableProps): React.ReactElement {
  const [search, setSearch] = useState("");
  const debouncedSearch = useDebouncedValue(search, 350);
  const [lifecycleFilter, setLifecycleFilter] = useState<string[]>([]);
  const [sourceFilter, setSourceFilter] = useState<string[]>([]);
  const [verificationFilter, setVerificationFilter] = useState<string[]>([]);
  const [verifyContactIds, setVerifyContactIds] = useState<string[] | null>(null);
  const [bandFilter, setBandFilter] = useState<string[]>([]);
  const [seniorityFilter, setSeniorityFilter] = useState<string[]>([]);
  const [enrich, setEnrich] = useState<{ ids: string[]; mode: "enrich" | "score" } | null>(null);
  const [showArchived, setShowArchived] = useState(false);
  const [companyFilter, setCompanyFilter] = useState<string[]>([]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [addToList, setAddToList] = useState<string[] | null>(null);
  const [exporting, setExporting] = useState(false);
  const [sorting, setSorting] = useState<SortingState>([{ id: "created_at", desc: true }]);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);

  const { hasPermission } = usePermissions();
  const canUpdate = hasPermission("contacts.update");
  const canArchive = hasPermission("contacts.delete");
  const canVerify = hasPermission("verification.run");
  const canBulkVerify = hasPermission("verification.bulk");
  const canEnrich = hasPermission("enrichment.run");
  const canBulkEnrich = hasPermission("enrichment.bulk");
  const canExport = hasPermission("contacts.export");
  const canManageLists = hasPermission("lists.update");
  const { archive, restore } = useContactMutations();

  const sortId = sorting[0]?.id as ContactSortField | undefined;
  const query: ContactsQuery = useMemo(
    () => ({
      search: debouncedSearch || undefined,
      lifecycle_status: lifecycleFilter.length ? lifecycleFilter : undefined,
      source: sourceFilter.length ? sourceFilter : undefined,
      verification_status: verificationFilter.length ? verificationFilter : undefined,
      icp_band: bandFilter.length ? bandFilter : undefined,
      seniority: seniorityFilter.length ? seniorityFilter : undefined,
      archived: showArchived || undefined,
      has_company: companyFilter.length === 1 ? companyFilter[0] === "yes" : undefined,
      list_id: listId,
      sort_by: sortId && SORTABLE.includes(sortId) ? sortId : "created_at",
      sort_desc: sorting[0]?.desc ?? true,
      page,
      page_size: pageSize,
    }),
    [
      debouncedSearch,
      lifecycleFilter,
      sourceFilter,
      verificationFilter,
      bandFilter,
      seniorityFilter,
      showArchived,
      companyFilter,
      listId,
      sortId,
      sorting,
      page,
      pageSize,
    ],
  );

  const { contacts, meta, isLoading } = useContacts(query);
  const pageIds = contacts.map((contact) => contact.id);
  const allOnPageSelected = pageIds.length > 0 && pageIds.every((id) => selected.has(id));
  const someOnPageSelected = pageIds.some((id) => selected.has(id));
  const toggle = (id: string, on: boolean): void =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });

  async function exportCsv(ids?: string[]): Promise<void> {
    setExporting(true);
    try {
      const filters: Record<string, unknown> = { ...query };
      delete filters.page;
      delete filters.page_size;
      const blob = await crmService.exportContacts(ids ? { ids } : filters);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `contacts-${new Date().toISOString().slice(0, 10)}.csv`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (error) {
      toast.error(normalizeApiError(error).message);
    } finally {
      setExporting(false);
    }
  }

  const columns = useMemo<ColumnDef<ContactResponse>[]>(
    () => [
      {
        id: "select",
        enableSorting: false,
        enableHiding: false,
        header: () => (
          <Checkbox
            aria-label="Select all on this page"
            checked={allOnPageSelected}
            indeterminate={!allOnPageSelected && someOnPageSelected}
            onCheckedChange={(value) => pageIds.forEach((id) => toggle(id, value === true))}
          />
        ),
        cell: ({ row }) => (
          <Checkbox
            aria-label={`Select ${row.original.full_name || row.original.email || "contact"}`}
            checked={selected.has(row.original.id)}
            onCheckedChange={(value) => toggle(row.original.id, value === true)}
          />
        ),
      },
      {
        id: "first_name",
        header: ({ column }) => <DataTableColumnHeader column={column} title="Name" />,
        cell: ({ row }) => {
          const contact = row.original;
          return (
            <div className="flex items-center gap-3">
              <Avatar size="sm" fallback={getInitials(contact.full_name || contact.email || "?")} />
              <div className="flex min-w-0 flex-col">
                <Link
                  href={`/contacts/${contact.id}`}
                  className="truncate text-body-sm font-medium text-foreground hover:underline"
                >
                  {contact.full_name || contact.email || "—"}
                </Link>
                {contact.job_title && (
                  <span className="truncate text-caption text-muted-foreground">{contact.job_title}</span>
                )}
              </div>
            </div>
          );
        },
      },
      {
        id: "email",
        header: ({ column }) => <DataTableColumnHeader column={column} title="Email" />,
        cell: ({ row }) => (
          <div className="flex min-w-0 flex-col">
            <span className="truncate text-body-sm text-foreground">{row.original.email || "—"}</span>
            {row.original.phone && (
              <span className="truncate text-caption text-muted-foreground">{row.original.phone}</span>
            )}
          </div>
        ),
      },
      {
        id: "email_verification",
        header: "Email check",
        enableSorting: false,
        cell: ({ row }) =>
          row.original.email ? (
            <VerificationBadge
              status={row.original.email_verification_status}
              verifiedAt={row.original.email_verified_at}
              verifiedBy={row.original.email_verified_by}
            />
          ) : (
            <span className="text-caption text-muted-foreground">No email</span>
          ),
      },
      {
        id: "icp_score",
        header: ({ column }) => <DataTableColumnHeader column={column} title="ICP" />,
        cell: ({ row }) => <IcpBadge score={row.original.icp_score} band={row.original.icp_band} />,
      },
      {
        id: "company",
        header: "Company",
        enableSorting: false,
        cell: ({ row }) =>
          row.original.company ? (
            <Link
              href={`/companies/${row.original.company.id}`}
              className="text-body-sm text-foreground hover:underline"
            >
              {row.original.company.name}
            </Link>
          ) : (
            <span className="text-body-sm text-muted-foreground">—</span>
          ),
      },
      {
        id: "lifecycle_status",
        header: ({ column }) => <DataTableColumnHeader column={column} title="Lifecycle" />,
        cell: ({ row }) => (
          <StatusBadge tone={LIFECYCLE_TONE[row.original.lifecycle_status] ?? "neutral"}>
            {CONTACT_LIFECYCLE_LABELS[row.original.lifecycle_status] ?? row.original.lifecycle_status}
          </StatusBadge>
        ),
      },
      {
        id: "lead_count",
        header: "Leads",
        enableSorting: false,
        cell: ({ row }) => <span className="text-body-sm text-foreground">{row.original.lead_count}</span>,
      },
      {
        id: "source",
        header: "Source",
        enableSorting: false,
        cell: ({ row }) => (
          <span className="text-body-sm text-muted-foreground">
            {row.original.source ? (CONTACT_SOURCE_LABELS[row.original.source] ?? row.original.source) : "—"}
          </span>
        ),
      },
      {
        id: "owner",
        header: "Owner",
        enableSorting: false,
        cell: ({ row }) =>
          row.original.owner ? (
            <span className="truncate text-body-sm text-foreground">{row.original.owner.full_name}</span>
          ) : (
            <span className="text-body-sm text-muted-foreground">Unassigned</span>
          ),
      },
      {
        id: "last_activity_at",
        header: ({ column }) => <DataTableColumnHeader column={column} title="Last activity" />,
        cell: ({ row }) => (
          <span className="text-body-sm text-muted-foreground">
            {row.original.last_activity_at
              ? formatDistanceToNow(new Date(row.original.last_activity_at), { addSuffix: true })
              : "—"}
          </span>
        ),
      },
      {
        id: "created_at",
        header: ({ column }) => <DataTableColumnHeader column={column} title="Created" />,
        cell: ({ row }) => (
          <span className="text-body-sm text-muted-foreground">
            {formatDistanceToNow(new Date(row.original.created_at), { addSuffix: true })}
          </span>
        ),
      },
      {
        id: "actions",
        header: "",
        enableSorting: false,
        enableHiding: false,
        cell: ({ row }) => {
          const contact = row.original;
          const canVerifyRow = canVerify && Boolean(contact.email);
          if (!canUpdate && !canArchive && !canVerifyRow && !canEnrich && !onRemoveFromList) return null;
          return (
            <DataTableRowActions>
              {canUpdate && (
                <DropdownMenuItem onSelect={() => onEditContact(contact)}>
                  <Pencil className="size-4" />
                  Edit
                </DropdownMenuItem>
              )}
              {canEnrich && (
                <DropdownMenuItem onSelect={() => setEnrich({ ids: [contact.id], mode: "enrich" })}>
                  <Target className="size-4" />
                  Enrich & score
                </DropdownMenuItem>
              )}
              {canVerifyRow && (
                <DropdownMenuItem onSelect={() => setVerifyContactIds([contact.id])}>
                  <MailCheck className="size-4" />
                  Verify email
                </DropdownMenuItem>
              )}
              {onRemoveFromList && (
                <DropdownMenuItem onSelect={() => onRemoveFromList(contact)}>
                  <X className="size-4" />
                  Remove from list
                </DropdownMenuItem>
              )}
              {canArchive && (
                <DropdownMenuItem
                  onSelect={() => (contact.archived_at ? restore.mutate(contact.id) : archive.mutate(contact.id))}
                >
                  {contact.archived_at ? <ArchiveRestore className="size-4" /> : <Archive className="size-4" />}
                  {contact.archived_at ? "Restore" : "Archive"}
                </DropdownMenuItem>
              )}
            </DataTableRowActions>
          );
        },
      },
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps -- toggle/pageIds derive from `selected` and `contacts`
    [archive, restore, canUpdate, canArchive, canVerify, canEnrich, onEditContact, onRemoveFromList, selected, contacts],
  );

  const table = useReactTable({
    data: contacts,
    columns,
    state: { sorting },
    manualPagination: true,
    manualSorting: true,
    manualFiltering: true,
    pageCount: Math.max(Math.ceil(meta.total / meta.page_size), 1),
    getRowId: (row) => row.id,
    onSortingChange: (updater) => {
      setSorting(updater);
      setPage(1);
    },
    getCoreRowModel: getCoreRowModel(),
  });

  const visibleColumnCount = table.getVisibleFlatColumns().length;
  const isFiltered = Boolean(
    debouncedSearch ||
      lifecycleFilter.length ||
      sourceFilter.length ||
      verificationFilter.length ||
      bandFilter.length ||
      seniorityFilter.length ||
      companyFilter.length ||
      showArchived,
  );
  const pageContactIdsWithEmail = contacts.filter((contact) => contact.email).map((contact) => contact.id);

  return (
    <div className="flex flex-col rounded-lg border border-border bg-card">
      <DataTableToolbar
        table={table}
        searchValue={search}
        onSearchChange={(value) => {
          setSearch(value);
          setPage(1);
        }}
        searchPlaceholder="Search name, email, phone, title, company..."
        filters={
          <>
            <MultiSelect
              options={LIFECYCLE_OPTIONS}
              values={lifecycleFilter}
              onValuesChange={(values) => {
                setLifecycleFilter(values);
                setPage(1);
              }}
              placeholder="Lifecycle"
              className="w-40"
            />
            <MultiSelect
              options={SOURCE_OPTIONS}
              values={sourceFilter}
              onValuesChange={(values) => {
                setSourceFilter(values);
                setPage(1);
              }}
              placeholder="Source"
              className="w-40"
            />
            <MultiSelect
              options={VERIFICATION_OPTIONS}
              values={verificationFilter}
              onValuesChange={(values) => {
                setVerificationFilter(values);
                setPage(1);
              }}
              placeholder="Email check"
              className="w-40"
            />
            <MultiSelect
              options={BAND_OPTIONS}
              values={bandFilter}
              onValuesChange={(values) => {
                setBandFilter(values);
                setPage(1);
              }}
              placeholder="ICP band"
              className="w-36"
            />
            <MultiSelect
              options={SENIORITY_OPTIONS}
              values={seniorityFilter}
              onValuesChange={(values) => {
                setSeniorityFilter(values);
                setPage(1);
              }}
              placeholder="Seniority"
              className="w-36"
            />
            <MultiSelect
              options={COMPANY_OPTIONS}
              values={companyFilter}
              onValuesChange={(values) => {
                setCompanyFilter(values);
                setPage(1);
              }}
              placeholder="Company"
              className="w-36"
            />
            {canExport && (
              <Button type="button" variant="outline" size="sm" isLoading={exporting} onClick={() => void exportCsv()}>
                <Download className="size-4" />
                Export
              </Button>
            )}
            {canBulkEnrich && contacts.length > 1 && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setEnrich({ ids: contacts.map((contact) => contact.id), mode: "enrich" })}
              >
                <Target className="size-4" />
                Enrich this page
              </Button>
            )}
            {canBulkVerify && pageContactIdsWithEmail.length > 0 && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setVerifyContactIds(pageContactIdsWithEmail)}
              >
                <MailCheck className="size-4" />
                Verify this page
              </Button>
            )}
            <Button
              type="button"
              variant={showArchived ? "soft" : "outline"}
              size="sm"
              onClick={() => {
                setShowArchived((value) => !value);
                setPage(1);
              }}
            >
              <Archive className="size-4" />
              Archived
            </Button>
          </>
        }
      />
      {selected.size > 0 && (
        <div className="flex flex-wrap items-center gap-2 border-b border-border bg-muted/50 px-4 py-2">
          <span className="text-body-sm font-medium text-foreground">{selected.size} selected</span>
          {canManageLists && (
            <Button size="sm" variant="outline" onClick={() => setAddToList([...selected])}>
              <ListPlus className="size-4" />
              Add to list
            </Button>
          )}
          {canBulkVerify && (
            <Button size="sm" variant="outline" onClick={() => setVerifyContactIds([...selected])}>
              <MailCheck className="size-4" />
              Verify
            </Button>
          )}
          {canBulkEnrich && (
            <Button size="sm" variant="outline" onClick={() => setEnrich({ ids: [...selected], mode: "enrich" })}>
              <Target className="size-4" />
              Enrich
            </Button>
          )}
          {canExport && (
            <Button size="sm" variant="outline" isLoading={exporting} onClick={() => void exportCsv([...selected])}>
              <Download className="size-4" />
              Export
            </Button>
          )}
          <Button size="sm" variant="ghost" onClick={() => setSelected(new Set())}>
            <X className="size-4" />
            Clear
          </Button>
        </div>
      )}
      <div className="max-h-[36rem] overflow-auto">
        <Table>
          <TableHeader>
            {table.getHeaderGroups().map((headerGroup) => (
              <TableRow key={headerGroup.id}>
                {headerGroup.headers.map((header) => (
                  <TableHead key={header.id}>
                    {header.isPlaceholder ? null : flexRender(header.column.columnDef.header, header.getContext())}
                  </TableHead>
                ))}
              </TableRow>
            ))}
          </TableHeader>
          <TableBody>
            {isLoading ? (
              Array.from({ length: 8 }).map((_, rowIndex) => (
                <TableRow key={rowIndex}>
                  {Array.from({ length: visibleColumnCount }).map((__, cellIndex) => (
                    <TableCell key={cellIndex}>
                      <Skeleton className="h-4 w-full max-w-32" />
                    </TableCell>
                  ))}
                </TableRow>
              ))
            ) : table.getRowModel().rows.length > 0 ? (
              table.getRowModel().rows.map((row) => (
                <TableRow key={row.id}>
                  {row.getVisibleCells().map((cell) => (
                    <TableCell key={cell.id}>{flexRender(cell.column.columnDef.cell, cell.getContext())}</TableCell>
                  ))}
                </TableRow>
              ))
            ) : (
              <TableRow>
                <TableCell colSpan={visibleColumnCount} className="h-64">
                  <EmptyState
                    icon={Users}
                    title={isFiltered ? "No contacts match" : listId ? "This list is empty" : "No contacts yet"}
                    description={
                      isFiltered
                        ? "Try a different search or clear the filters."
                        : listId
                          ? "Select contacts on the Contacts page and choose Add to list, or add a whole segment."
                          : "Contacts are created when you add leads, import a CSV or sync a sheet. You can also add one by hand."
                    }
                    action={
                      !isFiltered && !listId && hasPermission("contacts.create") ? (
                        <Button size="sm" onClick={onCreateContact}>
                          Create contact
                        </Button>
                      ) : undefined
                    }
                  />
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>
      <EnrichDialog
        open={enrich !== null}
        onOpenChange={(open) => {
          if (!open) setEnrich(null);
        }}
        target="contact"
        ids={enrich?.ids ?? []}
        initialMode={enrich?.mode ?? "enrich"}
      />
      <VerifyEmailDialog
        open={verifyContactIds !== null}
        onOpenChange={(open) => {
          if (!open) setVerifyContactIds(null);
        }}
        target="contact"
        ids={verifyContactIds ?? []}
      />
      <AddToListDialog
        contactIds={addToList ?? []}
        open={addToList !== null}
        onOpenChange={(open) => {
          if (!open) setAddToList(null);
        }}
        onAdded={() => setSelected(new Set())}
      />
      <CompaniesTablePagination
        meta={meta}
        selectedCount={selected.size}
        onPageChange={setPage}
        onPageSizeChange={(size) => {
          setPageSize(size);
          setPage(1);
        }}
      />
    </div>
  );
}

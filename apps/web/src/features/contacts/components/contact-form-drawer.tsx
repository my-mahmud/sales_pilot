"use client";

import { useEffect, useMemo, useState } from "react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Combobox } from "@/components/ui/combobox";
import {
  Drawer,
  DrawerContent,
  DrawerDescription,
  DrawerFooter,
  DrawerHeader,
  DrawerTitle,
} from "@/components/ui/drawer";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { AlertTriangle } from "@/icons";
import { normalizeApiError } from "@/lib/api/errors";
import { useCompanies } from "@/features/companies/hooks/use-companies";
import { useOrganizationMembers } from "@/features/organizations/hooks/use-organization-members";
import { useContactMutations } from "../hooks/use-contacts";
import {
  CONTACT_LIFECYCLE_CHOICES,
  CONTACT_LIFECYCLE_LABELS,
  type ContactLifecycleStatus,
  type ContactPayload,
  type ContactResponse,
} from "../types";

const NONE_VALUE = "__none__";

interface ContactFormDrawerProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  contact?: ContactResponse;
}

interface FormState {
  first_name: string;
  last_name: string;
  email: string;
  phone: string;
  job_title: string;
  department: string;
  linkedin_url: string;
  country: string;
  company_id: string;
  owner_id: string;
  lifecycle_status: ContactLifecycleStatus;
  is_decision_maker: boolean;
}

function toForm(contact?: ContactResponse): FormState {
  return {
    first_name: contact?.first_name ?? "",
    last_name: contact?.last_name ?? "",
    email: contact?.email ?? "",
    phone: contact?.phone ?? "",
    job_title: contact?.job_title ?? "",
    department: contact?.department ?? "",
    linkedin_url: contact?.linkedin_url ?? "",
    country: contact?.country ?? "",
    company_id: contact?.company?.id ?? "",
    owner_id: contact?.owner?.id ?? "",
    lifecycle_status: contact?.lifecycle_status ?? "new",
    is_decision_maker: contact?.is_decision_maker ?? false,
  };
}

function toPayload(form: FormState): ContactPayload {
  const orNull = (value: string): string | null => (value.trim() ? value.trim() : null);
  return {
    first_name: orNull(form.first_name),
    last_name: orNull(form.last_name),
    email: orNull(form.email),
    phone: orNull(form.phone),
    job_title: orNull(form.job_title),
    department: orNull(form.department),
    linkedin_url: orNull(form.linkedin_url),
    country: orNull(form.country),
    company_id: form.company_id || null,
    owner_id: form.owner_id || null,
    lifecycle_status: form.lifecycle_status,
    is_decision_maker: form.is_decision_maker,
  };
}

export function ContactFormDrawer({ open, onOpenChange, contact }: ContactFormDrawerProps): React.ReactElement {
  const isEditing = Boolean(contact);
  const { create, update } = useContactMutations();
  const { companies } = useCompanies({ sort_by: "name", sort_desc: false, page_size: 200 });
  const { members } = useOrganizationMembers();

  const [form, setForm] = useState<FormState>(() => toForm(contact));
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});
  const [formError, setFormError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setForm(toForm(contact));
    setFieldErrors({});
    setFormError(null);
  }, [open, contact]);

  const companyOptions = useMemo(() => {
    const options = companies.map((company) => ({ value: company.id, label: company.name }));
    // Keep the current company selectable even if it isn't in the first 200.
    if (contact?.company && !options.some((option) => option.value === contact.company?.id)) {
      options.unshift({ value: contact.company.id, label: contact.company.name });
    }
    return [{ value: NONE_VALUE, label: "No company" }, ...options];
  }, [companies, contact]);

  function set<K extends keyof FormState>(key: K, value: FormState[K]): void {
    setForm((previous) => ({ ...previous, [key]: value }));
  }

  async function handleSubmit(event: React.FormEvent): Promise<void> {
    event.preventDefault();
    setFieldErrors({});
    setFormError(null);
    try {
      const payload = toPayload(form);
      if (contact) await update.mutateAsync({ id: contact.id, payload });
      else await create.mutateAsync(payload);
      onOpenChange(false);
    } catch (error) {
      const normalized = normalizeApiError(error);
      const fields = Object.fromEntries(
        Object.entries(normalized.fieldErrors ?? {}).filter(([key]) => key !== "error_code"),
      );
      setFieldErrors(fields);
      if (Object.keys(fields).length === 0) setFormError(normalized.message);
    }
  }

  const isSubmitting = create.isPending || update.isPending;

  return (
    <Drawer open={open} onOpenChange={onOpenChange}>
      <DrawerContent className="max-w-2xl">
        <DrawerHeader>
          <DrawerTitle>{isEditing ? "Edit contact" : "Create contact"}</DrawerTitle>
          <DrawerDescription>
            A contact needs an email, or a first name and a phone number. Each email can belong to one contact.
          </DrawerDescription>
        </DrawerHeader>

        <form id="contact-form" onSubmit={handleSubmit} className="flex flex-1 flex-col gap-5 overflow-y-auto">
          {formError && (
            <Alert variant="danger">
              <AlertTriangle className="size-4" />
              <AlertDescription>{formError}</AlertDescription>
            </Alert>
          )}

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Field label="First name" error={fieldErrors.first_name}>
              <Input value={form.first_name} onChange={(e) => set("first_name", e.target.value)} maxLength={100} />
            </Field>
            <Field label="Last name" error={fieldErrors.last_name}>
              <Input value={form.last_name} onChange={(e) => set("last_name", e.target.value)} maxLength={100} />
            </Field>
            <Field label="Email" error={fieldErrors.email}>
              <Input
                type="email"
                value={form.email}
                onChange={(e) => set("email", e.target.value)}
                placeholder="name@company.com"
                maxLength={255}
              />
            </Field>
            <Field label="Phone" error={fieldErrors.phone}>
              <Input value={form.phone} onChange={(e) => set("phone", e.target.value)} maxLength={50} />
            </Field>
            <Field label="Job title" error={fieldErrors.job_title}>
              <Input value={form.job_title} onChange={(e) => set("job_title", e.target.value)} maxLength={255} />
            </Field>
            <Field label="Department" error={fieldErrors.department}>
              <Input value={form.department} onChange={(e) => set("department", e.target.value)} maxLength={100} />
            </Field>
            <Field label="Company" error={fieldErrors.company_id}>
              <Combobox
                options={companyOptions}
                value={form.company_id || NONE_VALUE}
                onValueChange={(value) => set("company_id", value === NONE_VALUE ? "" : value)}
                placeholder="No company"
                searchPlaceholder="Search companies..."
              />
            </Field>
            <Field label="Owner" error={fieldErrors.owner_id}>
              <Select
                value={form.owner_id || NONE_VALUE}
                onValueChange={(value) => set("owner_id", value === NONE_VALUE ? "" : value)}
              >
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={NONE_VALUE}>Unassigned</SelectItem>
                  {members.map((member) => (
                    <SelectItem key={member.id} value={member.id}>
                      {member.full_name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
            <Field label="Lifecycle status" error={fieldErrors.lifecycle_status}>
              <Select
                value={form.lifecycle_status}
                onValueChange={(value) => set("lifecycle_status", value as ContactLifecycleStatus)}
              >
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {CONTACT_LIFECYCLE_CHOICES.map((status) => (
                    <SelectItem key={status} value={status}>
                      {CONTACT_LIFECYCLE_LABELS[status]}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </Field>
            <Field label="Country" error={fieldErrors.country}>
              <Input value={form.country} onChange={(e) => set("country", e.target.value)} maxLength={100} />
            </Field>
          </div>

          <Field label="LinkedIn URL" error={fieldErrors.linkedin_url}>
            <Input
              value={form.linkedin_url}
              onChange={(e) => set("linkedin_url", e.target.value)}
              placeholder="https://www.linkedin.com/in/..."
              maxLength={512}
            />
          </Field>

          <div className="flex items-center justify-between rounded-lg border border-border p-4">
            <div className="flex flex-col">
              <Label htmlFor="contact-decision-maker">Decision maker</Label>
              <span className="text-body-sm text-muted-foreground">This person can approve a purchase.</span>
            </div>
            <Switch
              id="contact-decision-maker"
              checked={form.is_decision_maker}
              onCheckedChange={(checked) => set("is_decision_maker", checked)}
            />
          </div>
        </form>

        <DrawerFooter>
          <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button type="submit" form="contact-form" isLoading={isSubmitting}>
            {isEditing ? "Save changes" : "Create contact"}
          </Button>
        </DrawerFooter>
      </DrawerContent>
    </Drawer>
  );
}

function Field({
  label,
  error,
  children,
}: {
  label: string;
  error?: string[];
  children: React.ReactNode;
}): React.ReactElement {
  return (
    <div className="flex flex-col gap-1.5">
      <Label>{label}</Label>
      {children}
      {error?.map((message) => (
        <p key={message} className="text-body-sm text-danger">
          {message}
        </p>
      ))}
    </div>
  );
}

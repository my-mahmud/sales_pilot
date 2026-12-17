"use client";

import { useEffect, useState } from "react";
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
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { AlertTriangle, FileSpreadsheet } from "@/icons";
import { normalizeApiError } from "@/lib/api/errors";
import { browserTimeZone, timeZoneOptions } from "@/lib/timezone";
import { useLeadSourceMutations, usePreviewSheet } from "../hooks/use-lead-sources";
import type { LeadSourcePayload, LeadSourceResponse, SheetPreviewResponse } from "../types";

const NONE_VALUE = "__none__";
const TIMEZONE_OPTIONS = timeZoneOptions().map(({ value, label }) => ({ value, label }));

interface LeadSourceFormDrawerProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  source?: LeadSourceResponse;
}

function emptyForm(): LeadSourcePayload {
  return {
    name: "",
    sheet_url: "",
    column_mapping: {},
    schedule_time: "09:00",
    timezone: browserTimeZone(),
    is_active: true,
  };
}

export function LeadSourceFormDrawer({ open, onOpenChange, source }: LeadSourceFormDrawerProps): React.ReactElement {
  const isEditing = Boolean(source);
  const { create, update } = useLeadSourceMutations();
  const previewMutation = usePreviewSheet();

  const [form, setForm] = useState<LeadSourcePayload>(emptyForm);
  const [preview, setPreview] = useState<SheetPreviewResponse | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string[]>>({});
  const [formError, setFormError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setForm(
      source
        ? {
            name: source.name,
            sheet_url: source.sheet_url,
            column_mapping: source.column_mapping,
            schedule_time: source.schedule_time,
            timezone: source.timezone,
            is_active: source.is_active,
          }
        : emptyForm(),
    );
    setPreview(null);
    setFieldErrors({});
    setFormError(null);
  }, [open, source]);

  function set<K extends keyof LeadSourcePayload>(key: K, value: LeadSourcePayload[K]): void {
    setForm((prev) => ({ ...prev, [key]: value }));
    setFieldErrors((prev) => ({ ...prev, [key]: [] }));
  }

  async function loadColumns(): Promise<void> {
    setFormError(null);
    setFieldErrors((prev) => ({ ...prev, sheet_url: [] }));
    try {
      const result = await previewMutation.mutateAsync(form.sheet_url);
      setPreview(result);
      // Keep an existing mapping when editing; otherwise start from the auto-detected one.
      const hasMapping = Object.keys(form.column_mapping).length > 0;
      if (!hasMapping) set("column_mapping", result.suggested_mapping);
    } catch (error) {
      const normalized = normalizeApiError(error);
      setFieldErrors((prev) => ({ ...prev, sheet_url: [normalized.message] }));
    }
  }

  async function handleSubmit(event: React.FormEvent): Promise<void> {
    event.preventDefault();
    setFormError(null);
    const payload: LeadSourcePayload = {
      ...form,
      column_mapping: Object.fromEntries(
        Object.entries(form.column_mapping).filter(([, field]) => field && field !== NONE_VALUE),
      ),
    };
    try {
      if (source) {
        await update.mutateAsync({ id: source.id, payload });
      } else {
        await create.mutateAsync(payload);
      }
      onOpenChange(false);
    } catch (error) {
      const normalized = normalizeApiError(error);
      setFieldErrors(normalized.fieldErrors ?? {});
      setFormError(normalized.message);
    }
  }

  const mappedEmail = Object.values(form.column_mapping).includes("email");
  const headers = preview?.headers ?? Object.keys(form.column_mapping);
  const isSubmitting = create.isPending || update.isPending;

  return (
    <Drawer open={open} onOpenChange={onOpenChange}>
      <DrawerContent className="max-w-2xl">
        <DrawerHeader>
          <DrawerTitle>{isEditing ? "Edit sheet source" : "Add Google Sheet source"}</DrawerTitle>
          <DrawerDescription>
            The sheet is read once a day at the time you choose. New rows become leads with status “new”; rows whose
            email already exists are skipped.
          </DrawerDescription>
        </DrawerHeader>

        <form id="lead-source-form" onSubmit={handleSubmit} className="flex flex-1 flex-col gap-5 overflow-y-auto">
          {formError && (
            <Alert variant="danger" icon={AlertTriangle}>
              <AlertDescription>{formError}</AlertDescription>
            </Alert>
          )}

          <Field label="Name" error={fieldErrors.name}>
            <Input
              value={form.name}
              onChange={(e) => set("name", e.target.value)}
              placeholder="e.g. Trade show leads"
              required
            />
          </Field>

          <Field
            label="Google Sheet link"
            error={fieldErrors.sheet_url}
            hint="In Google Sheets: Share → General access → “Anyone with the link” (Viewer). Open the tab you want, then copy the link."
          >
            <div className="flex gap-2">
              <Input
                value={form.sheet_url}
                onChange={(e) => {
                  set("sheet_url", e.target.value);
                  setPreview(null);
                }}
                placeholder="https://docs.google.com/spreadsheets/d/…/edit#gid=0"
                required
              />
              <Button
                type="button"
                variant="outline"
                onClick={loadColumns}
                isLoading={previewMutation.isPending}
                disabled={!form.sheet_url}
              >
                <FileSpreadsheet className="size-4" />
                Load columns
              </Button>
            </div>
          </Field>

          {headers.length > 0 && (
            <div className="flex flex-col gap-2">
              <div className="flex items-baseline justify-between">
                <Label>Column mapping</Label>
                {preview && (
                  <span className="text-body-sm text-muted-foreground">
                    {preview.total_rows} row{preview.total_rows === 1 ? "" : "s"} in the sheet now
                  </span>
                )}
              </div>
              <div className="overflow-x-auto rounded-lg border border-border">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Sheet column</TableHead>
                      <TableHead>Lead field</TableHead>
                      <TableHead>Sample</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {headers.map((header) => (
                      <TableRow key={header}>
                        <TableCell className="font-medium">{header}</TableCell>
                        <TableCell>
                          <Select
                            value={form.column_mapping[header] ?? NONE_VALUE}
                            onValueChange={(value) =>
                              set("column_mapping", { ...form.column_mapping, [header]: value })
                            }
                          >
                            <SelectTrigger className="w-44">
                              <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                              <SelectItem value={NONE_VALUE}>Don&apos;t import</SelectItem>
                              {(preview?.available_fields ?? Object.values(form.column_mapping)).map((field) => (
                                <SelectItem key={field} value={field}>
                                  {field.replace(/_/g, " ")}
                                </SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        </TableCell>
                        <TableCell className="max-w-40 truncate text-body-sm text-muted-foreground">
                          {preview?.sample_rows[0]?.[header] || "—"}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
              {!mappedEmail && (
                <p className="text-body-sm text-danger">Map one column to “email”. Every lead needs an email.</p>
              )}
              {fieldErrors.column_mapping?.map((message) => (
                <p key={message} className="text-body-sm text-danger">
                  {message}
                </p>
              ))}
            </div>
          )}

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Field label="Run daily at" error={fieldErrors.schedule_time}>
              <Input
                type="time"
                value={form.schedule_time}
                onChange={(e) => set("schedule_time", e.target.value)}
                required
              />
            </Field>
            <Field label="Timezone" error={fieldErrors.timezone}>
              <Combobox
                options={
                  form.timezone && !TIMEZONE_OPTIONS.some((option) => option.value === form.timezone)
                    ? [{ value: form.timezone, label: form.timezone }, ...TIMEZONE_OPTIONS]
                    : TIMEZONE_OPTIONS
                }
                value={form.timezone}
                onValueChange={(value) => set("timezone", value)}
                placeholder="Select a timezone"
                searchPlaceholder="Search timezones..."
                emptyText="No matching timezone."
              />
            </Field>
          </div>

          <div className="flex items-center justify-between rounded-lg border border-border p-4">
            <div className="flex flex-col">
              <Label htmlFor="lead-source-active">Active</Label>
              <span className="text-body-sm text-muted-foreground">Paused sources keep their settings but don&apos;t run.</span>
            </div>
            <Switch
              id="lead-source-active"
              checked={form.is_active}
              onCheckedChange={(checked) => set("is_active", checked)}
            />
          </div>
        </form>

        <DrawerFooter>
          <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            type="submit"
            form="lead-source-form"
            isLoading={isSubmitting}
            disabled={headers.length > 0 && !mappedEmail}
          >
            {isEditing ? "Save changes" : "Save source"}
          </Button>
        </DrawerFooter>
      </DrawerContent>
    </Drawer>
  );
}

function Field({
  label,
  hint,
  error,
  children,
}: {
  label: string;
  hint?: string;
  error?: string[];
  children: React.ReactNode;
}): React.ReactElement {
  return (
    <div className="flex flex-col gap-1.5">
      <Label>{label}</Label>
      {children}
      {hint && !error?.length && <p className="text-body-sm text-muted-foreground">{hint}</p>}
      {error?.map((message) => (
        <p key={message} className="text-body-sm text-danger">
          {message}
        </p>
      ))}
    </div>
  );
}

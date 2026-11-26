"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { useOrganizationMembers } from "@/features/organizations/hooks/use-organization-members";
import { Avatar } from "@/components/ui/avatar";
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
import { Form, FormControl, FormField, FormItem, FormLabel, FormMessage } from "@/components/ui/form";
import { Input } from "@/components/ui/input";
import { MultiSelect, type MultiSelectOption } from "@/components/ui/multi-select";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { TagInput } from "@/components/ui/tag-input";
import { Textarea } from "@/components/ui/textarea";
import { applyServerErrors } from "@/lib/api/apply-server-errors";
import { browserTimeZone, isValidTimeZone, timeZoneOptions, utcIsoToWallClock, wallClockToUtcIso } from "@/lib/timezone";
import { getInitials } from "@/lib/utils";
import { useSenderMailboxes } from "@/features/email-sender/hooks/use-sender-mailboxes";
import { useCreateCampaign, useUpdateCampaign } from "../hooks/use-campaign-mutations";
import { campaignFormSchema, type CampaignFormValues } from "../schemas";
import { SEND_DAYS, type CampaignResponse } from "../types";

const SEND_DAY_OPTIONS: MultiSelectOption[] = SEND_DAYS.map((day) => ({
  value: day,
  label: day.charAt(0).toUpperCase() + day.slice(1),
}));

const HOUR_OPTIONS = Array.from({ length: 24 }, (_, hour) => ({
  value: String(hour),
  label: `${String(hour).padStart(2, "0")}:00`,
}));

/** Built once per module load rather than per render — the list is ~400
 * entries and its offsets only shift at a DST boundary. */
const TIMEZONE_OPTIONS = timeZoneOptions().map(({ value, label }) => ({ value, label }));

/** Sentinel for "no specific mailbox" — Radix Select forbids an empty string
 * item value, so the absence of a choice needs a real value of its own. */
const DEFAULT_MAILBOX_VALUE = "__default__";

export interface CampaignFormDrawerProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Present for edit, absent for create. */
  campaign?: CampaignResponse;
}

function toFormValues(campaign?: CampaignResponse): CampaignFormValues {
  const timezone = campaign?.timezone ?? browserTimeZone();
  const start = campaign?.scheduled_start_at
    ? utcIsoToWallClock(campaign.scheduled_start_at, timezone)
    : { date: "", time: "" };
  return {
    name: campaign?.name ?? "",
    description: campaign?.description ?? "",
    goal: campaign?.goal ?? "",
    target_industry: campaign?.target_industry ?? "",
    target_company_size: campaign?.target_company_size ?? "",
    target_job_titles: campaign?.target_job_titles ?? [],
    value_proposition: campaign?.value_proposition ?? "",
    daily_send_limit: campaign?.daily_send_limit ?? 50,
    timezone,
    send_days: campaign?.send_days ?? ["monday", "tuesday", "wednesday", "thursday", "friday"],
    send_start_hour: campaign?.send_start_hour ?? 9,
    send_end_hour: campaign?.send_end_hour ?? 17,
    owner_id: campaign?.owner?.id ?? "",
    requires_approval: campaign?.requires_approval ?? true,
    respect_send_window: campaign?.respect_send_window ?? true,
    start_date: start.date,
    start_time: start.time,
    sender_mailbox_id: campaign?.sender_mailbox_id ?? "",
    max_retries: campaign?.max_retries ?? 3,
    retry_delay_seconds: campaign?.retry_delay_seconds ?? 300,
  };
}

/** Shared create/edit form — same fields, same validation, different submit action. */
export function CampaignFormDrawer({ open, onOpenChange, campaign }: CampaignFormDrawerProps): React.ReactElement {
  const isEditing = Boolean(campaign);
  const { createCampaign, isCreating } = useCreateCampaign();
  const { updateCampaign, isUpdating } = useUpdateCampaign();
  const { members } = useOrganizationMembers();
  const { mailboxes } = useSenderMailboxes();
  const isSubmitting = isCreating || isUpdating;

  const form = useForm<CampaignFormValues>({
    resolver: zodResolver(campaignFormSchema),
    defaultValues: toFormValues(campaign),
  });

  useEffect(() => {
    if (open) form.reset(toFormValues(campaign));
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset only when the drawer opens or the source record changes
  }, [open, campaign]);

  const respectSendWindow = form.watch("respect_send_window");
  const requiresApproval = form.watch("requires_approval");

  async function onSubmit(values: CampaignFormValues): Promise<void> {
    if (values.timezone && !isValidTimeZone(values.timezone)) {
      form.setError("timezone", { message: "Not a recognized timezone (e.g. UTC, Europe/Berlin)." });
      return;
    }

    // `null`, never `undefined`, for the optional fields: the API is PATCH
    // with `exclude_unset` semantics, so an omitted key keeps the stored
    // value — clearing a field only works if the cleared value is sent.
    const payload = {
      name: values.name,
      description: values.description || null,
      goal: values.goal || null,
      target_industry: values.target_industry || null,
      target_company_size: values.target_company_size || null,
      target_job_titles: values.target_job_titles,
      value_proposition: values.value_proposition || null,
      daily_send_limit: values.daily_send_limit,
      timezone: values.timezone,
      send_days: values.send_days,
      send_start_hour: values.send_start_hour,
      send_end_hour: values.send_end_hour,
      owner_id: values.owner_id || null,
      requires_approval: values.requires_approval,
      respect_send_window: values.respect_send_window,
      // The picker collects wall-clock time in the campaign's own timezone;
      // the API stores a UTC instant. Converting here (not on the server)
      // keeps "10:30:45 in Asia/Dhaka" unambiguous end-to-end.
      scheduled_start_at:
        values.start_date && values.start_time
          ? wallClockToUtcIso(values.start_date, values.start_time, values.timezone)
          : null,
      sender_mailbox_id: values.sender_mailbox_id || null,
      max_retries: values.max_retries,
      retry_delay_seconds: values.retry_delay_seconds,
    };

    try {
      if (isEditing && campaign) {
        await updateCampaign({ campaignId: campaign.id, payload });
      } else {
        await createCampaign(payload);
      }
      onOpenChange(false);
    } catch (error) {
      // Anything that didn't map onto a field (403, 409, 500…) has no field
      // to render under — without this the drawer just sat there on save,
      // looking like the button did nothing.
      const message = applyServerErrors(error, form.setError);
      if (message) toast.error(message);
    }
  }

  return (
    <Drawer open={open} onOpenChange={onOpenChange}>
      <DrawerContent className="max-w-lg">
        <DrawerHeader>
          <DrawerTitle>{isEditing ? "Edit campaign" : "Create campaign"}</DrawerTitle>
          <DrawerDescription>
            {isEditing
              ? "Update this campaign's targeting and send settings."
              : "Set up a new outbound campaign. Add a sequence and enroll leads once it's created."}
          </DrawerDescription>
        </DrawerHeader>
        <Form {...form}>
          <form
            id="campaign-form"
            onSubmit={form.handleSubmit(onSubmit)}
            className="flex flex-1 flex-col gap-4 overflow-y-auto"
          >
            <FormField
              control={form.control}
              name="name"
              render={({ field }) => (
                <FormItem>
                  <FormLabel required>Campaign name</FormLabel>
                  <FormControl>
                    <Input {...field} />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />

            <FormField
              control={form.control}
              name="goal"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Goal</FormLabel>
                  <FormControl>
                    <Input placeholder="e.g. Book 10 demos this quarter" {...field} />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />

            <FormField
              control={form.control}
              name="value_proposition"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Value proposition</FormLabel>
                  <FormControl>
                    <Textarea rows={2} placeholder="What's the pitch this campaign is built around?" {...field} />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <FormField
                control={form.control}
                name="target_industry"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Target industry</FormLabel>
                    <FormControl>
                      <Input {...field} />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />
              <FormField
                control={form.control}
                name="target_company_size"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Target company size</FormLabel>
                    <FormControl>
                      <Input placeholder="e.g. 50-200" {...field} />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />
            </div>

            <FormField
              control={form.control}
              name="target_job_titles"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Target job titles</FormLabel>
                  <FormControl>
                    <TagInput tags={field.value} onTagsChange={field.onChange} placeholder="Add a job title..." />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />

            <FormField
              control={form.control}
              name="owner_id"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Owner</FormLabel>
                  <Select value={field.value} onValueChange={field.onChange}>
                    <FormControl>
                      <SelectTrigger>
                        <SelectValue placeholder="Unassigned" />
                      </SelectTrigger>
                    </FormControl>
                    <SelectContent>
                      {members.map((member) => (
                        <SelectItem key={member.id} value={member.id}>
                          <div className="flex items-center gap-2">
                            <Avatar size="xs" fallback={getInitials(member.full_name)} />
                            {member.full_name}
                          </div>
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  <FormMessage />
                </FormItem>
              )}
            />

            <div className="flex flex-col gap-4 rounded-lg border border-border p-4">
              <div className="flex flex-col gap-1">
                <p className="text-body-sm font-medium text-foreground">Schedule</p>
                <p className="text-caption text-muted-foreground">
                  When the campaign starts. Leave blank to start as soon as it is activated. The time is
                  read in the campaign timezone below, down to the second.
                </p>
              </div>
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <FormField
                  control={form.control}
                  name="start_date"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>Start date</FormLabel>
                      <FormControl>
                        <Input type="date" {...field} />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />
                <FormField
                  control={form.control}
                  name="start_time"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>Start time</FormLabel>
                      <FormControl>
                        {/* step=1 is what makes the native picker expose seconds. */}
                        <Input type="time" step={1} {...field} />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />
              </div>
              <FormField
                control={form.control}
                name="timezone"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Timezone</FormLabel>
                    <FormControl>
                      <Combobox
                        options={
                          // A campaign stored with a zone this runtime doesn't
                          // enumerate must still show (and survive) a save
                          // instead of silently resetting to the placeholder.
                          field.value && !TIMEZONE_OPTIONS.some((option) => option.value === field.value)
                            ? [{ value: field.value, label: field.value }, ...TIMEZONE_OPTIONS]
                            : TIMEZONE_OPTIONS
                        }
                        value={field.value}
                        onValueChange={field.onChange}
                        placeholder="Select a timezone"
                        searchPlaceholder="Search timezones..."
                        emptyText="No matching timezone."
                      />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />
            </div>

            <div className="flex flex-col gap-4 rounded-lg border border-border p-4">
              <FormField
                control={form.control}
                name="respect_send_window"
                render={({ field }) => (
                  <FormItem className="flex flex-row items-center justify-between gap-4">
                    <div className="flex flex-col gap-1">
                      <FormLabel className="text-body-sm font-medium">Only send inside a send window</FormLabel>
                      <p className="text-caption text-muted-foreground">
                        Restricts sends to the days and hours below. Turn this off for a precisely-timed
                        sequence — with steps minutes apart, a send window would push each step to the next
                        working morning.
                      </p>
                    </div>
                    <FormControl>
                      <Switch checked={field.value} onCheckedChange={field.onChange} />
                    </FormControl>
                  </FormItem>
                )}
              />
            </div>

            <div
              className="flex flex-col gap-4 rounded-lg border border-border p-4 data-[muted=true]:opacity-60"
              data-muted={!respectSendWindow}
            >
              <p className="text-body-sm font-medium text-foreground">Send window</p>
              <FormField
                control={form.control}
                name="send_days"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Send days</FormLabel>
                    <FormControl>
                      <MultiSelect options={SEND_DAY_OPTIONS} values={field.value} onValuesChange={field.onChange} />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                <FormField
                  control={form.control}
                  name="send_start_hour"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>Start hour</FormLabel>
                      <Select value={String(field.value)} onValueChange={(v) => field.onChange(Number(v))}>
                        <FormControl>
                          <SelectTrigger>
                            <SelectValue />
                          </SelectTrigger>
                        </FormControl>
                        <SelectContent>
                          {HOUR_OPTIONS.map((option) => (
                            <SelectItem key={option.value} value={option.value}>
                              {option.label}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                      <FormMessage />
                    </FormItem>
                  )}
                />
                <FormField
                  control={form.control}
                  name="send_end_hour"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>End hour</FormLabel>
                      <Select value={String(field.value)} onValueChange={(v) => field.onChange(Number(v))}>
                        <FormControl>
                          <SelectTrigger>
                            <SelectValue />
                          </SelectTrigger>
                        </FormControl>
                        <SelectContent>
                          {HOUR_OPTIONS.map((option) => (
                            <SelectItem key={option.value} value={option.value}>
                              {option.label}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                      <FormMessage />
                    </FormItem>
                  )}
                />
                <FormField
                  control={form.control}
                  name="daily_send_limit"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>Daily limit</FormLabel>
                      <FormControl>
                        <Input type="number" min={1} max={2000} {...field} />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />
              </div>
            </div>

            <div className="flex flex-col gap-4 rounded-lg border border-border p-4">
              <p className="text-body-sm font-medium text-foreground">Automation</p>

              <FormField
                control={form.control}
                name="requires_approval"
                render={({ field }) => (
                  <FormItem className="flex flex-row items-center justify-between gap-4">
                    <div className="flex flex-col gap-1">
                      <FormLabel className="text-body-sm font-medium">Require approval before sending</FormLabel>
                      <p className="text-caption text-muted-foreground">
                        Sequence emails wait as drafts for a human to approve. Turn off for full automation:
                        the AI researches each lead, writes the email and sends it with no approval step.
                      </p>
                    </div>
                    <FormControl>
                      <Switch checked={field.value} onCheckedChange={field.onChange} />
                    </FormControl>
                  </FormItem>
                )}
              />

              <FormField
                control={form.control}
                name="sender_mailbox_id"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Sending mailbox</FormLabel>
                    <Select
                      value={field.value || DEFAULT_MAILBOX_VALUE}
                      onValueChange={(value) => field.onChange(value === DEFAULT_MAILBOX_VALUE ? "" : value)}
                    >
                      <FormControl>
                        <SelectTrigger>
                          <SelectValue placeholder="Organization default" />
                        </SelectTrigger>
                      </FormControl>
                      <SelectContent>
                        <SelectItem value={DEFAULT_MAILBOX_VALUE}>Organization default</SelectItem>
                        {mailboxes.map((mailbox) => (
                          <SelectItem key={mailbox.id} value={mailbox.id}>
                            {mailbox.name}
                            {mailbox.email_address ? ` — ${mailbox.email_address}` : ""}
                          </SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                    <FormMessage />
                  </FormItem>
                )}
              />

              {!requiresApproval ? (
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <FormField
                    control={form.control}
                    name="max_retries"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>Max retries per step</FormLabel>
                        <FormControl>
                          <Input type="number" min={0} max={10} {...field} />
                        </FormControl>
                        <p className="text-caption text-muted-foreground">
                          After this many failures the step is abandoned and the sequence continues.
                        </p>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                  <FormField
                    control={form.control}
                    name="retry_delay_seconds"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>Retry delay (seconds)</FormLabel>
                        <FormControl>
                          <Input type="number" min={10} max={86400} {...field} />
                        </FormControl>
                        <p className="text-caption text-muted-foreground">Doubles with each attempt.</p>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                </div>
              ) : null}
            </div>

            <FormField
              control={form.control}
              name="description"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Description</FormLabel>
                  <FormControl>
                    <Textarea rows={3} {...field} />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />
          </form>
        </Form>
        <DrawerFooter>
          <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button type="submit" form="campaign-form" isLoading={isSubmitting}>
            {isEditing ? "Save changes" : "Create campaign"}
          </Button>
        </DrawerFooter>
      </DrawerContent>
    </Drawer>
  );
}

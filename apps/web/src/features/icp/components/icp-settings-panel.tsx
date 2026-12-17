"use client";

import { format } from "date-fns";
import { useEffect, useState } from "react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Archive, ArchiveRestore, CheckCircle2, Lock, Pencil, Plus, RefreshCw, XCircle } from "@/icons";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import {
  useIcpProfileMutations,
  useIcpProfiles,
  useIcpSettings,
  useIcpSettingsAdmin,
  useIcpUsage,
} from "../hooks/use-icp";
import { formatUsd, MODEL_ORDER_LABELS, type IcpProfile, type ModelOrder } from "../types";
import { IcpProfileEditor } from "./icp-profile-editor";

export function IcpSettingsPanel(): React.ReactElement {
  const { hasPermission } = usePermissions();
  const canManage = hasPermission("icp.manage");

  if (!canManage) {
    return (
      <Alert icon={Lock}>
        <AlertDescription>Only owners and admins can change ICP profiles and scoring settings.</AlertDescription>
      </Alert>
    );
  }

  return (
    <div className="flex flex-col gap-6">
      <ProfilesCard />
      <ScoringCard />
      <UsageCard />
    </div>
  );
}

function ProfilesCard(): React.ReactElement {
  const [showArchived, setShowArchived] = useState(false);
  const profiles = useIcpProfiles(showArchived);
  const { update, archive, restore, rescore } = useIcpProfileMutations();
  const [editing, setEditing] = useState<IcpProfile | undefined>(undefined);
  const [editorOpen, setEditorOpen] = useState(false);
  const [archiving, setArchiving] = useState<IcpProfile | null>(null);

  function openEditor(profile?: IcpProfile): void {
    setEditing(profile);
    setEditorOpen(true);
  }

  const rows = profiles.data ?? [];

  return (
    <Card>
      <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3 space-y-0">
        <div className="flex flex-col gap-1.5">
          <CardTitle>ICP profiles</CardTitle>
          <CardDescription>
            Each profile describes one kind of ideal customer. Pick one or more when you enrich or score. The
            default profile scores new records automatically.
          </CardDescription>
        </div>
        <Button onClick={() => openEditor()}>
          <Plus className="size-4" />
          New profile
        </Button>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {profiles.isLoading ? (
          <Skeleton className="h-32 w-full" />
        ) : rows.length === 0 ? (
          <p className="rounded-md border border-dashed border-border p-6 text-center text-body-sm text-muted-foreground">
            No profiles yet. Create your first one. It becomes the default.
          </p>
        ) : (
          <ul className="flex flex-col divide-y divide-border rounded-md border border-border">
            {rows.map((profile) => {
              const archived = profile.status === "archived";
              const aiCount = profile.criteria.filter((c) => c.type === "ai_question").length;
              return (
                <li key={profile.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
                  <div className="flex min-w-0 flex-1 flex-col gap-0.5">
                    <div className="flex items-center gap-2">
                      <span className="truncate text-body font-semibold text-foreground">{profile.name}</span>
                      {profile.is_default && (
                        <Badge variant="primary" size="sm">
                          Default
                        </Badge>
                      )}
                      {archived && (
                        <Badge variant="outline" size="sm">
                          Archived
                        </Badge>
                      )}
                      <span className="text-caption text-muted-foreground">v{profile.version}</span>
                    </div>
                    <span className="text-caption text-muted-foreground">
                      {profile.criteria.length} criteria{aiCount ? ` (${aiCount} AI)` : ""} ·{" "}
                      {profile.scored_records} scored
                      {profile.average_score != null ? ` · average ${Math.round(profile.average_score)}` : ""}
                    </span>
                    {profile.description && (
                      <span className="truncate text-caption text-muted-foreground">{profile.description}</span>
                    )}
                  </div>
                  {archived ? (
                    <Button size="sm" variant="outline" onClick={() => restore.mutate(profile.id)} isLoading={restore.isPending}>
                      <ArchiveRestore className="size-4" />
                      Restore
                    </Button>
                  ) : (
                    <div className="flex flex-wrap gap-2">
                      {!profile.is_default && (
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => update.mutate({ id: profile.id, payload: { is_default: true } })}
                        >
                          Make default
                        </Button>
                      )}
                      {profile.scored_records > 0 && (
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => rescore.mutate({ id: profile.id, includeAi: false })}
                          isLoading={rescore.isPending}
                        >
                          <RefreshCw className="size-4" />
                          Rescore (rules)
                        </Button>
                      )}
                      <Button size="sm" variant="outline" onClick={() => openEditor(profile)}>
                        <Pencil className="size-4" />
                        Edit
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => setArchiving(profile)} aria-label={`Archive ${profile.name}`}>
                        <Archive className="size-4" />
                      </Button>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
        <label className="flex items-center gap-2 self-start text-caption text-muted-foreground">
          <Switch checked={showArchived} onCheckedChange={setShowArchived} />
          Show archived profiles
        </label>
      </CardContent>

      <IcpProfileEditor open={editorOpen} onOpenChange={setEditorOpen} profile={editing} />
      <ConfirmDialog
        open={!!archiving}
        onOpenChange={(open) => !open && setArchiving(null)}
        title={`Archive "${archiving?.name ?? ""}"?`}
        description="Existing scores stay, but the profile can't be picked for new runs. You can restore it later."
        confirmLabel="Archive"
        confirmVariant="danger"
        isConfirming={archive.isPending}
        onConfirm={() => archiving && archive.mutate(archiving.id, { onSuccess: () => setArchiving(null) })}
      />
    </Card>
  );
}

function ScoringCard(): React.ReactElement {
  const settings = useIcpSettings();
  const { update, testJev } = useIcpSettingsAdmin();
  const [apiKey, setApiKey] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [model, setModel] = useState("jev-latest");
  const [budget, setBudget] = useState("");
  const data = settings.data;

  useEffect(() => {
    if (!data) return;
    setBaseUrl(data.jev_base_url ?? "");
    setModel(data.jev_model);
    setBudget(data.monthly_budget_usd?.toString() ?? "");
  }, [data]);

  if (settings.isLoading || !data) return <Skeleton className="h-72 w-full" />;

  function saveJev(): void {
    const payload: Parameters<typeof update.mutate>[0] = { jev_base_url: baseUrl.trim(), jev_model: model.trim() || "jev-latest" };
    if (apiKey.trim()) payload.jev_api_key = apiKey.trim();
    update.mutate(payload, { onSuccess: () => setApiKey("") });
  }

  function saveBudget(): void {
    if (budget.trim() === "") update.mutate({ clear_monthly_budget: true });
    else update.mutate({ monthly_budget_usd: Math.max(0, Number(budget)) });
  }

  const keySource =
    data.jev_key_source === "organization"
      ? "Saved for this organization"
      : data.jev_key_source === "environment"
        ? "Using the server's environment key"
        : "Not set up";

  return (
    <Card>
      <CardHeader>
        <CardTitle>Scoring</CardTitle>
        <CardDescription>
          AI questions go to Jev (TypeSafe System One) first: it answers multiple-choice questions with calibrated
          probabilities for $0.042 per million input tokens. If Jev isn&apos;t set up or is down, your LLM ({data.llm_model})
          answers instead.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-6">
        <div className="flex flex-col gap-3">
          <label className="flex items-center gap-2 text-body-sm">
            <Switch checked={data.auto_score_new} onCheckedChange={(v) => update.mutate({ auto_score_new: v })} />
            Score new and changed records against the default profile automatically (rules only, free)
          </label>
          <label className="flex items-center gap-2 text-body-sm">
            <Switch checked={data.ai_on_new} onCheckedChange={(v) => update.mutate({ ai_on_new: v })} />
            Also ask AI questions when auto-scoring new records (costs a little per record)
          </label>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div className="flex flex-col gap-1.5">
            <Label>Which model answers AI questions</Label>
            <Select value={data.model_order} onValueChange={(v) => update.mutate({ model_order: v as ModelOrder })}>
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {(Object.keys(MODEL_ORDER_LABELS) as ModelOrder[]).map((key) => (
                  <SelectItem key={key} value={key}>
                    {MODEL_ORDER_LABELS[key]}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="icp-budget">Monthly AI budget (USD)</Label>
            <div className="flex gap-2">
              <Input id="icp-budget" type="number" min={0} step="0.01" placeholder="No limit" value={budget} onChange={(event) => setBudget(event.target.value)} />
              <Button variant="outline" onClick={saveBudget} isLoading={update.isPending}>
                Save
              </Button>
            </div>
            <p className="text-caption text-muted-foreground">
              Spent this month: {formatUsd(data.spent_this_month_usd)}. When the budget runs out, rules keep scoring
              and AI questions wait.
            </p>
          </div>
        </div>

        <div className="flex flex-col gap-3 rounded-lg border border-border p-4">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-body font-semibold text-foreground">Jev</span>
            <Badge variant="outline" size="sm">
              Paid · per token
            </Badge>
            <Badge variant={data.jev_configured ? "success" : "warning"} size="sm">
              {data.jev_configured ? "Ready" : "Not set up"}
            </Badge>
            <span className="text-caption text-muted-foreground">{keySource}</span>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="flex flex-col gap-1.5 sm:col-span-2">
              <Label htmlFor="jev-key">API key</Label>
              <Input
                id="jev-key"
                type="password"
                autoComplete="off"
                placeholder={data.jev_key_source === "organization" ? "•••••••• saved. Type to replace" : "Paste the key from typesafe.ai"}
                value={apiKey}
                onChange={(event) => setApiKey(event.target.value)}
              />
              {data.jev_key_source === "organization" && (
                <button type="button" className="self-start text-caption text-danger hover:underline" onClick={() => update.mutate({ jev_api_key: "" })}>
                  Remove saved key
                </button>
              )}
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="jev-url">API URL (optional)</Label>
              <Input id="jev-url" placeholder="https://api.typesafe.ai" value={baseUrl} onChange={(event) => setBaseUrl(event.target.value)} />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="jev-model">Model</Label>
              <Input id="jev-model" value={model} onChange={(event) => setModel(event.target.value)} />
            </div>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3">
            {data.jev_last_test_at ? (
              <span className="flex items-center gap-1 text-caption text-muted-foreground">
                {data.jev_last_test_ok ? <CheckCircle2 className="size-3.5 text-success" /> : <XCircle className="size-3.5 text-danger" />}
                {data.jev_last_test_ok ? "Connection works" : data.jev_last_test_error} (
                {format(new Date(data.jev_last_test_at), "d MMM, HH:mm")})
              </span>
            ) : (
              <span />
            )}
            <div className="flex gap-2">
              <Button size="sm" variant="outline" onClick={() => testJev.mutate()} isLoading={testJev.isPending} disabled={!data.jev_configured}>
                Test connection
              </Button>
              <Button size="sm" onClick={saveJev} isLoading={update.isPending}>
                Save
              </Button>
            </div>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

function UsageCard(): React.ReactElement {
  const usage = useIcpUsage();
  const lines = usage.data ?? [];
  return (
    <Card>
      <CardHeader>
        <CardTitle>AI scoring usage</CardTitle>
        <CardDescription>AI answers per model, last 6 months. Cached answers are free and not counted.</CardDescription>
      </CardHeader>
      <CardContent>
        {usage.isLoading ? (
          <Skeleton className="h-24 w-full" />
        ) : lines.length === 0 ? (
          <p className="text-body-sm text-muted-foreground">No AI answers yet.</p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Month</TableHead>
                <TableHead>Model</TableHead>
                <TableHead className="text-right">Answers</TableHead>
                <TableHead className="text-right">Errors</TableHead>
                <TableHead className="text-right">Input tokens</TableHead>
                <TableHead className="text-right">Cost</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {lines.map((line) => (
                <TableRow key={`${line.month}-${line.model}`}>
                  <TableCell>{line.month}</TableCell>
                  <TableCell className="capitalize">{line.model}</TableCell>
                  <TableCell className="text-right">{line.answers}</TableCell>
                  <TableCell className="text-right">{line.errors}</TableCell>
                  <TableCell className="text-right">{line.input_tokens.toLocaleString()}</TableCell>
                  <TableCell className="text-right">{formatUsd(line.cost_usd)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}

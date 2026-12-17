"use client";

import { format } from "date-fns";
import { useEffect, useState } from "react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { IconButton } from "@/components/ui/icon-button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { CheckCircle2, ChevronDown, ChevronUp, Lock, XCircle } from "@/icons";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import {
  useVerificationAdmin,
  useVerificationProviders,
  useVerificationSettings,
  useVerificationUsage,
} from "../hooks/use-verification";
import {
  EXTERNAL_PROVIDERS,
  STOP_RULE_HINTS,
  STOP_RULE_LABELS,
  type ExternalProviderName,
  type ProviderStatus,
  type StopRule,
} from "../types";

const KIND_LABEL: Record<string, string> = { self_hosted: "Self-hosted · free", paid: "Paid", built_in: "Built in" };

export function VerificationSettingsPanel(): React.ReactElement {
  const { hasPermission } = usePermissions();
  const canManage = hasPermission("verification.manage");
  const providers = useVerificationProviders(canManage);

  if (!canManage) {
    return (
      <Alert icon={Lock}>
        <AlertDescription>Only owners and admins can change email verification settings.</AlertDescription>
      </Alert>
    );
  }

  return (
    <div className="flex flex-col gap-6">
      <Card>
        <CardHeader>
          <CardTitle>Providers</CardTitle>
          <CardDescription>
            Basic checks (syntax, domain, MX, disposable) are built in. Add the providers you want to use; keys are
            stored encrypted and never shown again. Keys set in the server environment work too, and keys saved here
            take precedence.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          {providers.isLoading ? (
            <Skeleton className="h-64 w-full" />
          ) : (
            (providers.data ?? [])
              .filter((p) => p.name !== "internal")
              .map((provider) => <ProviderCard key={provider.name} provider={provider} />)
          )}
        </CardContent>
      </Card>
      <DefaultPipelineCard providers={providers.data ?? []} />
      <UsageCard />
    </div>
  );
}

function ProviderCard({ provider }: { provider: ProviderStatus }): React.ReactElement {
  const { updateProvider, testProvider } = useVerificationAdmin();
  const name = provider.name as ExternalProviderName;
  const [apiKey, setApiKey] = useState("");
  const [baseUrl, setBaseUrl] = useState(provider.base_url ?? "");
  const [quota, setQuota] = useState(provider.monthly_quota?.toString() ?? "");
  const [cost, setCost] = useState(provider.cost_per_check?.toString() ?? "");

  useEffect(() => {
    setBaseUrl(provider.base_url ?? "");
    setQuota(provider.monthly_quota?.toString() ?? "");
    setCost(provider.cost_per_check?.toString() ?? "");
  }, [provider.base_url, provider.monthly_quota, provider.cost_per_check]);

  function save(): void {
    const payload: Parameters<typeof updateProvider.mutate>[0]["payload"] = {};
    if (apiKey.trim()) payload.api_key = apiKey.trim();
    if (provider.needs_base_url) payload.base_url = baseUrl.trim();
    if (quota.trim() === "") payload.clear_monthly_quota = true;
    else payload.monthly_quota = Math.max(0, Math.floor(Number(quota)));
    if (cost.trim() !== "") payload.cost_per_check = Math.max(0, Number(cost));
    updateProvider.mutate({ provider: name, payload }, { onSuccess: () => setApiKey("") });
  }

  const sourceLabel =
    provider.credential_source === "organization"
      ? "Saved for this organization"
      : provider.credential_source === "environment"
        ? "Using the server's environment key"
        : "Not set up";

  return (
    <div className="flex flex-col gap-3 rounded-lg border border-border p-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex flex-col gap-1">
          <div className="flex items-center gap-2">
            <span className="text-body font-semibold text-foreground">{provider.label}</span>
            <Badge variant="outline" size="sm">
              {KIND_LABEL[provider.kind] ?? provider.kind}
            </Badge>
            {provider.configured ? (
              <Badge variant={provider.enabled ? "success" : "default"} size="sm">
                {provider.enabled ? "Ready" : "Turned off"}
              </Badge>
            ) : (
              <Badge variant="warning" size="sm">
                Not set up
              </Badge>
            )}
          </div>
          <p className="text-caption text-muted-foreground">{provider.description}</p>
          <p className="text-caption text-muted-foreground">{sourceLabel}</p>
        </div>
        <label className="flex items-center gap-2 text-body-sm">
          <Switch
            checked={provider.enabled}
            onCheckedChange={(enabled) => updateProvider.mutate({ provider: name, payload: { enabled } })}
            aria-label={`Use ${provider.label}`}
          />
          Enabled
        </label>
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {provider.needs_base_url && (
          <div className="flex flex-col gap-1.5 sm:col-span-2">
            <Label htmlFor={`${name}-url`}>Server URL</Label>
            <Input
              id={`${name}-url`}
              placeholder="http://reacher.internal:8080"
              value={baseUrl}
              onChange={(event) => setBaseUrl(event.target.value)}
            />
          </div>
        )}
        <div className="flex flex-col gap-1.5 sm:col-span-2">
          <Label htmlFor={`${name}-key`}>{provider.needs_base_url ? "Shared secret (optional)" : "API key"}</Label>
          <Input
            id={`${name}-key`}
            type="password"
            autoComplete="off"
            placeholder={provider.has_org_api_key ? "•••••••• saved. Type to replace" : "Paste the key"}
            value={apiKey}
            onChange={(event) => setApiKey(event.target.value)}
          />
          {provider.has_org_api_key && (
            <button
              type="button"
              className="self-start text-caption text-danger hover:underline"
              onClick={() => updateProvider.mutate({ provider: name, payload: { api_key: "" } })}
            >
              Remove saved {provider.needs_base_url ? "secret" : "key"}
            </button>
          )}
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${name}-quota`}>Monthly credit limit</Label>
          <Input
            id={`${name}-quota`}
            type="number"
            min={0}
            placeholder="No limit"
            value={quota}
            onChange={(event) => setQuota(event.target.value)}
          />
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor={`${name}-cost`}>Cost per credit (for reports)</Label>
          <Input
            id={`${name}-cost`}
            type="number"
            min={0}
            step="0.0001"
            placeholder="e.g. 0.008"
            value={cost}
            onChange={(event) => setCost(event.target.value)}
          />
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-col gap-0.5 text-caption text-muted-foreground">
          <span>
            Used this month: {provider.used_this_month} credit{provider.used_this_month === 1 ? "" : "s"}
            {provider.quota_remaining != null ? ` · ${provider.quota_remaining} left in limit` : ""}
            {provider.last_credits != null ? ` · ${provider.last_credits.toLocaleString()} left at ${provider.label}` : ""}
          </span>
          {provider.last_test_at && (
            <span className="flex items-center gap-1">
              {provider.last_test_ok ? (
                <CheckCircle2 className="size-3.5 text-success" />
              ) : (
                <XCircle className="size-3.5 text-danger" />
              )}
              {provider.last_test_message} ({format(new Date(provider.last_test_at), "d MMM, HH:mm")})
            </span>
          )}
        </div>
        <div className="flex gap-2">
          <Button
            size="sm"
            variant="outline"
            onClick={() => testProvider.mutate(name)}
            isLoading={testProvider.isPending}
            disabled={!provider.configured}
          >
            Test connection
          </Button>
          <Button size="sm" onClick={save} isLoading={updateProvider.isPending}>
            Save
          </Button>
        </div>
      </div>
    </div>
  );
}

function DefaultPipelineCard({ providers }: { providers: ProviderStatus[] }): React.ReactElement {
  const settings = useVerificationSettings();
  const { updateSettings } = useVerificationAdmin();
  const [steps, setSteps] = useState<ExternalProviderName[]>([]);
  const [stopRule, setStopRule] = useState<StopRule>("stop_on_definitive");
  const [freshness, setFreshness] = useState("90");
  const [allowCustom, setAllowCustom] = useState(true);

  useEffect(() => {
    if (!settings.data) return;
    setSteps(settings.data.default_steps);
    setStopRule(settings.data.default_stop_rule);
    setFreshness(String(settings.data.freshness_days));
    setAllowCustom(settings.data.allow_custom_pipeline);
  }, [settings.data]);

  const byName = new Map(providers.map((p) => [p.name, p]));
  const order: ExternalProviderName[] = [...steps, ...EXTERNAL_PROVIDERS.filter((n) => !steps.includes(n))];

  function move(name: ExternalProviderName, direction: -1 | 1): void {
    const next = [...steps];
    const index = next.indexOf(name);
    const target = index + direction;
    if (index < 0 || target < 0 || target >= next.length) return;
    [next[index], next[target]] = [next[target]!, next[index]!];
    setSteps(next);
  }

  if (settings.isLoading) return <Skeleton className="h-64 w-full" />;

  return (
    <Card>
      <CardHeader>
        <CardTitle>Default pipeline</CardTitle>
        <CardDescription>
          Used when someone picks &quot;Use organization default&quot;. Providers that aren&apos;t set up are skipped.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <ol className="flex flex-col divide-y divide-border rounded-md border border-border">
          <li className="flex items-center gap-3 px-3 py-2 text-body-sm text-muted-foreground">
            <Checkbox checked disabled aria-label="Basic checks always run" />
            <span className="flex-1">Basic checks</span>
            <span className="text-caption">always first</span>
          </li>
          {order.map((name) => {
            const checked = steps.includes(name);
            const position = steps.indexOf(name);
            const provider = byName.get(name);
            return (
              <li key={name} className="flex items-center gap-3 px-3 py-2 text-body-sm">
                <Checkbox
                  checked={checked}
                  onCheckedChange={(v) => setSteps(v ? [...steps, name] : steps.filter((s) => s !== name))}
                  aria-label={`Include ${provider?.label ?? name}`}
                />
                <span className="w-6 text-caption text-muted-foreground">{checked ? position + 1 : ""}</span>
                <span className="flex-1 font-medium text-foreground">{provider?.label ?? name}</span>
                {!provider?.available && <span className="text-caption text-warning">not set up</span>}
                <IconButton
                  icon={ChevronUp}
                  aria-label="Move up"
                  variant="ghost"
                  size="sm"
                  disabled={!checked || position === 0}
                  onClick={() => move(name, -1)}
                />
                <IconButton
                  icon={ChevronDown}
                  aria-label="Move down"
                  variant="ghost"
                  size="sm"
                  disabled={!checked || position === steps.length - 1}
                  onClick={() => move(name, 1)}
                />
              </li>
            );
          })}
        </ol>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div className="flex flex-col gap-1.5">
            <Label>When to stop</Label>
            <Select value={stopRule} onValueChange={(v) => setStopRule(v as StopRule)}>
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {(Object.keys(STOP_RULE_LABELS) as StopRule[]).map((rule) => (
                  <SelectItem key={rule} value={rule}>
                    {STOP_RULE_LABELS[rule]}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <p className="text-caption text-muted-foreground">{STOP_RULE_HINTS[stopRule]}</p>
          </div>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="freshness">Reuse results for (days)</Label>
            <Input
              id="freshness"
              type="number"
              min={1}
              max={365}
              value={freshness}
              onChange={(event) => setFreshness(event.target.value)}
            />
            <p className="text-caption text-muted-foreground">
              A provider&apos;s answer is reused for this long instead of paying again.
            </p>
          </div>
        </div>

        <label className="flex items-center gap-2 text-body-sm">
          <Switch checked={allowCustom} onCheckedChange={setAllowCustom} />
          Let users choose a single provider or a custom chain
        </label>

        <div className="flex justify-end">
          <Button
            onClick={() =>
              updateSettings.mutate({
                default_steps: steps,
                default_stop_rule: stopRule,
                freshness_days: Math.min(365, Math.max(1, Number(freshness) || 90)),
                allow_custom_pipeline: allowCustom,
              })
            }
            isLoading={updateSettings.isPending}
          >
            Save pipeline
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}

function UsageCard(): React.ReactElement {
  const usage = useVerificationUsage();
  const lines = usage.data ?? [];
  return (
    <Card>
      <CardHeader>
        <CardTitle>Usage</CardTitle>
        <CardDescription>Checks and credits per provider, last 6 months. Cached reuses cost nothing.</CardDescription>
      </CardHeader>
      <CardContent>
        {usage.isLoading ? (
          <Skeleton className="h-24 w-full" />
        ) : lines.length === 0 ? (
          <p className="text-body-sm text-muted-foreground">No verifications yet.</p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Month</TableHead>
                <TableHead>Provider</TableHead>
                <TableHead className="text-right">Checks</TableHead>
                <TableHead className="text-right">Cached</TableHead>
                <TableHead className="text-right">Credits</TableHead>
                <TableHead className="text-right">Est. cost</TableHead>
                <TableHead>Results</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {lines.map((line) => (
                <TableRow key={`${line.month}-${line.provider}`}>
                  <TableCell>{line.month}</TableCell>
                  <TableCell>{line.label}</TableCell>
                  <TableCell className="text-right">{line.checks}</TableCell>
                  <TableCell className="text-right">{line.cached}</TableCell>
                  <TableCell className="text-right">{line.credits}</TableCell>
                  <TableCell className="text-right">
                    {line.estimated_cost != null ? `$${line.estimated_cost.toFixed(2)}` : "—"}
                  </TableCell>
                  <TableCell className="text-caption text-muted-foreground">
                    {Object.entries(line.by_status)
                      .map(([status, count]) => `${status.replace("_", "-")} ${count}`)
                      .join(" · ")}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}

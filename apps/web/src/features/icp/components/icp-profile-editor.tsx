"use client";

import { useEffect, useState } from "react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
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
import { Separator } from "@/components/ui/separator";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { AlertTriangle, Eye } from "@/icons";
import { useIcpPreview, useIcpProfileMutations } from "../hooks/use-icp";
import type { Bands, Criterion, IcpProfile, PreviewRow } from "../types";
import { CriteriaBuilder, criterionProblem } from "./criteria-builder";
import { IcpBadge } from "./icp-badge";
import { ScoreBreakdown } from "./score-breakdown";

const DEFAULT_BANDS: Bands = { A: 80, B: 60, C: 40 };

export interface IcpProfileEditorProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Undefined creates a new profile. */
  profile?: IcpProfile;
}

export function IcpProfileEditor({ open, onOpenChange, profile }: IcpProfileEditorProps): React.ReactElement {
  const { create, update, rescore } = useIcpProfileMutations();
  const preview = useIcpPreview();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [idealText, setIdealText] = useState("");
  const [criteria, setCriteria] = useState<Criterion[]>([]);
  const [bands, setBands] = useState<Bands>(DEFAULT_BANDS);
  const [isDefault, setIsDefault] = useState(false);
  const [rescorePrompt, setRescorePrompt] = useState<{ id: string; count: number } | null>(null);

  useEffect(() => {
    if (!open) return;
    setName(profile?.name ?? "");
    setDescription(profile?.description ?? "");
    setIdealText(profile?.ideal_text ?? "");
    setCriteria(structuredClone(profile?.criteria ?? []));
    setBands({ ...DEFAULT_BANDS, ...(profile?.bands ?? {}) });
    setIsDefault(profile?.is_default ?? false);
    setRescorePrompt(null);
    preview.reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset when opened or switched
  }, [open, profile?.id]);

  const problems = criteria.map(criterionProblem).filter(Boolean);
  const bandsValid = 100 >= bands.A && bands.A > bands.B && bands.B > bands.C && bands.C >= 0;
  const weightOk = criteria.length === 0 || criteria.some((c) => c.weight > 0);
  const canSave = name.trim().length > 0 && problems.length === 0 && bandsValid && weightOk;

  const payload = {
    name: name.trim(),
    description: description.trim() || null,
    ideal_text: idealText.trim() || null,
    criteria,
    bands,
    is_default: isDefault,
  };

  async function save(): Promise<void> {
    if (profile) {
      const result = await update.mutateAsync({ id: profile.id, payload });
      if (result.version_changed && result.records_to_rescore > 0) {
        setRescorePrompt({ id: profile.id, count: result.records_to_rescore });
        return;
      }
    } else {
      await create.mutateAsync(payload);
    }
    onOpenChange(false);
  }

  function runPreview(): void {
    preview.mutate({
      payload: { name: payload.name, ideal_text: payload.ideal_text, criteria, bands, record_type: "lead" },
      profileId: profile?.id ?? null,
    });
  }

  return (
    <Drawer open={open} onOpenChange={onOpenChange}>
      <DrawerContent className="max-w-2xl">
        <DrawerHeader>
          <DrawerTitle>{profile ? `Edit "${profile.name}"` : "New ICP profile"}</DrawerTitle>
          <DrawerDescription>
            Rules score the hard facts. AI questions score the fuzzy ones. The score is the weighted share of
            criteria that match, out of 100.
          </DrawerDescription>
        </DrawerHeader>

        {rescorePrompt ? (
          <div className="flex flex-col gap-4 px-6 py-4">
            <Alert variant="info">
              <AlertDescription>
                The criteria changed. {rescorePrompt.count} record{rescorePrompt.count === 1 ? " was" : "s were"} scored
                with the old version and show as out of date until rescored.
              </AlertDescription>
            </Alert>
            <div className="flex flex-wrap gap-2">
              <Button
                onClick={() =>
                  rescore.mutate({ id: rescorePrompt.id, includeAi: true }, { onSuccess: () => onOpenChange(false) })
                }
                isLoading={rescore.isPending}
              >
                Rescore now (with AI)
              </Button>
              <Button
                variant="outline"
                onClick={() =>
                  rescore.mutate({ id: rescorePrompt.id, includeAi: false }, { onSuccess: () => onOpenChange(false) })
                }
                isLoading={rescore.isPending}
              >
                Rules only (free)
              </Button>
              <Button variant="ghost" onClick={() => onOpenChange(false)}>
                Later
              </Button>
            </div>
          </div>
        ) : (
          <div className="flex flex-col gap-5 px-6 py-4">
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="icp-name">Name</Label>
              <Input id="icp-name" maxLength={120} value={name} onChange={(event) => setName(event.target.value)} placeholder="e.g. Mid-market SaaS" />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="icp-description">Description (for your team)</Label>
              <Input id="icp-description" maxLength={2000} value={description} onChange={(event) => setDescription(event.target.value)} />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="icp-ideal">Ideal customer, in your words (used by AI questions)</Label>
              <Textarea
                id="icp-ideal"
                rows={3}
                maxLength={4000}
                value={idealText}
                onChange={(event) => setIdealText(event.target.value)}
                placeholder="e.g. B2B software companies with 50–500 staff, a sales team, selling in North America or Europe."
              />
            </div>
            <label className="flex items-center gap-2 text-body-sm">
              <Switch checked={isDefault} onCheckedChange={setIsDefault} />
              Default profile: new records are scored against it automatically
            </label>

            <Separator />
            <div className="flex flex-col gap-2">
              <Label>Criteria</Label>
              <CriteriaBuilder value={criteria} onChange={setCriteria} />
              {!weightOk && <p className="text-caption text-danger">At least one criterion needs a weight above 0.</p>}
            </div>

            <Separator />
            <div className="flex flex-col gap-2">
              <Label>Bands</Label>
              <div className="flex flex-wrap gap-3">
                {(["A", "B", "C"] as const).map((band) => (
                  <div key={band} className="flex items-center gap-2">
                    <IcpBadge score={null} band={band} />
                    <span className="text-caption text-muted-foreground">from</span>
                    <Input
                      type="number"
                      min={0}
                      max={100}
                      className="h-9 w-20"
                      value={bands[band]}
                      onChange={(event) => setBands({ ...bands, [band]: Number(event.target.value) })}
                    />
                  </div>
                ))}
                <span className="self-center text-caption text-muted-foreground">Below C is D.</span>
              </div>
              {!bandsValid && <p className="text-caption text-danger">Thresholds must go 100 ≥ A &gt; B &gt; C ≥ 0.</p>}
            </div>

            <Separator />
            <div className="flex flex-col gap-2">
              <div className="flex items-center justify-between gap-2">
                <Label>Preview</Label>
                <Button size="sm" variant="outline" onClick={runPreview} isLoading={preview.isPending} disabled={problems.length > 0 || criteria.length === 0}>
                  <Eye className="size-4" />
                  Try on recent leads
                </Button>
              </div>
              <p className="text-caption text-muted-foreground">
                Scores your 20 most recent leads with these criteria without saving. AI questions use cached answers
                only, so preview is free.
              </p>
              {preview.data && <PreviewTable rows={preview.data} />}
            </div>
          </div>
        )}

        {!rescorePrompt && (
          <DrawerFooter>
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
              Cancel
            </Button>
            <Button type="button" onClick={() => void save()} isLoading={create.isPending || update.isPending} disabled={!canSave}>
              {profile ? "Save changes" : "Create profile"}
            </Button>
          </DrawerFooter>
        )}
      </DrawerContent>
    </Drawer>
  );
}

function PreviewTable({ rows }: { rows: PreviewRow[] }): React.ReactElement {
  const [openId, setOpenId] = useState<string | null>(null);
  if (rows.length === 0) {
    return (
      <Alert variant="warning" icon={AlertTriangle}>
        <AlertDescription>No leads to preview yet.</AlertDescription>
      </Alert>
    );
  }
  return (
    <ul className="flex flex-col divide-y divide-border rounded-md border border-border">
      {rows.map((row) => (
        <li key={row.record_id} className="flex flex-col gap-2 px-3 py-2">
          <button
            type="button"
            className="flex items-center gap-3 text-left text-body-sm"
            onClick={() => setOpenId(openId === row.record_id ? null : row.record_id)}
          >
            <span className="flex-1 truncate">
              <span className="font-medium text-foreground">{row.name ?? "Unnamed"}</span>
              {row.company_name && <span className="text-muted-foreground"> · {row.company_name}</span>}
            </span>
            {row.saved_score != null && (
              <span className="text-caption text-muted-foreground">now {Math.round(row.saved_score)} →</span>
            )}
            {row.status === "insufficient_data" ? (
              <span className="text-caption text-muted-foreground">not enough data</span>
            ) : (
              <IcpBadge score={row.score} band={row.band} />
            )}
          </button>
          {openId === row.record_id && <ScoreBreakdown rows={row.breakdown} />}
        </li>
      ))}
    </ul>
  );
}

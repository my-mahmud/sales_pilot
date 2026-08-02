import { Card } from "@/components/ui/card";
import { ArrowRight, Bot, Layers, Sparkles, XCircle, CheckCircle2, type IconComponent } from "@/icons";
import { RevealGroup, RevealItem } from "./reveal";
import { SectionHeading } from "./section-heading";

const ROWS: { icon: IconComponent; before: string; after: string }[] = [
  { icon: Bot, before: "Manual research", after: "AI Research" },
  { icon: Sparkles, before: "Generic templates", after: "Personalized AI emails" },
  { icon: ArrowRight, before: "Manual follow-up", after: "Automated sequences" },
  { icon: Layers, before: "Disconnected tools", after: "Unified platform" },
];

export function Comparison(): React.ReactElement {
  return (
    <section className="py-20 sm:py-28">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <SectionHeading eyebrow="Why SalesPilot AI" title="Built for how outbound should work today." />

        <div className="mt-14 grid grid-cols-1 gap-6 lg:grid-cols-2">
          <Card className="border-danger/10">
            <div className="mb-6 flex items-center gap-2">
              <span className="flex size-8 items-center justify-center rounded-md bg-danger/10 text-danger">
                <XCircle className="size-4" />
              </span>
              <h3 className="text-heading-5 font-semibold text-foreground">Traditional Sales</h3>
            </div>
            <RevealGroup className="flex flex-col gap-3">
              {ROWS.map((row) => (
                <RevealItem key={row.before}>
                  <div className="flex items-center gap-3 rounded-md bg-danger/5 px-4 py-3 text-body-sm text-muted-foreground">
                    <XCircle className="size-4 shrink-0 text-danger/70" />
                    {row.before}
                  </div>
                </RevealItem>
              ))}
            </RevealGroup>
          </Card>

          <Card className="border-primary/20 shadow-lg">
            <div className="mb-6 flex items-center gap-2">
              <span className="flex size-8 items-center justify-center rounded-md bg-primary/10 text-primary">
                <CheckCircle2 className="size-4" />
              </span>
              <h3 className="text-heading-5 font-semibold text-foreground">SalesPilot AI</h3>
            </div>
            <RevealGroup className="flex flex-col gap-3">
              {ROWS.map((row) => (
                <RevealItem key={row.after}>
                  <div className="flex items-center gap-3 rounded-md bg-primary/5 px-4 py-3 text-body-sm font-medium text-foreground">
                    <CheckCircle2 className="size-4 shrink-0 text-primary" />
                    {row.after}
                  </div>
                </RevealItem>
              ))}
            </RevealGroup>
          </Card>
        </div>
      </div>
    </section>
  );
}

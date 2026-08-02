import { Card } from "@/components/ui/card";
import {
  ArrowRight,
  Database,
  MailX,
  RefreshCw,
  Search,
  Sparkles,
  TrendingDown,
  type IconComponent,
} from "@/icons";
import { RevealGroup, RevealItem, Reveal } from "./reveal";
import { SectionHeading } from "./section-heading";

const PROBLEMS: { icon: IconComponent; title: string; description: string }[] = [
  {
    icon: Search,
    title: "Manual prospecting",
    description: "Reps burn hours a week hunting for the right contacts instead of selling.",
  },
  {
    icon: MailX,
    title: "Generic cold emails",
    description: "Copy-pasted templates read like spam and land straight in the trash.",
  },
  {
    icon: TrendingDown,
    title: "Low reply rates",
    description: "Untargeted outreach converts at a fraction of what personalized emails do.",
  },
  {
    icon: RefreshCw,
    title: "Manual follow-ups",
    description: "Leads go cold because nobody has time to follow up five times in a row.",
  },
  {
    icon: Database,
    title: "Stale CRM data",
    description: "Reps forget to log activity, so pipeline reporting is never trustworthy.",
  },
];

export function Problem(): React.ReactElement {
  return (
    <section className="py-20 sm:py-28">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          eyebrow="The problem"
          title="Outbound sales is broken."
          description="Most sales teams are stuck doing repetitive, low-leverage work — and pipeline suffers for it."
        />

        <RevealGroup className="mt-12 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-5">
          {PROBLEMS.map(({ icon: Icon, title, description }) => (
            <RevealItem key={title}>
              <Card className="flex h-full flex-col gap-3 border-danger/10">
                <span className="flex size-9 items-center justify-center rounded-md bg-danger/10 text-danger">
                  <Icon className="size-4" />
                </span>
                <div className="flex flex-col gap-1">
                  <h3 className="text-body-md font-semibold text-foreground">{title}</h3>
                  <p className="text-body-sm text-muted-foreground">{description}</p>
                </div>
              </Card>
            </RevealItem>
          ))}
        </RevealGroup>

        <Reveal delay={0.1} className="mt-12 flex justify-center">
          <div className="flex items-center gap-3 rounded-full border border-primary/20 bg-primary/10 px-5 py-3 text-body-md font-medium text-primary">
            <Sparkles className="size-4 shrink-0" />
            SalesPilot AI automates the entire workflow.
            <ArrowRight className="size-4 shrink-0" />
          </div>
        </Reveal>
      </div>
    </section>
  );
}

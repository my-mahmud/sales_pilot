import { Card } from "@/components/ui/card";
import {
  BarChart3,
  BookOpen,
  Building2,
  Database,
  Mail,
  RefreshCw,
  Target,
  Users,
  Workflow as WorkflowIcon,
  type IconComponent,
} from "@/icons";
import { RevealGroup, RevealItem } from "./reveal";
import { SectionHeading } from "./section-heading";

const FEATURES: { icon: IconComponent; title: string; description: string }[] = [
  {
    icon: Building2,
    title: "AI Company Research",
    description: "Deep, real-time research on every account — tech stack, funding, news, and hiring signals.",
  },
  {
    icon: Target,
    title: "Lead Scoring",
    description: "AI ranks every lead by intent and fit, so reps always work the hottest opportunities first.",
  },
  {
    icon: Mail,
    title: "AI Email Writer",
    description: "Generates uniquely personalized emails grounded in real prospect and company data.",
  },
  {
    icon: RefreshCw,
    title: "Follow-up Automation",
    description: "Adaptive multi-touch sequences that respond intelligently to opens, clicks, and replies.",
  },
  {
    icon: Database,
    title: "CRM Sync",
    description: "Two-way sync with HubSpot and Salesforce keeps every activity and field up to date.",
  },
  {
    icon: BarChart3,
    title: "Analytics Dashboard",
    description: "Track opens, replies, meetings, and pipeline value in one live, exportable view.",
  },
  {
    icon: WorkflowIcon,
    title: "Campaign Management",
    description: "Build, launch, and monitor multi-step outbound campaigns from a single workspace.",
  },
  {
    icon: BookOpen,
    title: "Knowledge Base",
    description: "Feed SalesPilot your playbooks and case studies so every email sounds like your best rep.",
  },
  {
    icon: Users,
    title: "Team Collaboration",
    description: "Shared inboxes, assignment rules, and role-based access keep the whole team in sync.",
  },
];

export function Features(): React.ReactElement {
  return (
    <section id="features" className="py-20 sm:py-28">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          eyebrow="Features"
          title="Everything your outbound engine needs."
          description="A complete, connected toolkit — not another point solution to bolt onto your stack."
        />

        <RevealGroup className="mt-14 grid grid-cols-1 gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {FEATURES.map(({ icon: Icon, title, description }) => (
            <RevealItem key={title}>
              <Card
                interactive
                className="group flex h-full flex-col gap-4 transition-transform duration-normal ease-standard hover:-translate-y-1"
              >
                <span className="flex size-11 items-center justify-center rounded-md bg-accent text-accent-foreground transition-colors duration-normal ease-standard group-hover:bg-primary group-hover:text-primary-foreground">
                  <Icon className="size-5" />
                </span>
                <div className="flex flex-col gap-1.5">
                  <h3 className="text-heading-5 font-semibold text-foreground">{title}</h3>
                  <p className="text-body-sm text-muted-foreground">{description}</p>
                </div>
              </Card>
            </RevealItem>
          ))}
        </RevealGroup>
      </div>
    </section>
  );
}

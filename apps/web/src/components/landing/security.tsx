import { Card } from "@/components/ui/card";
import {
  Building2,
  Globe,
  History,
  KeyRound,
  Lock,
  PlugZap,
  ShieldCheck,
  UserCog,
  Webhook,
  type IconComponent,
} from "@/icons";
import { RevealGroup, RevealItem } from "./reveal";
import { SectionHeading } from "./section-heading";

const ITEMS: { icon: IconComponent; title: string; description: string }[] = [
  { icon: UserCog, title: "Role-Based Access", description: "Granular permissions so reps, managers, and admins only see what they need." },
  { icon: Lock, title: "Encryption", description: "Data is encrypted in transit and at rest across every part of the platform." },
  { icon: History, title: "Audit Logs", description: "A full, exportable trail of every action taken across your workspace." },
  { icon: Building2, title: "Workspace Management", description: "Multiple teams, territories, and business units, cleanly separated." },
  { icon: PlugZap, title: "API Access", description: "A full REST API to build custom workflows on top of your data." },
  { icon: Webhook, title: "Webhooks", description: "Push real-time events into your own systems the moment they happen." },
  { icon: KeyRound, title: "SSO Ready", description: "Single sign-on support to fit straight into your existing identity provider." },
  { icon: Globe, title: "Reliable Infrastructure", description: "Built on redundant, monitored cloud infrastructure with regular backups." },
];

export function Security(): React.ReactElement {
  return (
    <section className="bg-muted/30 py-20 sm:py-28">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          eyebrow="Security & enterprise"
          title="Enterprise-ready from day one."
          description="The controls your IT and security teams expect, built into the core of the product."
        />

        <RevealGroup className="mt-14 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {ITEMS.map(({ icon: Icon, title, description }) => (
            <RevealItem key={title}>
              <Card className="flex h-full flex-col gap-3">
                <span className="flex size-10 items-center justify-center rounded-md bg-accent text-accent-foreground">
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

        <div className="mt-8 flex items-center justify-center gap-2 text-body-sm text-muted-foreground">
          <ShieldCheck className="size-4 text-primary" />
          Security practices designed around industry best practices.
        </div>
      </div>
    </section>
  );
}

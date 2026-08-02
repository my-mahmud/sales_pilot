import {
  Bot,
  Building2,
  Cloud,
  Globe,
  Layers,
  Linkedin,
  Mail,
  MessagesSquare,
  PlugZap,
  Users,
  Webhook,
  type IconComponent,
} from "@/icons";
import { Reveal } from "./reveal";

const INTEGRATIONS: { name: string; icon: IconComponent }[] = [
  { name: "Google Workspace", icon: Mail },
  { name: "Microsoft 365", icon: Building2 },
  { name: "HubSpot", icon: Layers },
  { name: "Salesforce", icon: Cloud },
  { name: "Apollo.io", icon: Users },
  { name: "LinkedIn", icon: Linkedin },
  { name: "Slack", icon: MessagesSquare },
  { name: "Notion", icon: Bot },
  { name: "Zapier", icon: PlugZap },
  { name: "OpenAI", icon: Bot },
  { name: "AWS", icon: Globe },
  { name: "Webhooks", icon: Webhook },
];

export function Trusted(): React.ReactElement {
  return (
    <section className="border-y border-border/60 bg-muted/30 py-12">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <Reveal className="mb-8 text-center">
          <p className="text-overline font-semibold uppercase tracking-wide text-muted-foreground">
            Integrates with the tools your team already uses
          </p>
        </Reveal>
        <Reveal
          delay={0.05}
          className="grid grid-cols-2 gap-x-6 gap-y-6 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6"
        >
          {INTEGRATIONS.map(({ name, icon: Icon }) => (
            <div
              key={name}
              className="flex items-center justify-center gap-2 rounded-md px-3 py-3 text-muted-foreground opacity-80 grayscale transition-all duration-normal ease-standard hover:opacity-100 hover:grayscale-0 hover:text-foreground"
            >
              <Icon className="size-4 shrink-0" />
              <span className="truncate text-body-sm font-medium">{name}</span>
            </div>
          ))}
        </Reveal>
      </div>
    </section>
  );
}

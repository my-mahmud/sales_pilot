"use client";

import Link from "next/link";
import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Switch } from "@/components/ui/switch";
import { Check, Rocket, Sparkles, Building2 } from "@/icons";
import { cn } from "@/lib/utils";
import { RevealGroup, RevealItem, Reveal } from "./reveal";
import { SectionHeading } from "./section-heading";

interface Plan {
  name: string;
  icon: typeof Rocket;
  monthly: number;
  description: string;
  features: string[];
  cta: string;
  highlighted?: boolean;
}

const PLANS: Plan[] = [
  {
    name: "Starter",
    icon: Rocket,
    monthly: 49,
    description: "For solo founders and small teams getting outbound off the ground.",
    features: [
      "Up to 500 leads / month",
      "AI email generation",
      "1 active campaign",
      "Basic lead scoring",
      "Email support",
    ],
    cta: "Start Free Trial",
  },
  {
    name: "Growth",
    icon: Sparkles,
    monthly: 149,
    description: "For growing sales teams that need full automation and reporting.",
    features: [
      "Up to 5,000 leads / month",
      "AI research + email writer",
      "Unlimited campaigns",
      "CRM sync (HubSpot, Salesforce)",
      "Advanced analytics dashboard",
      "Priority support",
    ],
    cta: "Start Free Trial",
    highlighted: true,
  },
  {
    name: "Enterprise",
    icon: Building2,
    monthly: 0,
    description: "For organizations that need custom scale, security, and controls.",
    features: [
      "Unlimited leads",
      "Custom AI knowledge base",
      "SSO & role-based access",
      "Dedicated onboarding",
      "API & webhook access",
      "Custom SLA",
    ],
    cta: "Book a Demo",
  },
];

export function Pricing(): React.ReactElement {
  const [annual, setAnnual] = useState(true);

  return (
    <section id="pricing" className="py-20 sm:py-28">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          eyebrow="Pricing"
          title="Simple pricing that scales with your pipeline."
          description="Start free. Upgrade as your outbound program grows — no long-term contracts required."
        />

        <Reveal delay={0.05} className="mt-8 flex items-center justify-center gap-3">
          <span className={cn("text-body-sm font-medium", !annual ? "text-foreground" : "text-muted-foreground")}>
            Monthly
          </span>
          <Switch checked={annual} onCheckedChange={setAnnual} aria-label="Toggle annual billing" />
          <span className={cn("text-body-sm font-medium", annual ? "text-foreground" : "text-muted-foreground")}>
            Annual
          </span>
          <Badge variant="success" size="sm">Save 20%</Badge>
        </Reveal>

        <RevealGroup className="mt-10 grid grid-cols-1 gap-6 lg:grid-cols-3 lg:items-start">
          {PLANS.map((plan) => {
            const price = annual ? Math.round(plan.monthly * 0.8) : plan.monthly;
            return (
              <RevealItem key={plan.name}>
                <Card
                  elevated={plan.highlighted}
                  className={cn(
                    "relative flex h-full flex-col gap-6",
                    plan.highlighted && "border-primary/40 lg:-translate-y-3",
                  )}
                >
                  {plan.highlighted && (
                    <Badge variant="primary" className="absolute -top-3 left-1/2 -translate-x-1/2">
                      Most popular
                    </Badge>
                  )}

                  <div className="flex flex-col gap-3">
                    <span
                      className={cn(
                        "flex size-10 items-center justify-center rounded-md",
                        plan.highlighted ? "bg-primary text-primary-foreground" : "bg-accent text-accent-foreground",
                      )}
                    >
                      <plan.icon className="size-5" />
                    </span>
                    <h3 className="text-heading-4 font-semibold text-foreground">{plan.name}</h3>
                    <p className="text-body-sm text-muted-foreground">{plan.description}</p>
                  </div>

                  <div className="flex items-baseline gap-1">
                    {plan.monthly > 0 ? (
                      <>
                        <span className="font-display text-display-sm font-semibold text-foreground">${price}</span>
                        <span className="text-body-sm text-muted-foreground">/ month</span>
                      </>
                    ) : (
                      <span className="font-display text-display-sm font-semibold text-foreground">Custom</span>
                    )}
                  </div>

                  <ul className="flex flex-1 flex-col gap-2.5">
                    {plan.features.map((feature) => (
                      <li key={feature} className="flex items-start gap-2 text-body-sm text-foreground">
                        <Check className="mt-0.5 size-4 shrink-0 text-primary" />
                        {feature}
                      </li>
                    ))}
                  </ul>

                  <Button
                    variant={plan.highlighted ? "primary" : "outline"}
                    size="lg"
                    fullWidth
                    asChild
                  >
                    <Link href={plan.monthly > 0 ? "/register" : "#faq"}>{plan.cta}</Link>
                  </Button>
                </Card>
              </RevealItem>
            );
          })}
        </RevealGroup>
      </div>
    </section>
  );
}

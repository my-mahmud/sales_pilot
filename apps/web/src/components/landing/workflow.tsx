"use client";

import { motion } from "framer-motion";
import { Card } from "@/components/ui/card";
import {
  Building2,
  CalendarDays,
  Database,
  Mail,
  RefreshCw,
  Search,
  Target,
  Upload,
  type IconComponent,
} from "@/icons";
import { fadeInUp } from "@/motion/variants";
import { cn } from "@/lib/utils";
import { SectionHeading } from "./section-heading";

const STEPS: { icon: IconComponent; title: string; description: string }[] = [
  { icon: Upload, title: "Upload Leads", description: "Import a CSV or connect a source — SalesPilot takes it from there." },
  { icon: Search, title: "AI Research", description: "Agents crawl the web, LinkedIn, and news for real-time context on every lead." },
  { icon: Building2, title: "Company Profile", description: "A structured profile is built: industry, size, tech stack, recent funding." },
  { icon: Target, title: "Pain Point Detection", description: "AI identifies the specific pain points your product actually solves." },
  { icon: Mail, title: "Email Generation", description: "A uniquely personalized email is drafted for every single prospect." },
  { icon: RefreshCw, title: "Automatic Follow-up", description: "Multi-step sequences adapt in tone based on engagement signals." },
  { icon: CalendarDays, title: "Meeting Booking", description: "Replies are triaged and qualified meetings land straight on the calendar." },
  { icon: Database, title: "CRM Update", description: "Every touchpoint is logged automatically — no rep data entry required." },
];

export function Workflow(): React.ReactElement {
  return (
    <section id="how-it-works" className="py-20 sm:py-28">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          eyebrow="How it works"
          title="From cold list to booked meeting — fully automated."
          description="One continuous AI workflow replaces a dozen manual steps in your outbound process."
        />

        <div className="relative mt-16">
          <div
            aria-hidden="true"
            className="absolute left-5 top-0 h-full w-px bg-gradient-to-b from-primary/40 via-border to-transparent sm:left-1/2 sm:-translate-x-1/2"
          />

          <ol className="flex flex-col gap-10">
            {STEPS.map((step, index) => {
              const isEven = index % 2 === 1;
              return (
                <motion.li
                  key={step.title}
                  initial="hidden"
                  whileInView="visible"
                  viewport={{ once: true, margin: "-80px" }}
                  variants={fadeInUp}
                  className={cn(
                    "relative flex items-start gap-5 pl-14 sm:w-1/2 sm:pl-0",
                    isEven ? "sm:ml-auto sm:pl-14" : "sm:pr-14 sm:text-right",
                  )}
                >
                  <span
                    className={cn(
                      "absolute left-0 flex size-10 shrink-0 items-center justify-center rounded-full border-2 border-primary/30 bg-card text-primary shadow-card sm:left-auto",
                      isEven ? "sm:-left-5" : "sm:-right-5",
                    )}
                  >
                    <step.icon className="size-4" />
                  </span>

                  <Card
                    interactive
                    className={cn("w-full transition-transform duration-normal ease-standard hover:-translate-y-1", isEven ? "sm:text-left" : "sm:text-right")}
                  >
                    <div className={cn("mb-2 flex items-center gap-2", isEven ? "" : "sm:flex-row-reverse")}>
                      <span className="text-caption font-semibold text-primary">Step {index + 1}</span>
                    </div>
                    <h3 className="text-heading-5 font-semibold text-foreground">{step.title}</h3>
                    <p className="mt-1.5 text-body-sm text-muted-foreground">{step.description}</p>
                  </Card>
                </motion.li>
              );
            })}
          </ol>
        </div>
      </div>
    </section>
  );
}

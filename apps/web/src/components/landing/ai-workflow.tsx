"use client";

import { motion } from "framer-motion";
import {
  ArrowRight,
  CalendarDays,
  Database,
  Mail,
  MessagesSquare,
  RefreshCw,
  Search,
  Sparkles,
  Users,
  type IconComponent,
} from "@/icons";
import { SectionHeading } from "./section-heading";

const NODES: { icon: IconComponent; label: string }[] = [
  { icon: Users, label: "Lead" },
  { icon: Search, label: "Research" },
  { icon: Sparkles, label: "Insights" },
  { icon: Mail, label: "Email" },
  { icon: RefreshCw, label: "Follow-up" },
  { icon: MessagesSquare, label: "Reply" },
  { icon: CalendarDays, label: "Meeting" },
  { icon: Database, label: "CRM" },
];

export function AiWorkflow(): React.ReactElement {
  return (
    <section className="bg-muted/30 py-20 sm:py-28">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <SectionHeading
          eyebrow="Under the hood"
          title="One AI pipeline, running on autopilot."
          description="Every lead flows through the same continuous loop — with a human only ever a click away."
        />

        <div className="mt-16 overflow-x-auto pb-4">
          <div className="mx-auto flex min-w-max items-center justify-center gap-1 px-2 sm:min-w-0 sm:flex-wrap sm:gap-2">
            {NODES.map((node, index) => (
              <div key={node.label} className="flex items-center gap-1 sm:gap-2">
                <motion.div
                  initial={{ opacity: 0, scale: 0.85 }}
                  whileInView={{ opacity: 1, scale: 1 }}
                  viewport={{ once: true, margin: "-60px" }}
                  transition={{ duration: 0.35, delay: index * 0.07, ease: [0.2, 0, 0, 1] }}
                  className="flex flex-col items-center gap-2"
                >
                  <span className="flex size-14 items-center justify-center rounded-full border border-primary/20 bg-card text-primary shadow-card sm:size-16">
                    <node.icon className="size-5 sm:size-6" />
                  </span>
                  <span className="text-caption font-medium text-muted-foreground">{node.label}</span>
                </motion.div>

                {index < NODES.length - 1 && (
                  <motion.div
                    initial={{ opacity: 0 }}
                    whileInView={{ opacity: 1 }}
                    viewport={{ once: true }}
                    transition={{ duration: 0.3, delay: index * 0.07 + 0.15 }}
                    className="relative -mt-6 h-px w-6 overflow-hidden bg-border sm:w-10"
                  >
                    <motion.span
                      className="absolute inset-y-0 left-0 w-1/2 bg-primary"
                      animate={{ x: ["-100%", "200%"] }}
                      transition={{ duration: 1.8, repeat: Infinity, ease: "linear", delay: index * 0.15 }}
                    />
                    <ArrowRight className="absolute -right-1 -top-[7px] size-3.5 text-muted-foreground" />
                  </motion.div>
                )}
              </div>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}

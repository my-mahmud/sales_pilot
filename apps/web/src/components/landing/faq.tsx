import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";
import { Reveal } from "./reveal";
import { SectionHeading } from "./section-heading";

const FAQS = [
  {
    question: "How does AI personalize emails?",
    answer:
      "SalesPilot AI combines real-time company research, prospect role context, and your own product knowledge base to draft emails grounded in facts specific to each lead — not just merge fields dropped into a template.",
  },
  {
    question: "Can I connect Gmail?",
    answer:
      "Yes. Connect your Google Workspace account in a few clicks to send, receive, and track email directly from SalesPilot AI while keeping your normal sender identity.",
  },
  {
    question: "Does it support Outlook?",
    answer:
      "Yes, Microsoft 365 and Outlook are fully supported alongside Google Workspace, including shared mailbox and delegated-send configurations.",
  },
  {
    question: "Which CRMs are supported?",
    answer:
      "SalesPilot AI has native two-way sync with HubSpot and Salesforce today, with more CRM integrations on the roadmap. Webhooks and our API cover anything else.",
  },
  {
    question: "Can I upload a CSV?",
    answer:
      "Yes. Upload a CSV of leads or accounts and SalesPilot AI will automatically enrich, research, and score every record before it enters a campaign.",
  },
  {
    question: "Can teams collaborate?",
    answer:
      "Absolutely — shared inboxes, campaign ownership, assignment rules, and role-based permissions are built in so your whole team works from one workspace.",
  },
  {
    question: "How secure is my data?",
    answer:
      "Your data is encrypted in transit and at rest, access is governed by role-based permissions, and every action is captured in an audit log. See our Security & Enterprise section for details.",
  },
  {
    question: "Can I use my own AI model?",
    answer:
      "Enterprise plans support bringing your own model configuration for teams with specific compliance or data-residency requirements. Reach out and we'll walk through the options.",
  },
];

export function Faq(): React.ReactElement {
  return (
    <section id="faq" className="py-20 sm:py-28">
      <div className="mx-auto max-w-4xl px-4 sm:px-6 lg:px-8">
        <SectionHeading eyebrow="FAQ" title="Frequently asked questions." />

        <Reveal delay={0.05} className="mt-12">
          <Accordion type="single" collapsible className="w-full">
            {FAQS.map((faq, index) => (
              <AccordionItem key={faq.question} value={`item-${index}`}>
                <AccordionTrigger className="text-body-lg">{faq.question}</AccordionTrigger>
                <AccordionContent className="text-body-md">{faq.answer}</AccordionContent>
              </AccordionItem>
            ))}
          </Accordion>
        </Reveal>
      </div>
    </section>
  );
}

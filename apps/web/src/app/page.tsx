import type { Metadata } from "next";
import { AiWorkflow } from "@/components/landing/ai-workflow";
import { Analytics } from "@/components/landing/analytics";
import { Comparison } from "@/components/landing/comparison";
import { Cta } from "@/components/landing/cta";
import { Faq } from "@/components/landing/faq";
import { Features } from "@/components/landing/features";
import { Footer } from "@/components/landing/footer";
import { Hero } from "@/components/landing/hero";
import { Navbar } from "@/components/landing/navbar";
import { Pricing } from "@/components/landing/pricing";
import { Problem } from "@/components/landing/problem";
import { Security } from "@/components/landing/security";
import { Showcase } from "@/components/landing/showcase";
import { Trusted } from "@/components/landing/trusted";
import { Workflow } from "@/components/landing/workflow";

const TITLE = "SalesPilot AI — Your AI Sales Team That Never Sleeps";
const DESCRIPTION =
  "SalesPilot AI researches prospects, discovers company pain points, writes highly personalized emails, follows up automatically, and updates your CRM — so your team can focus on closing deals.";

export const metadata: Metadata = {
  title: TITLE,
  description: DESCRIPTION,
  keywords: [
    "AI sales platform",
    "AI SDR",
    "sales automation",
    "AI email personalization",
    "outbound sales software",
    "lead scoring AI",
    "CRM sync",
  ],
  alternates: {
    canonical: "/",
  },
  openGraph: {
    title: TITLE,
    description: DESCRIPTION,
    type: "website",
    siteName: "SalesPilot AI",
  },
  twitter: {
    card: "summary_large_image",
    title: TITLE,
    description: DESCRIPTION,
  },
};

const STRUCTURED_DATA = {
  "@context": "https://schema.org",
  "@type": "SoftwareApplication",
  name: "SalesPilot AI",
  applicationCategory: "BusinessApplication",
  operatingSystem: "Web",
  description: DESCRIPTION,
  offers: {
    "@type": "Offer",
    price: "49",
    priceCurrency: "USD",
  },
};

export default function Home(): React.ReactElement {
  return (
    <>
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(STRUCTURED_DATA) }}
      />
      <div className="flex min-h-screen flex-col">
        <Navbar />
        <main className="flex-1">
          <Hero />
          <Trusted />
          <Problem />
          <Workflow />
          <Features />
          <Showcase />
          <AiWorkflow />
          <Analytics />
          <Comparison />
          <Security />
          <Pricing />
          <Faq />
          <Cta />
        </main>
        <Footer />
      </div>
    </>
  );
}

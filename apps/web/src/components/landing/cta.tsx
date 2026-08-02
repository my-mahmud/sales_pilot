import Link from "next/link";
import { Button } from "@/components/ui/button";
import { ArrowRight, Sparkles } from "@/icons";
import { Reveal } from "./reveal";

export function Cta(): React.ReactElement {
  return (
    <section className="relative overflow-hidden py-20 sm:py-28">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <Reveal>
          <div className="relative overflow-hidden rounded-lg bg-primary px-6 py-16 text-center shadow-modal sm:px-16 sm:py-20">
            <div aria-hidden="true" className="pointer-events-none absolute inset-0">
              <div className="absolute -left-24 -top-24 size-72 rounded-full bg-white/10 blur-3xl" />
              <div className="absolute -bottom-24 -right-24 size-72 rounded-full bg-white/10 blur-3xl" />
            </div>

            <div className="relative mx-auto flex max-w-2xl flex-col items-center gap-6">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-primary-foreground/30 bg-primary-foreground/10 px-3 py-1 text-overline font-semibold uppercase text-primary-foreground">
                <Sparkles className="size-3.5" />
                Get started in minutes
              </span>
              <h2 className="text-balance font-display text-display-sm font-semibold text-primary-foreground sm:text-display-md">
                Let AI handle your outbound sales.
              </h2>
              <p className="max-w-lg text-balance text-body-lg text-primary-foreground/85">
                Join hundreds of revenue teams who&apos;ve replaced manual prospecting with a fully
                automated AI sales workflow.
              </p>
              <div className="flex flex-col gap-3 sm:flex-row">
                <Button size="lg" variant="secondary" className="bg-primary-foreground text-primary hover:bg-primary-foreground/90" asChild>
                  <Link href="/register">
                    Start Free Trial
                    <ArrowRight className="size-4" />
                  </Link>
                </Button>
                <Button
                  size="lg"
                  variant="outline"
                  className="border-primary-foreground/40 bg-transparent text-primary-foreground hover:bg-primary-foreground/10"
                  asChild
                >
                  <Link href="#how-it-works">Book Demo</Link>
                </Button>
              </div>
            </div>
          </div>
        </Reveal>
      </div>
    </section>
  );
}

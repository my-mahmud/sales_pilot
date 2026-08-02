import type { ReactNode } from "react";
import { cn } from "@/lib/utils";
import { Reveal } from "./reveal";

export interface SectionHeadingProps {
  eyebrow?: string;
  title: ReactNode;
  description?: ReactNode;
  align?: "center" | "left";
  className?: string;
}

/** Shared eyebrow + display title + description block used to open every landing section. */
export function SectionHeading({
  eyebrow,
  title,
  description,
  align = "center",
  className,
}: SectionHeadingProps): React.ReactElement {
  return (
    <Reveal
      className={cn(
        "flex flex-col gap-4",
        align === "center" ? "items-center text-center" : "items-start text-left",
        className,
      )}
    >
      {eyebrow && (
        <span className="inline-flex items-center gap-1.5 rounded-full border border-primary/20 bg-primary/10 px-3 py-1 text-overline font-semibold uppercase text-primary">
          {eyebrow}
        </span>
      )}
      <h2
        className={cn(
          "text-balance font-display text-display-sm font-semibold text-foreground sm:text-display-md",
          align === "center" && "max-w-2xl",
        )}
      >
        {title}
      </h2>
      {description && (
        <p className={cn("text-balance text-body-lg text-muted-foreground", align === "center" ? "max-w-2xl" : "max-w-xl")}>
          {description}
        </p>
      )}
    </Reveal>
  );
}

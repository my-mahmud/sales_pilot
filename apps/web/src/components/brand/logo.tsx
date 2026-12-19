import logoMark from "@/logo.png";
import { Send } from "@/icons";
import { cn } from "@/lib/utils";

const SIZES = {
  sm: { mark: 22, glyph: "size-7 rounded-md", icon: "size-3.5", text: "text-body-md" },
  md: { mark: 28, glyph: "size-8 rounded-lg", icon: "size-4", text: "text-heading-6" },
  lg: { mark: 40, glyph: "size-9 rounded-lg", icon: "size-[18px]", text: "text-heading-4" },
} as const;

export interface LogoProps {
  size?: keyof typeof SIZES;
  showWordmark?: boolean;
  /** `image` uses `src/logo.png`; `glyph` draws the paper-plane mark in the brand color (used on the navy sidebar). */
  variant?: "image" | "glyph";
  /** `inverse` sets the wordmark in white, for dark surfaces such as the sidebar. */
  tone?: "default" | "inverse";
  className?: string;
}

/** The SalesPilot brand mark with an optional wordmark. Use everywhere branding appears — sidebar, auth pages, header. */
export function Logo({
  size = "md",
  showWordmark = true,
  variant = "image",
  tone = "default",
  className,
}: LogoProps): React.ReactElement {
  const s = SIZES[size];

  return (
    <span className={cn("inline-flex items-center gap-2.5", className)}>
      {variant === "glyph" ? (
        <span
          className={cn(
            "flex shrink-0 items-center justify-center bg-gradient-to-br from-primary to-primary-hover text-primary-foreground shadow-[0_6px_14px_-6px_hsl(var(--primary)/0.8)]",
            s.glyph,
          )}
          aria-hidden={showWordmark ? true : undefined}
          role={showWordmark ? undefined : "img"}
          aria-label={showWordmark ? undefined : "SalesPilot"}
        >
          <Send className={cn(s.icon, "-translate-x-px translate-y-px")} strokeWidth={2.2} />
        </span>
      ) : (
        /* eslint-disable-next-line @next/next/no-img-element -- statically imported local asset; no benefit from next/image's runtime optimizer here */
        <img
          src={logoMark.src}
          alt={showWordmark ? "" : "SalesPilot"}
          width={s.mark}
          height={s.mark}
          className="shrink-0"
        />
      )}
      {showWordmark && (
        <span
          className={cn(
            "font-sans font-bold tracking-tight",
            tone === "inverse" ? "text-sidebar-foreground" : "text-foreground",
            s.text,
          )}
        >
          SalesPilot
        </span>
      )}
    </span>
  );
}

import Link from "next/link";
import type { ReactNode } from "react";
import { AuthIllustration } from "@/components/brand/auth-illustration";
import { Logo } from "@/components/brand/logo";

export interface AuthCardProps {
  title: string;
  description?: string;
  children: ReactNode;
  footer?: ReactNode;
}

/**
 * Full-page chrome for every auth screen: a floating split card with a
 * brand hero panel on the left (hidden on mobile) and the title/description/
 * form/footer on the right.
 */
export function AuthCard({ title, description, children, footer }: AuthCardProps): React.ReactElement {
  return (
    <div className="flex min-h-screen w-full items-center justify-center bg-primary/10 p-4">
      <div className="grid w-full max-w-4xl overflow-hidden rounded-3xl bg-card shadow-xl md:grid-cols-2">
        <div className="relative hidden flex-col items-center justify-between gap-6 bg-gradient-to-br from-primary to-primary-hover p-10 text-primary-foreground md:flex">
          <AuthIllustration className="mt-6 h-auto w-full max-w-[220px] text-primary-foreground" />
          <p className="text-center text-body-sm text-primary-foreground/80">
            Sign in to your account to get the full experience
          </p>
        </div>

        <div className="flex flex-col justify-center gap-6 p-8 sm:p-10">
          <Link href="/" className="self-start">
            <Logo size="lg" />
          </Link>
          <div className="flex flex-col gap-1">
            <p className="text-body-sm font-medium text-muted-foreground">Hello!</p>
            <h1 className="text-heading-3 font-semibold text-foreground">{title}</h1>
            {description && <p className="text-body-sm text-muted-foreground">{description}</p>}
          </div>
          {children}
          {footer && <div className="text-body-sm text-muted-foreground">{footer}</div>}
        </div>
      </div>
    </div>
  );
}

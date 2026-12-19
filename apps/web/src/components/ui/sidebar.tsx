"use client";

import { Slot } from "@radix-ui/react-slot";
import { AnimatePresence, motion } from "framer-motion";
import Link from "next/link";
import {
  createContext,
  useContext,
  useEffect,
  useState,
  type ComponentPropsWithoutRef,
  type ReactNode,
} from "react";
import { ChevronDown, PanelLeftClose, PanelLeft, type IconComponent } from "@/icons";
import { useBreakpoint } from "@/hooks/use-media-query";
import { cn } from "@/lib/utils";
import { duration, easing } from "@/motion/tokens";
import { Tooltip, TooltipContent, TooltipTrigger } from "./tooltip";

const EXPANDED_WIDTH = 256;
const COLLAPSED_WIDTH = 76;

/** One spring for the active pill so it glides between items instead of jumping. */
const PILL_TRANSITION = { type: "spring", stiffness: 520, damping: 42, mass: 0.9 } as const;

interface SidebarContextValue {
  isCollapsed: boolean;
  toggle: () => void;
  isDesktop: boolean;
}

const SidebarContext = createContext<SidebarContextValue | null>(null);

function useSidebarContext(): SidebarContextValue {
  const context = useContext(SidebarContext);
  if (!context) throw new Error("Sidebar components must be used within <SidebarProvider>.");
  return context;
}

export interface SidebarProviderProps {
  children: ReactNode;
  defaultCollapsed?: boolean;
}

export function SidebarProvider({ children, defaultCollapsed = false }: SidebarProviderProps): React.ReactElement {
  const [isCollapsed, setIsCollapsed] = useState(defaultCollapsed);
  const isDesktop = useBreakpoint("lg");

  return (
    <SidebarContext.Provider
      value={{ isCollapsed: isDesktop ? isCollapsed : false, toggle: () => setIsCollapsed((c) => !c), isDesktop }}
    >
      <div className="flex min-h-screen w-full">{children}</div>
    </SidebarContext.Provider>
  );
}

export function Sidebar({ className, children }: { className?: string; children: ReactNode }): React.ReactElement {
  const { isCollapsed, isDesktop } = useSidebarContext();

  return (
    <motion.aside
      animate={{ width: isDesktop ? (isCollapsed ? COLLAPSED_WIDTH : EXPANDED_WIDTH) : EXPANDED_WIDTH }}
      transition={{ duration: duration.normal, ease: easing.standard }}
      className={cn(
        // Deep navy rail in both themes; dark mode adds a hairline so it
        // doesn't melt into the equally dark canvas.
        "sticky top-0 z-40 flex h-screen shrink-0 flex-col overflow-hidden bg-sidebar text-sidebar-foreground dark:border-r dark:border-sidebar-border",
        !isDesktop && "hidden",
        className,
      )}
    >
      {children}
    </motion.aside>
  );
}

export function SidebarHeader({ className, children }: { className?: string; children: ReactNode }): React.ReactElement {
  return <div className={cn("flex h-20 shrink-0 items-center gap-2 px-5", className)}>{children}</div>;
}

export function SidebarContent({ className, children }: { className?: string; children: ReactNode }): React.ReactElement {
  return <div className={cn("scrollbar-hidden flex-1 overflow-y-auto px-3 pb-4", className)}>{children}</div>;
}

export function SidebarFooter({ className, children }: { className?: string; children: ReactNode }): React.ReactElement {
  return <div className={cn("flex shrink-0 flex-col gap-3 border-t border-sidebar-border p-3", className)}>{children}</div>;
}

export function SidebarNav({ className, children }: { className?: string; children: ReactNode }): React.ReactElement {
  return <nav className={cn("flex flex-col gap-1", className)}>{children}</nav>;
}

export function SidebarNavGroup({ className, children }: { className?: string; children: ReactNode }): React.ReactElement {
  return <div className={cn("flex flex-col gap-1 py-2", className)}>{children}</div>;
}

export function SidebarNavGroupLabel({ children }: { children: ReactNode }): React.ReactElement {
  const { isCollapsed } = useSidebarContext();
  if (isCollapsed) return <div className="my-2 h-px bg-sidebar-border" aria-hidden="true" />;
  return <div className="px-3 pb-1 pt-3 text-caption font-medium text-sidebar-muted">{children}</div>;
}

/** The filled indigo pill behind the active item. Shares one `layoutId`, so it slides between items. */
function ActivePill(): React.ReactElement {
  return (
    <motion.span
      layoutId="sidebar-active-pill"
      transition={PILL_TRANSITION}
      aria-hidden="true"
      className="absolute inset-0 rounded-md bg-primary shadow-[0_6px_16px_-6px_hsl(var(--primary)/0.7)]"
    />
  );
}

const itemBase = cn(
  "group relative flex h-11 items-center gap-3 rounded-md px-3 text-body-md font-medium transition-colors duration-fast ease-standard",
  "focus-visible:!outline-none focus-visible:ring-2 focus-visible:ring-sidebar-ring focus-visible:ring-offset-0",
);
const itemIdle = "text-sidebar-foreground/80 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground";
const itemActive = "text-primary-foreground";

/** Small pill shown at the end of a nav row: a count (`12`) or a label (`New`). */
export function SidebarBadge({ children, tone = "primary" }: { children: ReactNode; tone?: "primary" | "soft" }): React.ReactElement {
  return (
    <span
      className={cn(
        "relative z-10 inline-flex h-5 min-w-5 items-center justify-center rounded-full px-2 text-caption font-semibold leading-none tabular-nums",
        tone === "primary" ? "bg-primary text-primary-foreground" : "bg-primary/25 text-sidebar-foreground",
      )}
    >
      {children}
    </span>
  );
}

export interface SidebarNavItemProps extends Omit<ComponentPropsWithoutRef<"a">, "href"> {
  icon: IconComponent;
  label: string;
  href: string;
  isActive?: boolean;
  badge?: ReactNode;
  asChild?: boolean;
}

export function SidebarNavItem({
  icon: Icon,
  label,
  href,
  isActive,
  badge,
  asChild,
  className,
  ...props
}: SidebarNavItemProps): React.ReactElement {
  const { isCollapsed } = useSidebarContext();
  // Client-side navigation is the point of an SPA sidebar — a raw <a> here
  // would force a full browser reload on every nav click, so the
  // non-`asChild` path renders next/link instead of a plain anchor.
  const Comp = asChild ? Slot : Link;

  const content = (
    <Comp
      href={href}
      aria-current={isActive ? "page" : undefined}
      className={cn(itemBase, isActive ? itemActive : itemIdle, isCollapsed && "justify-center px-0", className)}
      {...props}
    >
      {isActive && <ActivePill />}
      <Icon className="relative z-10 size-5 shrink-0" strokeWidth={1.8} />
      {!isCollapsed && <span className="relative z-10 flex-1 truncate">{label}</span>}
      {!isCollapsed && badge}
    </Comp>
  );

  if (!isCollapsed) return content;

  return (
    <Tooltip delayDuration={300}>
      <TooltipTrigger asChild>{content}</TooltipTrigger>
      <TooltipContent side="right">{label}</TooltipContent>
    </Tooltip>
  );
}

export interface SidebarNavCollapsibleItem {
  href: string;
  label: string;
  icon: IconComponent;
  isActive: boolean;
}

export interface SidebarNavCollapsibleProps {
  icon: IconComponent;
  label: string;
  items: SidebarNavCollapsibleItem[];
  /** Whether any child route is currently active — drives the parent's active styling and the initial open state. */
  isActiveGroup: boolean;
  /** Optional trailing pill on the group row, such as `New`. */
  badge?: ReactNode;
  /** Fired when a child link (or, collapsed, the group itself) is clicked — closes the mobile slide-over nav. */
  onNavigate?: () => void;
  className?: string;
}

/** A sidebar nav item that expands in place to reveal sub-routes (e.g. Settings -> Profile/Security/Organization)
 * instead of pushing them into a separate in-page sidebar. Auto-opens when one of its children is the active route;
 * collapsed (icon-only) sidebar mode skips the expand affordance and just links straight to the first child. */
export function SidebarNavCollapsible({
  icon: Icon,
  label,
  items,
  isActiveGroup,
  badge,
  onNavigate,
  className,
}: SidebarNavCollapsibleProps): React.ReactElement {
  const { isCollapsed } = useSidebarContext();
  const [isOpen, setIsOpen] = useState(isActiveGroup);

  useEffect(() => {
    if (isActiveGroup) setIsOpen(true);
  }, [isActiveGroup]);

  if (isCollapsed) {
    const first = items[0];
    const content = (
      <Link
        href={first ? first.href : "#"}
        aria-current={isActiveGroup ? "page" : undefined}
        onClick={onNavigate}
        className={cn(itemBase, "justify-center px-0", isActiveGroup ? itemActive : itemIdle, className)}
      >
        {isActiveGroup && <ActivePill />}
        <Icon className="relative z-10 size-5 shrink-0" strokeWidth={1.8} />
      </Link>
    );
    return (
      <Tooltip delayDuration={300}>
        <TooltipTrigger asChild>{content}</TooltipTrigger>
        <TooltipContent side="right">{label}</TooltipContent>
      </Tooltip>
    );
  }

  return (
    <div className={className}>
      <button
        type="button"
        onClick={() => setIsOpen((open) => !open)}
        aria-expanded={isOpen}
        className={cn(itemBase, "w-full", isActiveGroup ? "text-sidebar-accent-foreground hover:bg-sidebar-accent" : itemIdle)}
      >
        <Icon className="size-5 shrink-0" strokeWidth={1.8} />
        <span className="flex-1 truncate text-left">{label}</span>
        {badge}
        <ChevronDown
          className={cn(
            "size-4 shrink-0 text-sidebar-muted transition-transform duration-fast ease-standard",
            isOpen && "rotate-180",
          )}
        />
      </button>
      <AnimatePresence initial={false}>
        {isOpen && (
          <motion.div
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: duration.normal, ease: easing.emphasized }}
            className="overflow-hidden"
          >
            <div className="ml-[22px] flex flex-col gap-0.5 border-l border-sidebar-border py-1 pl-3">
              {items.map((item) => (
                <Link
                  key={item.href}
                  href={item.href}
                  aria-current={item.isActive ? "page" : undefined}
                  onClick={onNavigate}
                  className={cn(
                    "relative flex h-9 items-center gap-2.5 rounded-md px-3 text-body-sm font-medium transition-colors duration-fast ease-standard",
                    "focus-visible:!outline-none focus-visible:ring-2 focus-visible:ring-sidebar-ring focus-visible:ring-offset-0",
                    item.isActive ? itemActive : itemIdle,
                  )}
                >
                  {item.isActive && <ActivePill />}
                  <item.icon className="relative z-10 size-4 shrink-0" strokeWidth={1.8} />
                  <span className="relative z-10 truncate">{item.label}</span>
                </Link>
              ))}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

export function SidebarTrigger({ className }: { className?: string }): React.ReactElement {
  const { isCollapsed, toggle } = useSidebarContext();

  return (
    <button
      type="button"
      onClick={toggle}
      aria-label={isCollapsed ? "Expand sidebar" : "Collapse sidebar"}
      className={cn(
        "flex size-8 items-center justify-center rounded-md text-sidebar-muted transition-colors hover:bg-sidebar-accent hover:text-sidebar-accent-foreground",
        "focus-visible:!outline-none focus-visible:ring-2 focus-visible:ring-sidebar-ring",
        className,
      )}
    >
      <AnimatePresence mode="wait" initial={false}>
        <motion.span
          key={isCollapsed ? "collapsed" : "expanded"}
          initial={{ opacity: 0, rotate: -90 }}
          animate={{ opacity: 1, rotate: 0 }}
          exit={{ opacity: 0, rotate: 90 }}
          transition={{ duration: duration.fast }}
          className="flex"
        >
          {isCollapsed ? <PanelLeft className="size-4" /> : <PanelLeftClose className="size-4" />}
        </motion.span>
      </AnimatePresence>
    </button>
  );
}

export function useSidebar(): SidebarContextValue {
  return useSidebarContext();
}

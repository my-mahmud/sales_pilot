"use client";

import { LayoutGroup } from "framer-motion";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useTheme } from "next-themes";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import {
  BarChart3,
  Bell,
  Bot,
  Briefcase,
  Building2,
  CalendarDays,
  ChevronsUpDown,
  ContactRound,
  CreditCard,
  // FileText, (used by a hidden nav item)
  Filter,
  // GitMerge, (used by a hidden nav item)
  // History, (used by a hidden nav item)
  // Inbox, (used by a hidden nav item)
  LayoutDashboard,
  LayoutTemplate,
  ListChecks,
  LogOut,
  MailCheck,
  Menu,
  MessagesSquare,
  Moon,
  Plus,
  Rocket,
  Search,
  Send,
  Settings,
  Settings2,
  Shield,
  // Sparkles, (used by a hidden nav item)
  Sun,
  Target,
  Upload,
  User as UserIcon,
  Users,
  type IconComponent,
} from "@/icons";
import { Logo } from "@/components/brand/logo";
import { Avatar } from "@/components/ui/avatar";
import { CommandPalette, useCommandPalette, type CommandPaletteGroup } from "@/components/ui/command-palette";
import { Drawer, DrawerContent, DrawerTitle } from "@/components/ui/drawer";
import { VisuallyHidden } from "@/components/ui/visually-hidden";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { IconButton } from "@/components/ui/icon-button";
import { AppLayout } from "@/components/layout/app-layout";
import {
  Sidebar,
  SidebarBadge,
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
  SidebarNav,
  SidebarNavCollapsible,
  SidebarNavItem,
} from "@/components/ui/sidebar";
import { TopNav } from "@/components/ui/top-nav";
import { useAuth } from "@/features/auth/hooks/use-auth";
// import { SidebarPlanCard } from "@/features/billing/components/sidebar-plan-card";
import { useConversations } from "@/features/inbox/hooks/use-conversations";
import { useMarkAllNotificationsRead, useMarkNotificationRead } from "@/features/notifications/hooks/use-notification-mutations";
import { useNotifications } from "@/features/notifications/hooks/use-notifications";
import { useUnreadNotificationCount } from "@/features/notifications/hooks/use-unread-notification-count";
import type { NotificationResponse } from "@/features/notifications/types";
import { cn, getInitials } from "@/lib/utils";

type NavLink = { href: string; label: string; icon: IconComponent; prefix?: boolean };
type NavEntry = NavLink | { label: string; icon: IconComponent; badge?: string; prefix?: boolean; items: NavLink[] };

// Order follows a rep's day: the dashboard, then outreach (campaigns, leads,
// replies), then the people and data behind it, then tools and settings.
const navigation: NavEntry[] = [
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { href: "/campaigns", label: "Campaigns", icon: Send, prefix: true },
  { href: "/leads", label: "Leads", icon: Users, prefix: true },
  { href: "/inbox", label: "Inbox", icon: MessagesSquare },
  // Hidden for now: the page still works at its URL. Uncomment to bring it back.
  // { href: "/outreach/outbox", label: "Outbox", icon: Inbox },
  {
    label: "Contacts",
    icon: ContactRound,
    // CRM pages have detail routes (/contacts/[id], /lists/[id], ...), so
    // their entries match by prefix.
    prefix: true,
    items: [
      { href: "/contacts", label: "All contacts", icon: ContactRound },
      { href: "/companies", label: "Companies", icon: Briefcase },
      { href: "/lists", label: "Lists", icon: ListChecks },
      { href: "/segments", label: "Segments", icon: Filter },
      // Hidden for now (pages still work at their URLs):
      // { href: "/duplicates", label: "Duplicates", icon: GitMerge },
      // { href: "/enrichment/conflicts", label: "Enrichment review", icon: Sparkles },
    ],
  },
  {
    label: "AI Sales Agent",
    icon: Bot,
    badge: "New",
    items: [
      { href: "/ai/agents", label: "Agents", icon: Bot },
      // Hidden for now (pages still work at their URLs):
      // { href: "/ai", label: "Job history", icon: History },
      // { href: "/ai/prompts", label: "Prompts", icon: FileText },
      { href: "/ai/settings", label: "AI settings", icon: Settings2 },
    ],
  },
  { href: "/email-templates", label: "Templates", icon: LayoutTemplate },
  { href: "/meetings", label: "Meetings", icon: CalendarDays },
  { href: "/reports", label: "Analytics", icon: BarChart3 },
  {
    label: "Settings",
    icon: Settings,
    items: [
      { href: "/settings", label: "Profile", icon: UserIcon },
      { href: "/settings/security", label: "Security", icon: Shield },
      { href: "/settings/organization", label: "Organization", icon: Building2 },
      { href: "/settings/calendar", label: "Calendar", icon: CalendarDays },
      { href: "/settings/verification", label: "Email verification", icon: MailCheck },
      { href: "/settings/icp", label: "ICP & scoring", icon: Target },
      { href: "/settings/billing", label: "Billing", icon: CreditCard },
    ],
  },
];

function matches(pathname: string, href: string, prefix?: boolean): boolean {
  return prefix ? pathname === href || pathname.startsWith(`${href}/`) : pathname === href;
}

function NavLinks({
  pathname,
  onNavigate,
  layoutId,
}: {
  pathname: string;
  onNavigate?: () => void;
  /** Namespaces the sliding active pill, so the desktop rail and mobile drawer don't share one. */
  layoutId: string;
}): React.ReactElement {
  // Unread-reply count, reused from the Inbox list query (page_size 1: only meta.total is needed).
  const { meta } = useConversations({ unread_only: true, page: 1, page_size: 1 });

  return (
    <LayoutGroup id={layoutId}>
      <SidebarNav>
        {navigation.map((entry) => {
          if ("items" in entry) {
            const items = entry.items.map((item) => ({
              ...item,
              isActive: matches(pathname, item.href, entry.prefix),
            }));
            return (
              <SidebarNavCollapsible
                key={entry.label}
                icon={entry.icon}
                label={entry.label}
                items={items}
                isActiveGroup={items.some((item) => item.isActive)}
                badge={entry.badge ? <SidebarBadge tone="soft">{entry.badge}</SidebarBadge> : undefined}
                onNavigate={onNavigate}
              />
            );
          }
          return (
            <SidebarNavItem
              key={entry.href}
              href={entry.href}
              label={entry.label}
              icon={entry.icon}
              isActive={matches(pathname, entry.href, entry.prefix)}
              badge={
                entry.href === "/inbox" && meta.total > 0 ? (
                  <SidebarBadge>{meta.total > 99 ? "99+" : meta.total}</SidebarBadge>
                ) : undefined
              }
              onClick={onNavigate}
            />
          );
        })}
      </SidebarNav>
    </LayoutGroup>
  );
}

const HEADER_ICON_BUTTON_CLASS =
  "relative flex size-10 items-center justify-center rounded-md text-muted-foreground transition-colors duration-fast hover:bg-muted hover:text-foreground focus-visible:!outline-none focus-visible:ring-2 focus-visible:ring-ring";

/** A small brand-colored dot with a count, pinned to a header icon. */
function UnreadCountBadge({ count }: { count: number }): React.ReactElement | null {
  if (count <= 0) return null;
  return (
    <span
      className="absolute right-1 top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-primary px-1 text-[10px] font-semibold leading-none text-primary-foreground ring-2 ring-background"
      aria-hidden="true"
    >
      {count > 99 ? "99+" : count}
    </span>
  );
}

/** Messages quick-icon — links straight to the Inbox and surfaces the real unread-conversation count. */
function MessagesQuickLink(): React.ReactElement {
  const { meta } = useConversations({ unread_only: true, page: 1, page_size: 1 });

  return (
    <Link
      href="/inbox"
      aria-label={meta.total > 0 ? `Messages, ${meta.total} unread` : "Messages"}
      className={HEADER_ICON_BUTTON_CLASS}
    >
      <MessagesSquare className="size-5" strokeWidth={1.8} />
      <UnreadCountBadge count={meta.total} />
    </Link>
  );
}

/** Light/Dark toggle — reads/writes the real `next-themes` context, persisted by next-themes itself. */
function ThemeToggle(): React.ReactElement {
  const { resolvedTheme, setTheme } = useTheme();
  const [mounted, setMounted] = useState(false);

  useEffect(() => setMounted(true), []);

  const isDark = mounted && resolvedTheme === "dark";

  return (
    <button
      type="button"
      className={HEADER_ICON_BUTTON_CLASS}
      aria-label={isDark ? "Switch to light theme" : "Switch to dark theme"}
      onClick={() => setTheme(isDark ? "light" : "dark")}
    >
      {isDark ? <Sun className="size-5" strokeWidth={1.8} /> : <Moon className="size-5" strokeWidth={1.8} />}
    </button>
  );
}

/** Notification bell — recent notifications with unread indicators, "Mark all read", and click-through to each `action_url`. */
function NotificationsQuickMenu(): React.ReactElement {
  const router = useRouter();
  const { count } = useUnreadNotificationCount();
  const { notifications, isLoading } = useNotifications(false, 1, 8);
  const { markRead } = useMarkNotificationRead();
  const { markAllRead, isMarkingAll } = useMarkAllNotificationsRead();

  function handleClick(notification: NotificationResponse): void {
    if (!notification.is_read) void markRead(notification.id);
    if (notification.action_url) router.push(notification.action_url);
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button className={HEADER_ICON_BUTTON_CLASS} aria-label={count > 0 ? `Notifications, ${count} unread` : "Notifications"}>
          <Bell className="size-5" strokeWidth={1.8} />
          {count > 0 && (
            <span className="absolute right-2 top-2 size-2 rounded-full bg-primary ring-2 ring-background" aria-hidden="true" />
          )}
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-80">
        <div className="flex items-center justify-between px-2 py-1.5">
          <DropdownMenuLabel className="p-0">Notifications</DropdownMenuLabel>
          {count > 0 && (
            <button
              type="button"
              onClick={() => void markAllRead()}
              disabled={isMarkingAll}
              className="text-caption font-medium text-primary hover:underline disabled:opacity-50"
            >
              Mark all read
            </button>
          )}
        </div>
        <DropdownMenuSeparator />
        {isLoading ? (
          <div className="px-4 py-8 text-center text-body-sm text-muted-foreground">Loading…</div>
        ) : notifications.length === 0 ? (
          <div className="flex flex-col items-center gap-2 px-4 py-8 text-center">
            <Bell className="size-6 text-muted-foreground" />
            <p className="text-body-sm text-muted-foreground">You&apos;re all caught up.</p>
          </div>
        ) : (
          <div className="max-h-80 overflow-y-auto">
            {notifications.map((notification) => (
              <button
                key={notification.id}
                type="button"
                onClick={() => handleClick(notification)}
                className="flex w-full flex-col gap-0.5 rounded-md px-2 py-2 text-left transition-colors hover:bg-muted"
              >
                <div className="flex items-center gap-2">
                  {!notification.is_read && <span className="size-1.5 shrink-0 rounded-full bg-primary" aria-hidden="true" />}
                  <span className="truncate text-body-sm font-medium text-foreground">{notification.title}</span>
                </div>
                {notification.body && (
                  <p className="line-clamp-2 pl-3.5 text-caption text-muted-foreground">{notification.body}</p>
                )}
              </button>
            ))}
          </div>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** Looks like a search field; opens the command palette (also on ⌘K / Ctrl K). */
function SearchTrigger({ onOpen }: { onOpen: () => void }): React.ReactElement {
  const [isMac, setIsMac] = useState(false);
  useEffect(() => setIsMac(/mac/i.test(navigator.userAgent)), []);

  return (
    <button
      type="button"
      onClick={onOpen}
      className="flex h-10 w-full max-w-[17rem] items-center gap-2.5 rounded-md border border-border bg-card px-3 text-body-sm text-muted-foreground shadow-sm transition-colors duration-fast hover:border-input hover:text-foreground focus-visible:!outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      <Search className="size-4 shrink-0" />
      <span className="flex-1 truncate text-left">Search</span>
      <kbd className="hidden rounded border border-border bg-muted px-1.5 py-0.5 font-sans text-[11px] font-medium sm:inline">
        {isMac ? "⌘ K" : "Ctrl K"}
      </kbd>
    </button>
  );
}

function UserMenu({ variant }: { variant: "sidebar" | "header" }): React.ReactElement {
  const router = useRouter();
  const { user, organization, logout } = useAuth();
  const [isLoggingOut, setIsLoggingOut] = useState(false);

  async function handleLogout(): Promise<void> {
    setIsLoggingOut(true);
    try {
      await logout();
    } finally {
      router.replace("/login");
    }
  }

  const initials = user ? getInitials(user.full_name) : "";

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        {variant === "sidebar" ? (
          <button
            className="flex w-full items-center gap-3 rounded-md p-2 text-left transition-colors duration-fast hover:bg-sidebar-accent focus-visible:!outline-none focus-visible:ring-2 focus-visible:ring-sidebar-ring"
            aria-label="Account menu"
          >
            <Avatar size="md" src={user?.avatar_url} fallback={initials} className="bg-primary text-primary-foreground" />
            <span className="min-w-0 flex-1">
              <span className="block truncate text-body-md font-semibold text-sidebar-foreground">{user?.full_name}</span>
              <span className="block truncate text-caption text-sidebar-muted">{organization?.name}</span>
            </span>
            <ChevronsUpDown className="size-4 shrink-0 text-sidebar-muted" />
          </button>
        ) : (
          <button
            className="rounded-full transition-shadow duration-fast hover:shadow-md focus-visible:!outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
            aria-label="Account menu"
          >
            <Avatar size="md" src={user?.avatar_url} fallback={initials} className="bg-primary text-primary-foreground" />
          </button>
        )}
      </DropdownMenuTrigger>
      <DropdownMenuContent align={variant === "sidebar" ? "start" : "end"} side={variant === "sidebar" ? "top" : "bottom"} className="w-60">
        <DropdownMenuLabel>
          <p className="truncate text-body-sm font-medium text-foreground">{user?.full_name}</p>
          <p className="truncate text-caption font-normal text-muted-foreground">{user?.email}</p>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild>
          <Link href="/settings">
            <UserIcon className="size-4" />
            Profile settings
          </Link>
        </DropdownMenuItem>
        <DropdownMenuItem asChild>
          <Link href="/settings/organization">
            <Building2 className="size-4" />
            Organization
          </Link>
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuItem variant="danger" onSelect={handleLogout} disabled={isLoggingOut}>
          <LogOut className="size-4" />
          Log out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** The authenticated app chrome: navy Sidebar (desktop) + slide-over nav (mobile) + TopNav. Render inside `<AuthGuard>`. */
export function AppShell({ children }: { children: ReactNode }): React.ReactElement {
  const pathname = usePathname();
  const router = useRouter();
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const palette = useCommandPalette();

  const paletteGroups = useMemo<CommandPaletteGroup[]>(() => {
    const pages: NavLink[] = navigation.flatMap((entry) => ("items" in entry ? entry.items : [entry]));
    return [
      {
        heading: "Actions",
        items: [
          { id: "new-lead", label: "Create a lead", icon: Plus, onSelect: () => router.push("/leads") },
          { id: "import", label: "Import leads from CSV", icon: Upload, onSelect: () => router.push("/leads/import") },
          { id: "new-campaign", label: "New campaign", icon: Rocket, onSelect: () => router.push("/campaigns") },
        ],
      },
      {
        heading: "Go to",
        items: pages.map((page) => ({
          id: page.href,
          label: page.label,
          icon: page.icon,
          onSelect: () => router.push(page.href),
        })),
      },
    ];
  }, [router]);

  return (
    <AppLayout
      sidebar={
        <Sidebar>
          <SidebarHeader>
            <Link href="/dashboard" className="rounded-md focus-visible:!outline-none focus-visible:ring-2 focus-visible:ring-sidebar-ring">
              <Logo size="lg" variant="glyph" tone="inverse" />
            </Link>
          </SidebarHeader>
          <SidebarContent>
            <NavLinks pathname={pathname} layoutId="sidebar-desktop" />
          </SidebarContent>
          <SidebarFooter>
            {/* Plan card removed from the sidebar; the component is kept in features/billing. */}
            {/* <SidebarPlanCard /> */}
            <UserMenu variant="sidebar" />
          </SidebarFooter>
        </Sidebar>
      }
      topNav={
        <TopNav
          left={
            <IconButton
              icon={Menu}
              aria-label="Open navigation"
              variant="ghost"
              size="sm"
              className="lg:hidden"
              onClick={() => setMobileNavOpen(true)}
            />
          }
          right={
            <div className="flex items-center gap-1 sm:gap-2">
              <SearchTrigger onOpen={palette.open} />
              <MessagesQuickLink />
              <ThemeToggle />
              <NotificationsQuickMenu />
              <span className="ml-1">
                <UserMenu variant="header" />
              </span>
            </div>
          }
        />
      }
    >
      <CommandPalette
        open={palette.isOpen}
        onOpenChange={palette.setOpen}
        groups={paletteGroups}
        placeholder="Search pages and actions…"
      />

      <Drawer open={mobileNavOpen} onOpenChange={setMobileNavOpen}>
        <DrawerContent side="left" className={cn("w-72 max-w-[80vw] border-sidebar-border bg-sidebar p-0 text-sidebar-foreground")}>
          <VisuallyHidden>
            <DrawerTitle>Navigation</DrawerTitle>
          </VisuallyHidden>
          <div className="flex h-20 items-center px-5">
            <Link href="/dashboard" onClick={() => setMobileNavOpen(false)}>
              <Logo size="lg" variant="glyph" tone="inverse" />
            </Link>
          </div>
          <div className="scrollbar-hidden flex-1 overflow-y-auto px-3 pb-4">
            <NavLinks pathname={pathname} layoutId="sidebar-mobile" onNavigate={() => setMobileNavOpen(false)} />
          </div>
        </DrawerContent>
      </Drawer>

      <div className="px-4 pb-10 pt-2 md:px-8">{children}</div>
    </AppLayout>
  );
}

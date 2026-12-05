import { BarChart3, Inbox, Play, Scale, type LucideIcon } from "lucide-react";
import { NavLink, useLocation } from "react-router";

import { API_MODE } from "@/api/client";
import { useRuns } from "@/api/queries";
import { ThemeToggle } from "@/components/theme-toggle";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuBadge,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarRail,
} from "@/components/ui/sidebar";
import { cn } from "@/lib/utils";

interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
}

const NAV: { label: string; items: NavItem[] }[] = [
  {
    label: "Triage",
    items: [
      { to: "/runs", label: "Runs", icon: Inbox },
      { to: "/new", label: "New run", icon: Play },
    ],
  },
  {
    label: "Evaluation",
    items: [
      { to: "/results", label: "Results", icon: BarChart3 },
      { to: "/policy", label: "Policy", icon: Scale },
    ],
  },
];

export function AppSidebar() {
  const { pathname } = useLocation();
  const { data: runs } = useRuns();
  const needsHuman = runs?.filter((r) => r.outcome === "needs_human").length ?? 0;

  return (
    <Sidebar collapsible="icon">
      <SidebarHeader>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton size="lg" asChild>
              <NavLink to="/runs">
                <img src="/logo.svg" alt="" className="size-8 shrink-0 rounded-md" />
                <div className="grid flex-1 text-left leading-tight">
                  <span className="truncate font-semibold">TriageCore</span>
                  <span className="truncate text-xs text-muted-foreground">
                    Failure triage engine
                  </span>
                </div>
              </NavLink>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>

      <SidebarContent>
        {NAV.map((group) => (
          <SidebarGroup key={group.label}>
            <SidebarGroupLabel>{group.label}</SidebarGroupLabel>
            <SidebarGroupContent>
              <SidebarMenu>
                {group.items.map((item) => (
                  <SidebarMenuItem key={item.to}>
                    <SidebarMenuButton
                      asChild
                      tooltip={item.label}
                      isActive={pathname === item.to || pathname.startsWith(`${item.to}/`)}
                    >
                      <NavLink to={item.to}>
                        <item.icon />
                        <span>{item.label}</span>
                      </NavLink>
                    </SidebarMenuButton>
                    {item.to === "/runs" && needsHuman > 0 && (
                      <SidebarMenuBadge
                        className="text-warning"
                        title={`${needsHuman} runs need a human`}
                      >
                        {needsHuman}
                      </SidebarMenuBadge>
                    )}
                  </SidebarMenuItem>
                ))}
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
        ))}
      </SidebarContent>

      <SidebarFooter>
        <SidebarMenu>
          <SidebarMenuItem className="flex items-center gap-2 group-data-[collapsible=icon]:flex-col">
            <span
              className={cn(
                "flex-1 truncate rounded-md px-2 py-1 font-mono text-xs group-data-[collapsible=icon]:hidden",
                API_MODE === "mock" ? "bg-warning/10 text-warning" : "text-muted-foreground",
              )}
              title={
                API_MODE === "mock"
                  ? "Showing hand-written mock data, not real runs"
                  : "Connected to the TriageCore API"
              }
            >
              {API_MODE === "mock" ? "Mock data" : "Live API"}
            </span>
            <ThemeToggle />
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  );
}

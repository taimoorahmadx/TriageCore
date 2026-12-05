import { Fragment, Suspense } from "react";
import { Link, Outlet, useMatches, type UIMatch } from "react-router";

import { AppSidebar } from "@/components/app-sidebar";
import { HealthStrip } from "@/components/health-strip";
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from "@/components/ui/breadcrumb";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import { SidebarInset, SidebarProvider, SidebarTrigger } from "@/components/ui/sidebar";

/** Routes set `handle.crumb` to name themselves in the breadcrumb. */
export interface RouteHandle {
  crumb: (params: UIMatch["params"]) => string;
}

function Crumbs() {
  const matches = useMatches().filter(
    (m): m is UIMatch<unknown, RouteHandle> => !!(m.handle as RouteHandle | undefined)?.crumb,
  );

  return (
    <Breadcrumb>
      <BreadcrumbList>
        {matches.map((m, i) => {
          const label = m.handle.crumb(m.params);
          const last = i === matches.length - 1;
          return (
            <Fragment key={m.id}>
              {i > 0 && <BreadcrumbSeparator />}
              <BreadcrumbItem>
                {last ? (
                  <BreadcrumbPage>{label}</BreadcrumbPage>
                ) : (
                  <BreadcrumbLink asChild>
                    <Link to={m.pathname}>{label}</Link>
                  </BreadcrumbLink>
                )}
              </BreadcrumbItem>
            </Fragment>
          );
        })}
      </BreadcrumbList>
    </Breadcrumb>
  );
}

export function AppLayout() {
  return (
    <SidebarProvider>
      <AppSidebar />
      <SidebarInset>
        <header className="sticky top-0 z-10 flex h-12 shrink-0 items-center gap-2 border-b bg-background/95 px-3 backdrop-blur">
          <SidebarTrigger className="-ml-1" />
          <Separator orientation="vertical" className="mr-1 data-vertical:h-4 data-vertical:self-center" />
          <Crumbs />
          <div className="ml-auto">
            <HealthStrip />
          </div>
        </header>
        <div className="flex-1 p-4 md:p-6">
          <Suspense fallback={<Skeleton className="h-64 w-full" />}>
            <Outlet />
          </Suspense>
        </div>
      </SidebarInset>
    </SidebarProvider>
  );
}

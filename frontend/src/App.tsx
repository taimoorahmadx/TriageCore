import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy } from "react";
import { createBrowserRouter, Navigate, RouterProvider } from "react-router";

import { AppLayout, type RouteHandle } from "@/components/app-layout";
import { ThemeProvider } from "@/components/theme-provider";
import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { NotFoundPage } from "@/pages/pages";
import { PolicyPage } from "@/pages/policy/policy-page";
import { RunsPage } from "@/pages/runs/runs-page";

// Split out the pages that carry the diff viewer or the chart library; the layout shows a skeleton
// while they load.
const ResultsPage = lazy(() => import("@/pages/benchmarks/results-page").then((m) => ({ default: m.ResultsPage })));
const RunDetailPage = lazy(() => import("@/pages/run/run-detail-page").then((m) => ({ default: m.RunDetailPage })));
const NewRunPage = lazy(() => import("@/pages/new-run/new-run-page").then((m) => ({ default: m.NewRunPage })));

const crumb = (label: string | RouteHandle["crumb"]): RouteHandle => ({
  crumb: typeof label === "string" ? () => label : label,
});

const router = createBrowserRouter([
  {
    element: <AppLayout />,
    children: [
      { index: true, element: <Navigate to="/runs" replace /> },
      {
        path: "runs",
        handle: crumb("Runs"),
        children: [
          { index: true, element: <RunsPage /> },
          {
            path: ":runId",
            element: <RunDetailPage />,
            handle: crumb((p) => `Run ${(p.runId ?? "").slice(0, 8)}`),
          },
        ],
      },
      {
        path: "new",
        element: <NewRunPage />,
        handle: crumb("New run"),
      },
      { path: "results", element: <ResultsPage />, handle: crumb("Results") },
      { path: "policy", element: <PolicyPage />, handle: crumb("Policy") },
      { path: "*", element: <NotFoundPage />, handle: crumb("Not found") },
    ],
  },
]);

const queryClient = new QueryClient({
  defaultOptions: { queries: { staleTime: 10_000, refetchOnWindowFocus: false } },
});

export default function App() {
  return (
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <TooltipProvider delayDuration={200}>
          <RouterProvider router={router} />
          <Toaster richColors closeButton />
        </TooltipProvider>
      </QueryClientProvider>
    </ThemeProvider>
  );
}

import { Suspense, lazy, useState } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Layout } from "./components/Layout";
import { ToastProvider } from "./components/Toast";

const DashboardPage = lazy(() =>
  import("./pages/DashboardPage").then((m) => ({ default: m.DashboardPage }))
);
const JobsPage = lazy(() =>
  import("./pages/JobsPage").then((m) => ({ default: m.JobsPage }))
);
const NewJobWizardPage = lazy(() =>
  import("./pages/NewJobWizardPage").then((m) => ({ default: m.NewJobWizardPage }))
);
const JobResultPage = lazy(() =>
  import("./pages/JobResultPage").then((m) => ({ default: m.JobResultPage }))
);
const SettingsPage = lazy(() =>
  import("./pages/SettingsPage").then((m) => ({ default: m.SettingsPage }))
);

function RouteSkeleton() {
  return (
    <div className="space-y-6 animate-pulse">
      <div className="h-8 w-56 rounded-lg bg-slate-200 dark:bg-slate-800" />
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {[1, 2, 3, 4].map((i) => (
          <div key={i} className="h-24 rounded-xl bg-slate-200/80 dark:bg-slate-800/80" />
        ))}
      </div>
      <div className="h-64 rounded-xl bg-slate-200/70 dark:bg-slate-800/60" />
    </div>
  );
}

export function createQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: 1,
        staleTime: 15_000,
        gcTime: 5 * 60_000,
        refetchOnWindowFocus: false,
      },
    },
  });
}

export function AppRoutes() {
  const [selectedProjectId, setSelectedProjectId] = useState("");

  return (
    <Layout selectedProjectId={selectedProjectId} onSelectProject={setSelectedProjectId}>
      <Suspense fallback={<RouteSkeleton />}>
        <Routes>
          <Route
            path="/"
            element={
              <DashboardPage
                selectedProjectId={selectedProjectId}
                onSelectProject={setSelectedProjectId}
              />
            }
          />
          <Route path="/jobs" element={<JobsPage selectedProjectId={selectedProjectId} />} />
          <Route
            path="/jobs/new"
            element={
              <NewJobWizardPage
                selectedProjectId={selectedProjectId}
                onSelectProject={setSelectedProjectId}
              />
            }
          />
          <Route path="/jobs/:jobId" element={<JobResultPage />} />
          <Route path="/settings" element={<SettingsPage />} />
        </Routes>
      </Suspense>
    </Layout>
  );
}

export default function App() {
  const [queryClient] = useState(() => createQueryClient());
  return (
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <BrowserRouter>
          <AppRoutes />
        </BrowserRouter>
      </ToastProvider>
    </QueryClientProvider>
  );
}

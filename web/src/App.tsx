import { useState } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Layout } from "./components/Layout";
import { ToastProvider } from "./components/Toast";
import { DashboardPage } from "./pages/DashboardPage";
import { JobsPage } from "./pages/JobsPage";
import { NewJobWizardPage } from "./pages/NewJobWizardPage";
import { JobResultPage } from "./pages/JobResultPage";
import { SettingsPage } from "./pages/SettingsPage";

export function createQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: 1,
        refetchOnWindowFocus: false,
      },
    },
  });
}

export function AppRoutes() {
  const [selectedProjectId, setSelectedProjectId] = useState("");

  return (
    <Layout selectedProjectId={selectedProjectId} onSelectProject={setSelectedProjectId}>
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

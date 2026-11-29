import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClientProvider } from "@tanstack/react-query";
import { AppRoutes, createQueryClient } from "../App";
import { ToastProvider } from "../components/Toast";

function renderApp(initialPath = "/") {
  const qc = createQueryClient();
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[initialPath]}>
          <AppRoutes />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>
  );
}

describe("CorrelateIQ UI smoke tests", () => {
  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes("/api/projects")) {
          return new Response(
            JSON.stringify([
              { id: "proj1", name: "Checkout Flow", created_at: "2026-11-28T00:00:00Z", job_count: 1 },
            ]),
            { status: 200, headers: { "Content-Type": "application/json" } }
          );
        }
        if (url.includes("/api/jobs")) {
          return new Response(JSON.stringify([]), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        if (url.includes("/api/settings/default")) {
          return new Response(JSON.stringify({ yaml_text: "alignment:\n  min_confidence: 0.8\n" }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        return new Response("{}", { status: 200 });
      })
    );
  });

  it("renders projects dashboard and sidebar navigation", async () => {
    renderApp("/");
    expect(await screen.findByText("Projects Dashboard")).toBeInTheDocument();
    expect(await screen.findByText("Checkout Flow")).toBeInTheDocument();
    expect(screen.getByLabelText("Rename project Checkout Flow")).toBeInTheDocument();
    expect(screen.getByLabelText("Delete project Checkout Flow")).toBeInTheDocument();
    expect(screen.getByText("100% Offline & Deterministic")).toBeInTheDocument();
  });

  it("renders new job wizard stepper", async () => {
    renderApp("/jobs/new");
    expect(await screen.findByText("New Correlation Job")).toBeInTheDocument();
    expect(screen.getByText("1. Upload")).toBeInTheDocument();
    expect(screen.getByText("Run 1 XML JTL")).toBeInTheDocument();
    expect(screen.getByText("Run 2 XML JTL")).toBeInTheDocument();
    expect(
      screen.getByText("Optional Non-Correlated JMX (for Transaction Controllers)")
    ).toBeInTheDocument();
  });

  it("renders settings YAML editor and danger zone", async () => {
    renderApp("/settings");
    expect(await screen.findByText("Default Configuration (YAML)")).toBeInTheDocument();
    expect(screen.getByText("Delete All Data")).toBeInTheDocument();
  });
});

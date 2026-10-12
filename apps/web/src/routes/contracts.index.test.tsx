import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({ GET: vi.fn(), POST: vi.fn() }));

vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));
vi.mock("@tanstack/react-router", () => ({
  Link: ({ to, children }: { to: string; children: ReactNode }) => <a href={to}>{children}</a>,
}));

import { ContractsPage } from "@/components/contracts/ContractsPage";

const SUPPLIER_A = "11111111-1111-7111-8111-111111111111";
const SUPPLIER_B = "22222222-2222-7222-8222-222222222222";

function renderPage(): ReturnType<typeof render> {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <ContractsPage selectedId={undefined} search={{}} onSearchChange={vi.fn()} onBack={vi.fn()} />
    </QueryClientProvider>,
  );
}

describe("contracts upload", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
    mocks.POST.mockReset();
    mocks.GET.mockImplementation((path: string) => {
      if (path === "/settings/display") return Promise.resolve({ data: { timezone: "UTC" } });
      if (path === "/contracts") return Promise.resolve({ data: { items: [] } });
      if (path === "/suppliers") {
        return Promise.resolve({
          data: {
            items: [
              { id: SUPPLIER_A, name: "Apex Master Supply" },
              { id: SUPPLIER_B, name: "Meridian Foods" },
            ],
          },
        });
      }
      throw new Error(`Unexpected GET ${path}`);
    });
  });

  it("an empty list says why and opens the upload from its own button", async () => {
    renderPage();

    expect(screen.getByRole("status", { name: "Loading contracts" })).toBeInTheDocument();
    expect(await screen.findByText("No contracts yet.")).toBeInTheDocument();
    const [header, empty] = screen.getAllByRole("button", { name: "Upload contract" });
    expect(header).toBeDefined();
    fireEvent.click(empty as HTMLElement);
    expect(screen.getByLabelText("Upload file")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Close upload" })).toBeInTheDocument();
  });

  it("supplier picker renders with the tenant's suppliers, upload disabled until chosen", async () => {
    renderPage();

    fireEvent.click(screen.getByRole("button", { name: "Upload contract" }));

    expect(await screen.findByText("Apex Master Supply")).toBeInTheDocument();
    expect(screen.getByText("Meridian Foods")).toBeInTheDocument();
    expect(screen.getByLabelText("Upload file")).toBeDisabled();

    fireEvent.change(screen.getByLabelText("Supplier"), {
      target: { value: SUPPLIER_A },
    });

    expect(screen.getByLabelText("Upload file")).not.toBeDisabled();
  });
});

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";
import api from "../../lib/api";
import { FinanceReviewQueue } from "./FinanceReviewQueue";

vi.mock("../../lib/api", () => ({ default: { get: vi.fn() } }));

it("links each outstanding source to its workspace", async () => {
  vi.mocked(api.get).mockResolvedValue({
    data: {
      items: [
        {
          kind: "payment",
          source_id: "one",
          title: "Czynsz",
          reason: "Sprawdź płatność",
          due_date: "2026-02-28",
          href: "/finances/cashflow",
        },
        {
          kind: "import",
          source_id: "two",
          title: "Import bankowy",
          reason: "Dokończ import",
          due_date: null,
          href: "/finances/imports/two",
        },
      ],
      truncated: false,
    },
  });
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <FinanceReviewQueue />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  expect(await screen.findByText("Czynsz")).toBeInTheDocument();
  const links = screen.getAllByRole("link", { name: "Otwórz" });
  expect(links[0]).toHaveAttribute("href", "/finances/cashflow");
  expect(links[1]).toHaveAttribute("href", "/finances/imports/two");
});

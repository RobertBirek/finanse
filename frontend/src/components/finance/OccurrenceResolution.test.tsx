import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import type { CashflowSuggestion } from "../../api/finance";
import api from "../../lib/api";
import { OccurrenceResolution } from "./OccurrenceResolution";

vi.mock("../../lib/api", () => ({
  default: { get: vi.fn(), put: vi.fn(), delete: vi.fn() },
}));

it("selects a concrete candidate and refreshes the forecast", async () => {
  vi.mocked(api.get).mockResolvedValue({
    data: [
      {
        transaction_id: "tx",
        date: "2026-02-27",
        description: "Czynsz",
        amount_pln: 4000,
      },
    ],
  });
  vi.mocked(api.put).mockResolvedValue({ data: null });
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const suggestion: CashflowSuggestion = {
    source: "recurring",
    scheduled_item_id: "item",
    financial_document_id: null,
    name: "Czynsz",
    type: "expense",
    due_date: "2026-02-28",
    amount_pln: 4000,
    status: "match_uncertain",
    included_in_forecast: false,
    actual_transaction_id: null,
    source_key: "recurring:item:2026-02-28",
    exclusion_reasons: ["recurring_match_uncertain"],
  };
  render(
    <QueryClientProvider client={client}>
      <OccurrenceResolution suggestion={suggestion} />
    </QueryClientProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Rozstrzygnij" }));
  fireEvent.click(
    await screen.findByRole("button", { name: /2026-02-27.*Czynsz/ }),
  );
  await waitFor(() =>
    expect(api.put).toHaveBeenCalledWith(
      "/finance/scheduled-items/item/occurrences/2026-02-28/resolution",
      { decision: "linked", transaction_id: "tx" },
    ),
  );
  expect(
    await screen.findByRole("button", { name: "Rozstrzygnij" }),
  ).toBeInTheDocument();
});

it("can mark the occurrence as not yet performed without creating a transaction", async () => {
  vi.mocked(api.get).mockResolvedValue({ data: [] });
  vi.mocked(api.put).mockClear().mockResolvedValue({ data: null });
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const suggestion: CashflowSuggestion = {
    source: "recurring",
    scheduled_item_id: "item",
    financial_document_id: null,
    name: "Czynsz",
    type: "expense",
    due_date: "2026-02-28",
    amount_pln: 4000,
    status: "overdue_uncertain",
    included_in_forecast: false,
    actual_transaction_id: null,
    source_key: "recurring:item:2026-02-28",
    exclusion_reasons: ["recurring_overdue_uncertain"],
  };
  render(
    <QueryClientProvider client={client}>
      <OccurrenceResolution suggestion={suggestion} />
    </QueryClientProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Rozstrzygnij" }));
  fireEvent.click(screen.getByRole("button", { name: "Jeszcze niewykonana" }));
  await waitFor(() =>
    expect(api.put).toHaveBeenCalledWith(
      "/finance/scheduled-items/item/occurrences/2026-02-28/resolution",
      { decision: "not_performed" },
    ),
  );
});

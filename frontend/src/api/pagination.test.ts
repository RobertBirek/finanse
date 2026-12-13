import { describe, expect, it, vi } from "vitest";
import { getAllPages } from "./pagination";
import api from "../lib/api";

vi.mock("../lib/api", () => ({ default: { get: vi.fn() } }));

describe("getAllPages", () => {
  it.each([[130, 100], [600, 500]])("loads %i records", async (total, limit) => {
    const rows = Array.from({ length: total }, (_, id) => ({ id: String(id) }));
    const signal = new AbortController().signal;
    vi.mocked(api.get).mockImplementation(async (_, config) => {
      const { offset, status } = config?.params as { offset: number; status: string };
      expect(config?.signal).toBe(signal);
      expect(status).toBe("todo");
      return { data: rows.slice(offset, offset + limit), headers: { "x-total-count": String(total) } };
    });
    expect(await getAllPages("/test", { status: "todo", limit }, signal)).toEqual(rows);
  });

  it("rejects repeated pages instead of displaying incomplete totals", async () => {
    vi.mocked(api.get).mockResolvedValue({ data: [{ id: "1" }], headers: { "x-total-count": "2" } });
    await expect(getAllPages("/test", {}, new AbortController().signal)).rejects.toThrow("Lista");
  });
});

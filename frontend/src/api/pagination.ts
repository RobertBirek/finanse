import api from "../lib/api";

// Consumers group and count complete lists. Never publish a partial page as the full result.
export async function getAllPages<T extends { id: string }>(
  path: string,
  params: Record<string, unknown> | undefined,
  signal: AbortSignal,
): Promise<T[]> {
  const items = new Map<string, T>();
  let offset = 0;
  let total: number | undefined;
  do {
    const { data, headers } = await api.get<T[]>(path, {
      params: { limit: 500, ...params, offset },
      signal,
    });
    const count = Number(headers?.["x-total-count"]);
    if (Number.isSafeInteger(count) && count >= 0) total = count;
    for (const item of data) items.set(item.id, item);
    offset += data.length;
    if (total === undefined || items.size === total) break;
    if (!data.length || items.size !== offset || offset > total) {
      throw new Error("Lista zmieniła się podczas pobierania. Odśwież widok.");
    }
  } while (offset < total);
  return [...items.values()];
}

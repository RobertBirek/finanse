import { useState } from "react";
import {
  useDeleteRecipientHint,
  useImportCategories,
  useRecipientHints,
} from "../../../api/bankImports";
import { categoryPath } from "../../../lib/categories";

export function RecipientHints() {
  const hints = useRecipientHints();
  const categories = useImportCategories();
  const remove = useDeleteRecipientHint();
  const [selected, setSelected] = useState<string | null>(null);
  const items = hints.data ?? [];

  return (
    <section
      className="card mb-4 space-y-3"
      aria-labelledby="recipient-hints-title"
    >
      <h2 id="recipient-hints-title" className="text-xl">
        Podpowiedzi kategorii dla odbiorców Velo
      </h2>
      {hints.isPending && <p role="status">Ładowanie podpowiedzi…</p>}
      {hints.isError && (
        <p role="alert">
          Nie udało się pobrać podpowiedzi.{" "}
          <button
            type="button"
            className="underline"
            onClick={() => hints.refetch()}
          >
            Ponów
          </button>
        </p>
      )}
      {hints.isSuccess && items.length === 0 && (
        <p>Brak zapisanych podpowiedzi.</p>
      )}
      {items.length > 0 && (
        <ul className="divide-y divide-gray-200 dark:divide-gray-800">
          {items.map((hint) => {
            const category = categories.data?.find(
              ({ id }) => id === hint.category_id,
            );
            const label = hint.account_suffix
              ? `Rachunek •••• ${hint.account_suffix}`
              : "Rachunek odbiorcy";
            return (
              <li
                key={hint.id}
                className="flex flex-wrap items-center justify-between gap-3 py-3"
              >
                <div>
                  <p className="font-medium">{label}</p>
                  <p className="text-sm">
                    {category && categories.data
                      ? categoryPath(category.id, categories.data)
                      : "Kategoria niedostępna"}
                    {category && !category.is_active ? " (nieaktywna)" : ""}
                  </p>
                </div>
                {selected === hint.id ? (
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      className="btn-secondary"
                      disabled={remove.isPending}
                      onClick={() =>
                        remove.mutate(hint.id, {
                          onSuccess: () => {
                            setSelected(null);
                          },
                        })
                      }
                    >
                      Potwierdź usunięcie podpowiedzi
                    </button>
                    <button
                      type="button"
                      className="btn-secondary"
                      disabled={remove.isPending}
                      onClick={() => {
                        remove.reset();
                        setSelected(null);
                      }}
                    >
                      Anuluj
                    </button>
                  </div>
                ) : (
                  <button
                    type="button"
                    className="btn-secondary"
                    disabled={remove.isPending}
                    aria-label={`Usuń podpowiedź: ${label}`}
                    onClick={() => {
                      remove.reset();
                      setSelected(hint.id);
                    }}
                  >
                    Usuń podpowiedź
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {remove.isError && (
        <p role="alert">Nie udało się usunąć podpowiedzi. Spróbuj ponownie.</p>
      )}
      {remove.isSuccess && selected === null && (
        <p role="status">Podpowiedź usunięta.</p>
      )}
    </section>
  );
}

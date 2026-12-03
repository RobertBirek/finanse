import { useEffect, useState, type FormEvent } from "react";
import { Link, useLocation } from "react-router-dom";
import type { AxiosError } from "axios";
import { PageHeader } from "../components/PageHeader";
import {
  budgetProgress,
  parsePlnToGrosze,
  useBudgets,
  useBudgetStatus,
  useCategories,
  useCategorySummary,
  useCreateBudget,
  useDeleteBudget,
  useUpdateBudget,
} from "../api/finance";
import { formatPLN } from "../lib/format";
import { categoryColorMap, entityColor } from "../lib/financeColors";
import { CategorySpendTree } from "../components/finance/CategorySpendTree";
import { MonthPicker } from "../components/finance/MonthPicker";
import { CategoryPicker } from "../components/finance/CategoryPicker";
import {
  categoryTransactionsHref,
  financePeriodSearch,
  useFinancePeriod,
} from "../components/finance/useFinancePeriod";
import { ExpenseDateBasis } from "../components/finance/TransactionDateLabel";

function apiErrorDetail(error: unknown): string | null {
  if (!error) return null;
  return (
    (error as AxiosError<{ detail?: string }>)?.response?.data?.detail ?? null
  );
}

export function FinanceBudgets({ configure = true }: { configure?: boolean }) {
  const [period, setPeriod] = useFinancePeriod();
  const { hash } = useLocation();
  useEffect(() => {
    if (hash === "#new-budget") document.getElementById("new-budget")?.focus();
  }, [hash]);
  const [categoryId, setCategoryId] = useState("");
  const [amount, setAmount] = useState("");
  const [editingBudgetId, setEditingBudgetId] = useState<string | null>(null);
  const [editAmount, setEditAmount] = useState("");
  const [editValidationError, setEditValidationError] = useState(false);

  const effectiveMonth = `${period.year}-${String(period.month).padStart(2, "0")}-01`;
  const budgetsQuery = useBudgets(configure, effectiveMonth);
  const statusQuery = useBudgetStatus(period);
  const categoriesQuery = useCategories();
  const colors = categoryColorMap(categoriesQuery.data ?? []);
  const categorySummary = useCategorySummary(period);
  const createBudget = useCreateBudget();
  const updateBudget = useUpdateBudget();
  const deleteBudget = useDeleteBudget();

  const budgets = budgetsQuery.data ?? [];
  const budgetByCategory = new Map(
    budgets.map((budget) => [budget.category_id, budget]),
  );
  const budgetedCategoryIds = new Set(
    budgets.map((budget) => budget.category_id),
  );

  const amountInGrosze = parsePlnToGrosze(amount);
  const canSubmit =
    !!categoryId &&
    amountInGrosze !== null &&
    statusQuery.data?.history_available !== false;

  const createError = apiErrorDetail(createBudget.error);
  const updateError = apiErrorDetail(updateBudget.error);

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!canSubmit || !categoryId || amountInGrosze === null) return;
    createBudget.mutate(
      {
        category_id: categoryId,
        amount_pln: amountInGrosze,
        effective_month: effectiveMonth,
      },
      {
        onSuccess: () => {
          setCategoryId("");
          setAmount("");
        },
      },
    );
  }

  function handleDelete(budgetId: string, name: string) {
    if (deleteBudget.isPending) return;
    if (window.confirm(`Usunąć budżet dla "${name}"?`)) {
      deleteBudget.mutate({ id: budgetId, effective_month: effectiveMonth });
    }
  }

  function startEdit(budgetId: string, currentAmount: number) {
    setEditingBudgetId(budgetId);
    setEditAmount((currentAmount / 100).toFixed(2));
    setEditValidationError(false);
  }

  function handleSaveEdit(budgetId: string) {
    const grosze = parsePlnToGrosze(editAmount);
    if (grosze === null) {
      setEditValidationError(true);
      return;
    }
    updateBudget.mutate(
      { id: budgetId, amount_pln: grosze, effective_month: effectiveMonth },
      { onSuccess: () => setEditingBudgetId(null) },
    );
  }

  return (
    <div className="page-workspace">
      <PageHeader
        title="Budżet"
        actions={<MonthPicker period={period} onChange={setPeriod} />}
      />
      {!configure ? (
        <>
          <ExpenseDateBasis />
          <Link
            className="mb-4 inline-block text-sm text-advisor-700"
            to={`/settings/finances/budgets${financePeriodSearch(period)}`}
          >
            Zmień limity w ustawieniach →
          </Link>
        </>
      ) : null}

      <section className="card mb-4">
        <h2 className="mb-2 text-lg font-semibold text-white">Budżety</h2>
        <p className="mb-4 text-xs text-gray-500">
          Limity obowiązujące w wybranym miesiącu porównujemy z wydatkami.
          Zmiany obowiązują od wybranego miesiąca. Limity podkategorii mieszczą
          się w limicie kategorii nadrzędnej.
        </p>
        {statusQuery.data?.history_available !== false &&
        statusQuery.data?.total_budget_pln !== undefined &&
        statusQuery.data.total_spent_pln !== undefined &&
        statusQuery.data.remaining_pln !== undefined ? (
          <div className="mb-5 grid grid-cols-3 gap-3 border-b border-gray-800 pb-4 text-sm">
            <p>
              <span className="block text-xs text-gray-500">Plan gałęzi</span>
              <strong className="font-mono">
                {formatPLN(statusQuery.data.total_budget_pln)} PLN
              </strong>
            </p>
            <p>
              <span className="block text-xs text-gray-500">Wydane</span>
              <strong className="font-mono">
                {formatPLN(statusQuery.data.total_spent_pln)} PLN
              </strong>
            </p>
            <p>
              <span className="block text-xs text-gray-500">Pozostało</span>
              <strong className="font-mono">
                {formatPLN(statusQuery.data.remaining_pln)} PLN
              </strong>
            </p>
          </div>
        ) : null}
        {configure && budgetsQuery.isError ? (
          <p className="mb-4 text-sm text-red-400">
            Nie udało się pobrać budżetów — edycja i usuwanie są niedostępne.
          </p>
        ) : null}
        {statusQuery.isLoading ? (
          <div className="flex justify-center py-8">
            <div className="h-6 w-6 animate-spin rounded-full border-2 border-advisor-500 border-t-transparent" />
          </div>
        ) : statusQuery.isError ? (
          <p className="py-4 text-sm text-red-400">
            Nie udało się pobrać budżetów.
          </p>
        ) : (statusQuery.data?.items.length ?? 0) === 0 ? (
          <p className="py-4 text-sm text-gray-500">
            {statusQuery.data?.history_available === false
              ? "Brak historycznego planu dla tego miesiąca."
              : "Brak budżetów w tym miesiącu."}
          </p>
        ) : (
          <div className="space-y-4">
            {(statusQuery.data?.items ?? []).map((item) => {
              const budget = budgetByCategory.get(item.category_id);
              const progress = budgetProgress(
                item.budget_amount_pln,
                item.spent_pln,
              );
              const isEditing =
                budget !== undefined && editingBudgetId === budget.id;

              return (
                <div
                  key={item.category_id}
                  className="border-b border-gray-800 pb-4 last:border-0 last:pb-0"
                >
                  <div className="flex flex-wrap items-start justify-between gap-4">
                    <h3 className="font-medium text-white">
                      <span
                        aria-hidden="true"
                        className="mr-2 inline-block h-3 w-3 rounded-full border border-gray-500/40"
                        style={{
                          backgroundColor:
                            colors.get(item.category_id) ??
                            entityColor(item.category_id),
                        }}
                      />
                      {configure ? (
                        item.name
                      ) : (
                        <Link
                          className="underline"
                          to={categoryTransactionsHref(
                            period,
                            item.category_id,
                          )}
                        >
                          {item.name}
                        </Link>
                      )}
                    </h3>
                    <div className="flex flex-wrap items-center gap-x-6 gap-y-3 text-sm">
                      <div>
                        <p className="mb-1 text-xs text-gray-500">Limit</p>
                        {isEditing ? (
                          <div className="flex items-center gap-2">
                            <label
                              htmlFor={`limit-${item.category_id}`}
                              className="sr-only"
                            >
                              Limit (PLN)
                            </label>
                            <input
                              id={`limit-${item.category_id}`}
                              className="input w-28"
                              value={editAmount}
                              onChange={(event) =>
                                setEditAmount(event.target.value)
                              }
                            />
                            <button
                              type="button"
                              className="btn-secondary"
                              disabled={updateBudget.isPending}
                              onClick={() => {
                                if (budget) handleSaveEdit(budget.id);
                              }}
                            >
                              Zapisz
                            </button>
                            <button
                              type="button"
                              className="btn-secondary"
                              onClick={() => setEditingBudgetId(null)}
                            >
                              Anuluj
                            </button>
                          </div>
                        ) : (
                          <p className="font-mono text-gray-200">
                            {formatPLN(item.budget_amount_pln)} PLN
                          </p>
                        )}
                      </div>
                      <div>
                        <p className="mb-1 text-xs text-gray-500">Wydane</p>
                        <p className="font-mono text-gray-200">
                          {formatPLN(item.spent_pln)} PLN
                        </p>
                      </div>
                      <div>
                        <p className="mb-1 text-xs text-gray-500">Pozostało</p>
                        <p
                          className={`font-mono ${
                            item.remaining_pln < 0
                              ? "text-red-400"
                              : "text-gray-200"
                          }`}
                        >
                          {formatPLN(item.remaining_pln)} PLN
                        </p>
                      </div>
                      <div className="flex items-center gap-2">
                        {configure && budget ? (
                          <>
                            {!isEditing ? (
                              <button
                                type="button"
                                aria-label={`Edytuj limit ${item.name}`}
                                className="btn-secondary"
                                onClick={() =>
                                  startEdit(budget.id, item.budget_amount_pln)
                                }
                              >
                                Edytuj
                              </button>
                            ) : null}
                            <button
                              type="button"
                              aria-label={`Usuń budżet ${item.name}`}
                              className="btn-secondary disabled:cursor-not-allowed disabled:opacity-50"
                              disabled={deleteBudget.isPending}
                              onClick={() => handleDelete(budget.id, item.name)}
                            >
                              Usuń
                            </button>
                          </>
                        ) : null}
                      </div>
                    </div>
                  </div>
                  <div
                    role="progressbar"
                    aria-valuemin={0}
                    aria-valuemax={100}
                    aria-valuenow={progress.percent}
                    aria-label={`Postęp budżetu: ${item.name}`}
                    className="mt-3 h-2 w-full overflow-hidden rounded-full bg-gray-800"
                  >
                    <div
                      data-testid={`budget-progress-${item.category_id}`}
                      className={`h-full rounded-full ${
                        progress.over ? "bg-red-500" : "bg-advisor-500"
                      }`}
                      style={{
                        width: `${progress.percent}%`,
                        ...(!progress.over
                          ? {
                              backgroundColor:
                                colors.get(item.category_id) ??
                                entityColor(item.category_id),
                            }
                          : {}),
                      }}
                    />
                  </div>
                  {item.remaining_pln < 0 ? (
                    <p className="mt-2 text-sm text-red-400">
                      Przekroczono o {formatPLN(Math.abs(item.remaining_pln))}{" "}
                      PLN
                    </p>
                  ) : null}
                  {isEditing && (editValidationError || updateError) ? (
                    <p className="mt-2 text-sm text-red-400">
                      {editValidationError
                        ? "Podaj poprawną kwotę"
                        : updateError}
                    </p>
                  ) : null}
                </div>
              );
            })}
          </div>
        )}
      </section>

      {configure ? (
        <form
          id="new-budget"
          tabIndex={-1}
          onSubmit={handleSubmit}
          className="card mb-4"
        >
          <h2 className="mb-4 text-lg font-semibold text-white">Nowy budżet</h2>
          <div className="flex flex-wrap items-end gap-4">
            <CategoryPicker
              id="budget-category"
              categories={categoriesQuery.data ?? []}
              type="expense"
              excludedIds={budgetedCategoryIds}
              value={categoryId}
              onChange={setCategoryId}
            />
            <div>
              <label
                htmlFor="budget-amount"
                className="mb-1 block text-sm text-gray-400"
              >
                Kwota (PLN)
              </label>
              <input
                id="budget-amount"
                className="input"
                value={amount}
                onChange={(event) => setAmount(event.target.value)}
                placeholder="np. 1 234,56"
              />
            </div>
            <button
              type="submit"
              className="btn-primary"
              disabled={createBudget.isPending || !canSubmit}
            >
              Dodaj budżet
            </button>
          </div>
          {createError ? (
            <p className="mt-4 text-sm text-red-400">{createError}</p>
          ) : null}
        </form>
      ) : null}

      <CategorySpendTree
        categories={categoriesQuery.data}
        title="Wydatki według kategorii"
        summary={categorySummary.data}
        loading={categorySummary.isLoading}
        error={categorySummary.isError}
      />
    </div>
  );
}

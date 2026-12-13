import { QueryFeedback } from "../QueryFeedback";
import { CategoryPicker } from "./CategoryPicker";
import {
  useTransactionForm,
  type TransactionFormProps,
  type TransactionType,
} from "./useTransactionForm";

export function TransactionForm(props: TransactionFormProps) {
  const {
    onLedgerSubmit,
    editBusy,
    accountsQuery,
    categoriesQuery,
    create,
    exchange,
    refund,
    initialAccount,
    initialDates,
    initialFx,
    type,
    hasPurchaseDate,
    accountId,
    setAccountId,
    toAccountId,
    setToAccountId,
    categoryId,
    setCategoryId,
    amount,
    setAmount,
    fxRate,
    setFxRate,
    manualRate,
    setManualRate,
    date,
    setDate,
    purchaseDate,
    setPurchaseDate,
    sameDate,
    setSameDate,
    description,
    setDescription,
    validationError,
    categories,
    activePlnAccounts,
    activeAccounts,
    filteredCategories,
    errorMessage,
    sourceAccount,
    manualFxCurrency,
    manualAccounts,
    rateDay,
    fxQuote,
    displayedRate,
    amountCurrency,
    handleTypeChange,
    handleSubmit,
  } = useTransactionForm(props);
  if (accountsQuery.isLoading || categoriesQuery.isLoading) {
    return (
      <div className="mb-6">
        <QueryFeedback
          loading
          errorMessage="Nie udało się pobrać danych formularza."
        >
          {null}
        </QueryFeedback>
      </div>
    );
  }

  if (accountsQuery.isError || categoriesQuery.isError) {
    return (
      <div className="card mb-6" role="alert">
        <p>Nie udało się pobrać danych do formularza transakcji.</p>
        <button
          type="button"
          className="btn-secondary mt-3"
          onClick={() => {
            void accountsQuery.refetch();
            void categoriesQuery.refetch();
          }}
        >
          Ponów pobranie danych formularza
        </button>
      </div>
    );
  }

  return (
    <form onSubmit={handleSubmit} className="card mb-4">
      <h3 className="mb-4 text-base font-semibold text-white">
        Nowa transakcja
      </h3>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div>
          <label htmlFor="tx-type" className="mb-1 block text-sm text-gray-400">
            Typ
          </label>
          <select
            id="tx-type"
            className="input"
            value={type}
            disabled={initialFx || !!initialDates}
            onChange={(event) =>
              handleTypeChange(event.target.value as TransactionType)
            }
          >
            <option value="expense">Wydatek</option>
            {!onLedgerSubmit && (
              <option value="expense_refund">Zwrot wydatku</option>
            )}
            <option value="income">Przychód</option>
            <option value="transfer">Transfer</option>
            {!onLedgerSubmit && (
              <option value="exchange">Przewalutowanie</option>
            )}
          </select>
        </div>
        <div>
          <label htmlFor="tx-date" className="mb-1 block text-sm text-gray-400">
            {type === "expense" ? "Data księgowania" : "Data operacji"}
          </label>
          <input
            id="tx-date"
            type="date"
            className="input"
            value={
              hasPurchaseDate && sameDate && purchaseDate ? purchaseDate : date
            }
            disabled={hasPurchaseDate && sameDate && !!purchaseDate}
            onChange={(event) => {
              setDate(event.target.value);
              if (!onLedgerSubmit) setManualRate(null);
            }}
          />
        </div>
        {hasPurchaseDate ? (
          <>
            <label className="block text-sm text-gray-400">
              Data zakupu
              <input
                className="input mt-1"
                type="date"
                required
                value={purchaseDate}
                onChange={(event) => {
                  setPurchaseDate(event.target.value);
                  if (sameDate && !onLedgerSubmit) setManualRate(null);
                }}
              />
            </label>
            <label className="flex items-center gap-2 text-sm text-gray-300">
              <input
                type="checkbox"
                checked={sameDate}
                onChange={(event) => {
                  setSameDate(event.target.checked);
                  if (!event.target.checked) setDate(purchaseDate);
                  if (!onLedgerSubmit) setManualRate(null);
                }}
              />
              Księgowanie w dniu zakupu
            </label>
          </>
        ) : null}
        {type === "transfer" ? (
          <>
            <div>
              <label
                htmlFor="tx-from-account"
                className="mb-1 block text-sm text-gray-400"
              >
                Z konta
              </label>
              <select
                id="tx-from-account"
                className="input"
                value={accountId}
                onChange={(event) => setAccountId(event.target.value)}
              >
                <option value="">Wybierz konto</option>
                {activePlnAccounts.map((account) => (
                  <option key={account.id} value={account.id}>
                    {account.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label
                htmlFor="tx-to-account"
                className="mb-1 block text-sm text-gray-400"
              >
                Na konto
              </label>
              <select
                id="tx-to-account"
                className="input"
                value={toAccountId}
                onChange={(event) => setToAccountId(event.target.value)}
              >
                <option value="">Wybierz konto</option>
                {activePlnAccounts
                  .filter((account) => account.id !== accountId)
                  .map((account) => (
                    <option key={account.id} value={account.id}>
                      {account.name}
                    </option>
                  ))}
              </select>
            </div>
          </>
        ) : type === "exchange" ? (
          <>
            <div>
              <label
                htmlFor="tx-from-account"
                className="mb-1 block text-sm text-gray-400"
              >
                Z konta
              </label>
              <select
                id="tx-from-account"
                className="input"
                value={accountId}
                onChange={(event) => setAccountId(event.target.value)}
              >
                <option value="">Wybierz konto</option>
                {activeAccounts.map((account) => (
                  <option key={account.id} value={account.id}>
                    {account.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label
                htmlFor="tx-to-account"
                className="mb-1 block text-sm text-gray-400"
              >
                Na konto
              </label>
              <select
                id="tx-to-account"
                className="input"
                value={toAccountId}
                onChange={(event) => setToAccountId(event.target.value)}
              >
                <option value="">Wybierz konto</option>
                {activeAccounts
                  .filter((account) => account.id !== accountId)
                  .map((account) => (
                    <option key={account.id} value={account.id}>
                      {account.name}
                    </option>
                  ))}
              </select>
            </div>
            <div>
              <label
                htmlFor="tx-fx-rate"
                className="mb-1 block text-sm text-gray-400"
              >
                Kurs (opcjonalnie)
              </label>
              <input
                id="tx-fx-rate"
                className="input"
                value={fxRate}
                onChange={(event) => setFxRate(event.target.value)}
                placeholder="np. 4,30"
              />
            </div>
          </>
        ) : (
          <>
            <div>
              <label
                htmlFor="tx-account"
                className="mb-1 block text-sm text-gray-400"
              >
                Konto
              </label>
              <select
                id="tx-account"
                className="input"
                value={accountId}
                onChange={(event) => {
                  const next = manualAccounts.find(
                    (account) => account.id === event.target.value,
                  );
                  if (
                    sourceAccount &&
                    next?.currency !== sourceAccount.currency
                  ) {
                    setAmount("");
                    setFxRate("");
                    if (!onLedgerSubmit) setManualRate(null);
                  }
                  setAccountId(event.target.value);
                }}
              >
                <option value="">Wybierz konto</option>
                {manualAccounts
                  .filter(
                    (account) =>
                      !onLedgerSubmit ||
                      (initialFx
                        ? account.currency === initialAccount?.source_currency
                        : account.currency === "PLN"),
                  )
                  .map((account) => (
                    <option key={account.id} value={account.id}>
                      {account.name}
                    </option>
                  ))}
              </select>
            </div>
            <CategoryPicker
              id="tx-category"
              categories={filteredCategories}
              hierarchyCategories={categories}
              value={categoryId}
              onChange={setCategoryId}
              type={type === "expense_refund" ? "expense" : type}
            />
          </>
        )}
        <div>
          <label
            htmlFor="tx-amount"
            className="mb-1 block text-sm text-gray-400"
          >
            Kwota ({amountCurrency})
          </label>
          <input
            id="tx-amount"
            className="input"
            value={amount}
            onChange={(event) => setAmount(event.target.value)}
            placeholder="np. 1 234,56"
          />
        </div>
        {manualFxCurrency ? (
          <div>
            <label
              htmlFor="tx-manual-fx-rate"
              className="mb-1 block text-sm text-gray-400"
            >
              Kurs do PLN
            </label>
            <input
              id="tx-manual-fx-rate"
              className="input"
              inputMode="decimal"
              value={displayedRate}
              onChange={(event) => setManualRate(event.target.value)}
              aria-describedby="tx-manual-fx-help"
              placeholder="np. 4,25"
            />
            <p id="tx-manual-fx-help" className="mt-1 text-xs text-gray-400">
              {manualRate !== null
                ? `Kurs ręczny: ile PLN odpowiada 1 ${manualFxCurrency}?`
                : fxQuote.data
                  ? `Kurs NBP z ${fxQuote.data.effective_date} (PLN za 1 ${manualFxCurrency}).`
                  : fxQuote.isPending && rateDay
                    ? "Pobieram kurs NBP…"
                    : "Nie ma kursu NBP dla tej daty. Możesz wpisać kurs ręcznie."}
            </p>
            {manualRate !== null && fxQuote.data ? (
              <button
                type="button"
                className="btn-secondary mt-1"
                onClick={() => setManualRate(null)}
              >
                Użyj kursu NBP
              </button>
            ) : null}
          </div>
        ) : null}
        <div className="sm:col-span-2">
          <label
            htmlFor="tx-description"
            className="mb-1 block text-sm text-gray-400"
          >
            Opis
          </label>
          <input
            id="tx-description"
            className="input"
            value={description}
            onChange={(event) => setDescription(event.target.value)}
          />
        </div>
      </div>
      {validationError ? (
        <p role="alert" className="mt-4 text-sm text-red-400">
          {validationError}
        </p>
      ) : null}
      {type === "expense_refund" ? (
        <p className="mt-3 text-sm text-gray-400">
          Zwrot zwiększa saldo konta i pomniejsza wydatki kategorii. Nie jest
          przychodem.
        </p>
      ) : null}
      {errorMessage ? (
        <p role="alert" className="mt-4 text-sm text-red-400">
          {errorMessage}
        </p>
      ) : null}
      <div className="mt-4 flex justify-end">
        <button
          type="submit"
          className="btn-primary"
          disabled={
            editBusy ||
            create.isPending ||
            exchange.isPending ||
            refund.isPending
          }
        >
          {onLedgerSubmit ? "Zapisz zmiany" : "Zapisz transakcję"}
        </button>
      </div>
    </form>
  );
}

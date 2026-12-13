import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import {
  type BillComparisonFields,
  type BillResponse,
  type DuplicateCandidate,
} from "../../api/bills";
import { type Category } from "../../api/finance";
import { categoryOptions } from "../../lib/categories";
import { formatCalendarDate } from "../../lib/date";
import { type ReviewForm } from "./useReviewForm";
import { type ApprovalFields } from "./DocumentReview";

export function ReviewForm({
  form,
  update,
  provenance,
  onSubmit,
  pending,
  focusSupplier,
  canRegister,
  hasValidAmount,
  submitBlocked,
  categories,
  accounts,
  categoryAction,
}: {
  form: ReviewForm;
  update: (key: keyof ReviewForm, value: string) => void;
  provenance: Record<string, string>;
  onSubmit: () => void;
  pending: boolean;
  focusSupplier: boolean;
  canRegister: boolean;
  hasValidAmount: boolean;
  submitBlocked: boolean;
  categories: Category[];
  accounts: { id: string; name: string; is_active: boolean }[];
  categoryAction?: ReactNode;
}) {
  const [validateAmount, setValidateAmount] = useState(false);
  return (
    <form
      className="mt-4"
      aria-busy={pending}
      onSubmit={(event) => {
        event.preventDefault();
        setValidateAmount(true);
        onSubmit();
      }}
    >
      <fieldset
        disabled={pending || !canRegister}
        className="min-w-0 space-y-3"
      >
        <label className="block text-sm text-gray-300">
          Typ
          <select
            aria-label="Typ"
            value={form.kind}
            onChange={(e) => update("kind", e.target.value)}
            className="input mt-1 w-full"
          >
            <option value="invoice">Faktura</option>
            <option value="receipt">Paragon</option>
          </select>
        </label>
        <Field
          label="Sprzedawca"
          value={form.supplier_name}
          onChange={(v) => update("supplier_name", v)}
          note={provenance.supplier_name}
          autoFocus={focusSupplier}
          required
        />
        <Field
          label="Data sprzedaży"
          value={form.sale_date}
          onChange={(v) => update("sale_date", v)}
          type="date"
        />
        <Field
          label="Opis"
          value={form.description}
          onChange={(v) => update("description", v)}
          required
        />
        <label className="block text-sm text-gray-300">
          Kategoria
          <select
            aria-label="Kategoria"
            value={form.category_id}
            onChange={(e) => update("category_id", e.target.value)}
            className="input mt-1 w-full"
          >
            <option value="">Nie wybieraj teraz</option>
            {categoryOptions(categories)
              .filter((item) => item.is_active && item.type === "expense")
              .map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label}
                </option>
              ))}
          </select>
        </label>
        {categoryAction}
        <label className="block text-sm text-gray-300">
          Konto płatności
          <select
            aria-label="Konto płatności"
            value={form.payment_account_id}
            onChange={(e) => update("payment_account_id", e.target.value)}
            className="input mt-1 w-full"
          >
            <option value="">Nie wybieraj teraz</option>
            {accounts
              .filter((item) => item.is_active)
              .map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
          </select>
        </label>
        <Field
          label="Kwota"
          value={form.total}
          onChange={(v) => update("total", v)}
          onBlur={() => setValidateAmount(true)}
          inputMode="decimal"
          error={
            validateAmount && !hasValidAmount
              ? "Wpisz poprawną kwotę większą od zera, np. 123,45."
              : undefined
          }
          note={provenance.total}
          required
        />
        <label className="block text-sm text-gray-300">
          Waluta
          <select
            aria-label="Waluta"
            value={form.currency}
            onChange={(e) => update("currency", e.target.value)}
            className="input mt-1 w-full"
          >
            <option value="">Wybierz walutę</option>
            <option>PLN</option>
            <option>EUR</option>
            <option>USD</option>
          </select>
        </label>
        <Field
          label="Data wystawienia"
          value={form.issue_date}
          onChange={(v) => update("issue_date", v)}
          type="date"
        />
        <Field
          label="Termin płatności"
          value={form.due_date}
          onChange={(v) => update("due_date", v)}
          type="date"
        />
        <Field
          label="Numer dokumentu"
          value={form.number}
          onChange={(v) => update("number", v)}
        />
        <Field
          label="NIP sprzedawcy"
          value={form.supplier_tax_id}
          onChange={(v) => update("supplier_tax_id", v)}
        />
        <Field
          label="IBAN odbiorcy"
          value={form.payee_iban}
          onChange={(v) => update("payee_iban", v)}
        />
        <p className="text-xs text-gray-400">
          Kategoria i konto płatności są opcjonalne.
        </p>
        <button
          type="submit"
          disabled={submitBlocked || !form.currency}
          className="btn-primary"
        >
          {pending ? "Zapisywanie…" : "Zatwierdź do rejestru"}
        </button>
      </fieldset>
    </form>
  );
}

export function DuplicateChoices({
  candidates,
  current,
  selectedId,
  onAttach,
  attachTarget,
  attachTargetLoading,
  attachTargetError,
  onConfirmAttach,
  onSeparate,
  disabled,
}: {
  candidates: DuplicateCandidate[];
  current: ApprovalFields;
  selectedId: string | null;
  onAttach: (candidate: DuplicateCandidate) => void;
  attachTarget?: BillResponse;
  attachTargetLoading: boolean;
  attachTargetError: boolean;
  onConfirmAttach: (target: { id: string; version: number }) => void;
  onSeparate: () => void;
  disabled: boolean;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  const prefix = useId();
  useEffect(() => heading.current?.focus(), []);
  const canAttach =
    attachTarget?.lifecycle === "active" && attachTarget.review === "approved";
  return (
    <section
      aria-labelledby={`${prefix}-heading`}
      className="mt-4 rounded-lg border border-yellow-700 p-3"
    >
      <h3
        id={`${prefix}-heading`}
        ref={heading}
        tabIndex={-1}
        className="font-medium text-yellow-200"
      >
        Podobne wpisy w rejestrze
      </h3>
      <div className="mt-3 grid items-start gap-3 sm:grid-cols-2">
        <section
          aria-label="Bieżący dokument"
          className="min-w-0 rounded-lg bg-gray-950 p-3"
        >
          <h4 className="mb-2 text-sm font-medium text-white">
            Bieżący dokument
          </h4>
          <BillComparison
            bill={{
              ...current,
              number: current.number ?? null,
              issue_date: current.issue_date ?? null,
            }}
          />
        </section>
        <ul aria-label="Istniejące wpisy" className="min-w-0 space-y-2">
          {candidates.map((candidate) => {
            const selected = candidate.id === selectedId;
            const detailsId = `${prefix}-${candidate.id}`;
            return (
              <li
                key={candidate.id}
                className={`rounded-lg border bg-gray-950 p-3 ${selected ? "border-yellow-500" : "border-gray-800"}`}
              >
                <div id={detailsId}>
                  <BillComparison
                    bill={selected && attachTarget ? attachTarget : candidate}
                  />
                </div>
                <button
                  type="button"
                  className="btn-secondary mt-2"
                  aria-describedby={detailsId}
                  aria-pressed={selected}
                  onClick={() => onAttach(candidate)}
                  disabled={disabled || (selected && attachTargetLoading)}
                >
                  Dołącz do istniejącego
                </button>
                {selected && attachTargetLoading && (
                  <p role="status" className="mt-2 text-sm text-gray-400">
                    Pobieranie aktualnych danych wpisu…
                  </p>
                )}
                {selected && attachTargetError && (
                  <p role="alert" className="mt-2 text-sm text-red-300">
                    Nie udało się pobrać wpisu. Wybierz go ponownie.
                  </p>
                )}
                {selected &&
                  attachTarget &&
                  !attachTargetLoading &&
                  !attachTargetError &&
                  (canAttach ? (
                    <button
                      type="button"
                      className="btn-primary mt-2"
                      aria-describedby={detailsId}
                      onClick={() => onConfirmAttach(attachTarget)}
                      disabled={disabled}
                    >
                      Potwierdź dołączenie
                    </button>
                  ) : (
                    <p className="mt-2 text-sm text-yellow-200">
                      Ten wpis nie jest już dostępny do dołączenia.
                    </p>
                  ))}
              </li>
            );
          })}
        </ul>
      </div>
      <button
        type="button"
        className="btn-secondary mt-3"
        onClick={onSeparate}
        disabled={disabled}
      >
        Zarejestruj osobno
      </button>
    </section>
  );
}

function BillComparison({ bill }: { bill: BillComparisonFields }) {
  const total = bill.total_minor;
  const amount =
    total != null && bill.currency
      ? `${((total - (total % 100)) / 100).toLocaleString("pl-PL")},${String(total % 100).padStart(2, "0")} ${bill.currency}`
      : "—";
  const details = [
    ["Sprzedawca", bill.supplier_name || "—"],
    ["Numer", bill.number || "—"],
    [
      "Data wystawienia",
      bill.issue_date ? formatCalendarDate(bill.issue_date) : "—",
    ],
    ["Kwota", amount],
  ];
  return (
    <dl className="space-y-1.5 text-sm break-words">
      {details.map(([label, value]) => (
        <div key={label}>
          <dt className="text-xs text-gray-400">{label}</dt>
          <dd className="text-gray-100">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Field({
  label,
  value,
  onChange,
  onBlur,
  inputMode,
  error,
  autoFocus,
  type = "text",
  note,
  required = false,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  onBlur?: () => void;
  inputMode?: "decimal";
  error?: string;
  autoFocus?: boolean;
  type?: string;
  note?: string;
  required?: boolean;
}) {
  const errorId = useId();
  return (
    <label className="block text-sm text-gray-300">
      {label}
      {note && (
        <span className="ml-2 text-xs text-gray-500">Źródło: {note}</span>
      )}
      <input
        aria-label={label}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? errorId : undefined}
        required={required}
        type={type}
        inputMode={inputMode}
        autoFocus={autoFocus}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onBlur={onBlur}
        className="input mt-1 w-full"
      />
      {error && (
        <span
          id={errorId}
          role="alert"
          className="mt-1 block text-sm text-red-300"
        >
          {error}
        </span>
      )}
    </label>
  );
}

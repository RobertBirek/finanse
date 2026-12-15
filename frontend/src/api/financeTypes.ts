import type { AssignmentOrigin } from "./categorization";
import type { CardConfig, CardSettings } from "./creditCards";
import type { OpeningBalanceView } from "./openingBalances";
import {
  type ManualFxTransactionInput,
  type ExpenseRefundInput,
} from "./financeTransactions";

export interface Account {
  opening_balance?: OpeningBalanceView | null;
  credit_card?: CardSettings | null;
  color?: string | null;
  id: string;
  name: string;
  type: string;
  currency: string;
  /** Server-derived: never infer editability from a zero balance. */
  can_change_currency?: boolean;
  is_active: boolean;
  is_budget_account: boolean;
  balance_pln: number;
  opened_at: string;
  closed_at: string | null;
  /** Original-currency balance supplied by the ledger; balance_pln remains book value. */
  balance_source?: number;
  bank_name?: string | null;
  account_holder?: string | null;
  iban?: string | null;
  bic?: string | null;
  notes?: string | null;
}

export interface Category {
  color?: string | null;
  id: string;
  name: string;
  parent_id: string | null;
  type: "income" | "expense" | "transfer";
  is_active: boolean;
}

export interface AccountUpdateInput {
  credit_card?: CardConfig;
  color?: string | null;
  name?: string;
  currency?: string;
  type?: string;
  is_active?: boolean;
  is_budget_account?: boolean;
  closed_at?: string | null;
  bank_name?: string | null;
  account_holder?: string | null;
  iban?: string | null;
  bic?: string | null;
  notes?: string | null;
}

export interface CategoryUpdateInput {
  color?: string | null;
  name?: string;
  parent_id?: string | null;
  type?: "income" | "expense" | "transfer";
  is_active?: boolean;
}

export interface Posting {
  id: string;
  transaction_id: string;
  account_id: string | null;
  category_id: string | null;
  source_amount: number;
  source_currency: string;
  base_amount_pln: number;
  fx_rate: number;
  fx_rate_source?: string;
  is_budget_impact: boolean;
  direction: "debit" | "credit";
}

export interface ExchangeInput {
  from_account_id: string;
  to_account_id: string;
  from_amount: number;
  fx_rate?: number | null;
  transaction_date?: string;
  description: string;
}

export interface PostingInput {
  account_id: string | null;
  category_id: string | null;
  source_amount: number;
  source_currency: string;
  base_amount_pln: number;
  fx_rate: number;
  fx_rate_source: string;
  direction: "debit" | "credit";
}

export interface Transaction {
  matched_category_amount_pln?: number | null;
  annotations?:
    import("./transactionAnnotations").TransactionAnnotations | null;
  effective_description?: string;
  assignment_origin?: AssignmentOrigin | null;
  id: string;
  transaction_date: string;
  description: string;
  type: "income" | "expense" | "transfer" | "exchange" | "opening_balance";
  is_pending: boolean;
  project_id: string | null;
  source: string;
  import_batch_id?: string | null;
  import_row_id?: string | null;
  import_posting_id?: string | null;
  import_evidence_id?: string | null;
  postings: Posting[];
  updated_at?: string;
  date_metadata?: TransactionDateMetadata | null;
}

export type TransactionResponse = Transaction;

export type TransactionLedgerInput =
  | {
      kind: "transaction";
      data:
        | ManualFxTransactionInput
        | {
            transaction_date?: string;
            purchase_date?: string;
            booking_date?: string;
            description: string;
            type: string;
            is_pending?: boolean;
            source?: string;
            project_id?: string;
            postings: PostingInput[];
          };
    }
  | { kind: "manual_fx"; data: ManualFxTransactionInput }
  | { kind: "exchange"; data: ExchangeInput }
  | { kind: "refund"; data: ExpenseRefundInput };

export interface TransactionEditorResponse {
  transaction: TransactionResponse;
  ledger_editable: boolean;
  ledger_lock_reason: string | null;
}

export interface TransactionEditorUpdate {
  id: string;
  expected_updated_at: string;
  expected_date_version?: number;
  ledger?: TransactionLedgerInput;
  annotations?: import("./transactionAnnotations").TransactionAnnotationsInput;
}

export interface TransactionDateMetadata {
  purchase_date: string | null;
  booking_date: string | null;
  purchase_date_source: "manual" | "bank" | "document" | "import" | null;
  booking_date_source: "manual" | "bank" | "document" | "import" | null;
  version: number;
}

export interface TransactionDatesInput {
  id: string;
  purchase_date: string | null;
  booking_date: string;
  expected_version: number;
  expected_updated_at: string;
}

export interface FinancialSummary {
  balance_all_pln?: number;
  balance_budget_pln?: number;
  accounts: Array<{
    id: string;
    name: string;
    balance_pln: number;
    currency: string;
  }>;
  income_total_pln: number;
  expense_total_pln: number;
  net_total_pln: number;
  month: number;
  year: number;
}

export interface FinancialPeriod {
  month?: number;
  year?: number;
}

export interface CategorySpend {
  category_id: string;
  name: string;
  parent_id: string | null;
  total_pln: number;
}

export interface CategorySummary {
  month: number;
  year: number;
  groups: CategorySpend[];
  categories: CategorySpend[];
  tree?: CategorySummaryNode[];
}

export interface CategorySummaryNode extends CategorySpend {
  is_active: boolean;
  direct_total_pln: number;
  children: CategorySummaryNode[];
}

export interface CategoryGroup extends CategorySpend {
  children: CategorySpend[];
}

export interface CategoryBudget {
  id: string;
  category_id: string;
  amount_pln: number;
}

export interface BudgetStatusItem {
  category_id: string;
  name: string;
  parent_id: string | null;
  budget_amount_pln: number;
  spent_pln: number;
  remaining_pln: number;
}

export interface BudgetStatusResponse {
  history_available?: boolean;
  month: number;
  year: number;
  items: BudgetStatusItem[];
  total_budget_pln?: number;
  total_spent_pln?: number;
  remaining_pln?: number;
}

export interface ScheduledFinanceItem {
  id: string;
  name: string;
  type: "income" | "expense";
  account_id: string;
  category_id: string;
  currency: string;
  cadence: "monthly" | "annual";
  due_month: number | null;
  due_day: number;
  amount_method: "fixed" | "last_actual";
  fixed_amount_pln: number | null;
  is_active: boolean;
}

export interface FinanceSettings {
  payday_day: number;
  payday_account_id: string | null;
  forecast_horizon_days: number;
  overdue_grace_days: number;
}

export interface FinanceSettingsUpdate {
  payday_day?: number;
  payday_account_id?: string | null;
  forecast_horizon_days?: number;
  overdue_grace_days?: number;
}

export interface ScheduledFinanceItemInput {
  name: string;
  type: "income" | "expense";
  account_id: string;
  category_id: string;
  currency: string;
  cadence: "monthly" | "annual";
  due_month: number | null;
  due_day: number;
  amount_method: "fixed" | "last_actual";
  fixed_amount_pln: number | null;
}

export interface ConditionalRecurringObligation {
  id: string;
  name: string;
  condition_key: string;
  condition_state: "unknown" | "satisfied" | "not_satisfied";
  cadence: "monthly" | "annual";
  due_month: number | null;
  due_day: number;
  primary_account_id: string;
  primary_amount_minor: number;
  primary_currency: "PLN" | "EUR" | "USD";
  fallback_account_id: string;
  fallback_amount_minor: number | null;
  fallback_currency: "PLN" | "EUR" | "USD";
  is_active: boolean;
}

export type ConditionalRecurringObligationInput = Omit<
  ConditionalRecurringObligation,
  "id" | "is_active"
>;

export type ConditionalRecurringObligationFromImportInput =
  ConditionalRecurringObligationInput & {
    import_evidence_id: string;
    existing_obligation_ids: string[];
    existing_obligation_snapshot: string | null;
  };

export interface ScheduledFinanceConfirmation {
  transaction: Transaction;
}

export type CashflowStatus =
  | "due"
  | "overdue"
  | "overdue_uncertain"
  | "matched_actual"
  | "amount_unknown"
  | "match_uncertain"
  | "condition_unresolved"
  | "native_currency_forecast_unsupported"
  | "fallback_amount_unknown";

type CashflowSuggestionCommon = {
  name: string;
  type: "income" | "expense";
  due_date: string | null;
  amount_pln: number | null;
  amount_minor?: number | null;
  currency?: string;
  status: CashflowStatus;
  included_in_forecast: boolean;
  actual_transaction_id: string | null;
  resolution?: "linked" | "not_performed" | null;
  source_key: string;
  exclusion_reasons: string[];
};
export type CashflowSuggestion =
  | (CashflowSuggestionCommon & {
      source: "recurring";
      scheduled_item_id: string;
      financial_document_id: null;
    })
  | (CashflowSuggestionCommon & {
      source: "financial_document";
      scheduled_item_id: null;
      financial_document_id: string;
    })
  | (CashflowSuggestionCommon & {
      source: "conditional_recurring_obligation";
      scheduled_item_id: null;
      financial_document_id: null;
      conditional_recurring_obligation_id: string;
    });

export interface CashflowBudgetSummary {
  total_budget_pln: number;
  total_spent_pln: number;
  remaining_pln: number;
}

export type CashflowDay = { date: string; projected_balance_pln: number };

export interface CashflowShortfall {
  date: string;
  missing_pln: number;
  at_opening: boolean;
}

export interface CashflowWindow {
  days: number;
  end_date: string;
  closing_balance_pln: number;
  lowest_balance_pln: number;
  first_shortfall: CashflowShortfall | null;
  has_exclusions: boolean;
}

export interface CashflowForecast {
  available_today_pln?: number | null;
  first_shortfall?: CashflowShortfall | null;
  loan_installments?: {
    loan_id: string;
    loan_name: string;
    installment_id: string;
    due_date: string;
    remaining_pln: number;
    status: "included" | "possible_duplicate" | "account_unavailable";
    possible_sources: string[];
  }[];
  last_payday: string;
  next_payday: string;
  opening_balance_pln: number;
  projected_balance_before_next_payday_pln: number | null;
  safe_daily_limit_pln: number | null;
  lowest_balance_pln: number;
  lowest_balance_before_payday?: CashflowDay;
  days: CashflowDay[];
  suggestions: CashflowSuggestion[];
  budgets: CashflowBudgetSummary;
  has_excluded_obligations?: boolean;
  has_excluded_obligations_before_payday?: boolean;
  excluded_obligation_reasons?: string[];
}

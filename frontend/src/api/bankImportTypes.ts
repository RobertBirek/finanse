import type { ScheduleResult } from "./loanScheduleImports";

export type ImportCurrency = "PLN" | "EUR" | "USD";
export type ImportKind = "statement" | "loan_schedule";
export type ImportTransactionKind =
  "expense" | "income" | "expense_refund" | "transfer" | "exchange";
export interface SourcePosition {
  page: number | null;
  line: number;
  section: string | null;
}
export interface ImportCheck {
  code: string;
  required: boolean;
  result: "passed" | "failed" | "unavailable";
  expected: number | null;
  actual: number | null;
}
export interface VeloCardCharge {
  row_key: string;
  kind: "principal" | "plan_interest" | "cash_interest";
  booking_date: string;
  amount_pln: number;
}
export interface VeloCardBreakdown {
  due_date: string | null;
  cycle_debt_pln: number | null;
  minimum_pln: number | null;
  installment_original_principal_pln?: number | null;
  future_installment_principal_pln: number | null;
  komfort_installment: {
    principal_pln: number;
    interest_pln: number;
    total_pln: number;
    included_in_minimum: boolean;
  } | null;
  unassigned_installment_charges: VeloCardCharge[];
  cash_interest_charges: VeloCardCharge[];
}
export interface ImportSource {
  id: string;
  batch_id: string;
  document_id: string;
  sha256: string;
  original_name: string;
  bank: "velo" | "ing" | "revolut" | null;
  layout: string | null;
  parser_version: string | null;
  processing_state: "queued" | "processing" | "ready" | "error" | "unsupported";
  validation_state: "passed" | "needs_review" | "blocked";
  current_revision_id: string | null;
  candidate_revision_id?: string | null;
  candidate_parser_version?: string | null;
  candidate_checks?: ImportCheck[];
  schedule_activations?: {
    source_revision_id: string;
    result: ScheduleResult;
  }[];
  checks: ImportCheck[];
  warnings: string[];
  has_account_reference?: boolean;
  auto_post?: AutoPostSummary | null;
  velo_card_breakdown?: VeloCardBreakdown | null;
}
export interface AutoPostSummary {
  id: string;
  state: "queued" | "done";
  reason: string | null;
  posted_count: number;
  review_count: number;
  manual?: boolean;
}
export interface StatementAutoPostSettings {
  enabled: boolean;
  expense_category_id: string | null;
  income_category_id: string | null;
}
export interface BankStatementRow {
  key: string;
  position: SourcePosition;
  booking_date: string | null;
  operation_date: string | null;
  started_at: string | null;
  completed_at: string | null;
  description: string;
  amount: number;
  fee: number;
  currency: ImportCurrency;
  state: "posted" | "pending" | "reverted" | "cancelled" | "unknown";
  balance_after: number | null;
  bank_reference: string | null;
  raw: Record<string, unknown>;
}
export interface CardHeaderDecision {
  account_id: string;
  period_start: string;
  period_end: string;
  due_date: string;
  debt_pln: number;
  minimum_pln: number;
  debt_definition_confirmed: boolean;
}
export interface ImportDecision {
  remember_recipient?: boolean;
  group_id: string;
  row_ids: string[];
  action: "create" | "link" | "defer" | "card_plan";
  kind?: ImportTransactionKind | null;
  account_id?: string | null;
  other_account_id?: string | null;
  category_id?: string | null;
  existing_transaction_id?: string | null;
  fee_category_id?: string | null;
  manual_rate?: string | null;
  acknowledgements: string[];
  card_header?: CardHeaderDecision | null;
}
export interface ImportGroup {
  id: string;
  version: number;
  state: "draft" | "ready" | "committed" | "deferred";
  row_ids: string[];
  decision: ImportDecision | null;
}
export interface ImportBatch {
  id: string;
  kind: ImportKind;
  version: number;
  archived_at: string | null;
  commit_state: "not_committed" | "partial" | "committed";
  sources: ImportSource[];
  unresolved_count: number;
  groups: ImportGroup[];
}
export interface ImportRow {
  can_remember_recipient?: boolean;
  recipient_category_id?: string | null;
  id: string;
  source_id: string;
  revision_id: string;
  source_key: string;
  position: SourcePosition;
  kind: ImportKind;
  bank_fields: BankStatementRow | null;
  schedule_fields: Record<string, unknown> | null;
  candidate_ids: string[];
  decision: ImportDecision | null;
  auto_post_reason?: string | null;
}
export interface ImportRowPage {
  items: ImportRow[];
  total: number;
  offset: number;
  limit: number;
}

export interface RecurringExpenseProposal {
  target: "new_schedule";
  merchant: string;
  frequency: "monthly" | "annual";
  amount_kind: "stable" | "variable";
  amount_minor: number | null;
  currency: ImportCurrency;
  formal_deadline: null;
}

export interface RecurrenceEvidence {
  strong_identity: string;
  economic_identity: string | null;
  source: "actual" | "bank_import";
  occurred_on: string;
  amount_minor: number;
  currency: ImportCurrency;
}

export interface ExistingConditionalObligation {
  id: string;
  name: string;
  cadence: "monthly" | "annual";
  due_day: number;
  primary_amount_minor: number;
  primary_currency: ImportCurrency;
}

export interface RecurringExpenseProposalResponse {
  status: "proposed" | "blocked" | "uncertain";
  reason: string | null;
  proposal: RecurringExpenseProposal | null;
  evidence: RecurrenceEvidence[];
  existing_conditional_obligations: ExistingConditionalObligation[];
  existing_conditional_obligation_snapshot: string | null;
}

export interface SettlementRow {
  id: string;
  description: string;
  date: string | null;
  amount: number;
  currency: string;
  status: "settled" | "link" | "create" | "review";
  reason: string;
  kind?: "expense" | "income" | null;
  category_id?: string | null;
  plan?: { id: string; name: string } | null;
  target?: { id: string; description: string; date: string } | null;
  acknowledgement?: string | null;
}

export interface SettlementPreview {
  batch_id: string;
  account_id: string;
  version: number;
  fingerprint: string;
  rows: SettlementRow[];
}

export interface SettlementIntent {
  account_id: string;
  fingerprint: string;
  selection: { row_id: string; category_id?: string }[];
  acknowledgements: string[];
  confirmed: true;
}
export interface ImportUploadResult {
  source: ImportSource;
  is_duplicate: boolean;
  existing_batch_id: string | null;
}
export interface ImportJob {
  id: string;
  source_id: string;
  revision_id: string;
  state: ImportSource["processing_state"];
  attempt: number;
  error_code: string | null;
}
export interface ExistingCandidate {
  transaction_id: string;
  account_posting_id: string;
  strength: "strong" | "possible";
  reasons: string[];
  conflicts: string[];
}
export interface FrozenQuote {
  currency?: ImportCurrency;
  requested_date?: string;
  effective_date?: string;
  rate?: string;
  source?: string;
  base_amount?: number;
  base_pln?: number;
  from_rate?: string;
  to_rate?: string;
  from_source?: string;
  to_source?: string;
  quote_date?: string;
}
export interface FrozenPosting {
  account_id: string | null;
  category_id: string | null;
  source_amount: number;
  source_currency: ImportCurrency;
  base_amount_pln: number;
  fx_rate: string;
  fx_rate_source: string;
  direction: "debit" | "credit";
}
export interface FrozenOperation {
  kind: ImportTransactionKind;
  component: "main" | "fee";
  row_ids: string[];
  booking_date: string;
  purchase_date: string | null;
  description: string;
  quote: FrozenQuote;
  postings: FrozenPosting[];
}
export interface FrozenGroup {
  group_id: string;
  action: "create" | "link";
  operations: FrozenOperation[];
  transaction_id?: string;
  links?: {
    row_id: string;
    posting_id: string;
    component: "whole";
    attributed_source_amount: number;
  }[];
  card_statement?: {
    source_id: string;
    account_id: string;
    data: Record<string, unknown>;
  };
}
export interface ImportPreview {
  id: string;
  batch_id: string;
  version: number;
  request_hash: string;
  groups: FrozenGroup[];
  quotes: FrozenQuote[];
  new_transaction_count: number;
  linked_count: number;
  unresolved_count: number;
  warnings: string[];
}
export interface CommitRequest {
  preview_id: string;
  request_hash: string;
}
export interface CommitResult {
  receipt_id: string;
  batch_id: string;
  request_hash: string;
  transaction_ids: string[];
  linked_row_ids: string[];
  remaining_group_ids: string[];
  commit_state: ImportBatch["commit_state"];
}
export interface DecisionUpdate {
  expected_version: number;
  decisions: ImportDecision[];
}
export interface PreviewRequest {
  expected_version: number;
  group_ids: string[];
  acknowledgements: string[];
}
export interface RowFilters {
  unresolved_only?: boolean;
  source_id?: string;
  revision_id?: string;
  offset?: number;
  limit?: number;
}
export interface Keyed {
  idempotencyKey: string;
}

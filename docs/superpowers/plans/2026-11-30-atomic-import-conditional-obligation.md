# Atomowe tworzenie warunkowego zobowiązania z dowodu importu

> Status: zatwierdzone przez użytkownika do lokalnej implementacji. Bez push,
> merge, CI ani wdrożenia.

## Cel i granice

Jedna, wyraźnie zainicjowana operacja ma utworzyć deklarację
`ConditionalRecurringObligation` z **dokładnego** `ImportEvidence`, najwyżej
jeden raz dla danego ownera i dowodu, nawet przy równoległych kartach albo
różnych kluczach idempotencji. Operacja ponownie sprawdza właściciela, rachunek,
posting i native amount dowodu tuż przed zapisem.

Nie zmienia zwykłego `POST /cashflow/conditional-obligations`, nie tworzy
`FinancialTransaction` ani `Posting`, nie oblicza FX/PLN i nie wprowadza
deduplikacji po nazwie, kwocie lub blokadzie rachunku. Ręczny POST nadal może
utworzyć legalne, odrębne deklaracje, w tym o takich samych danych biznesowych.

## Kontrakt

1. Historia transakcji udostępnia pojedyncze `import_evidence_id` obok
   `import_batch_id`, `import_row_id` i `import_posting_id`; brak albo wiele
   dowodów daje `null`, więc UI nie może udawać jednoznaczności.
2. Nowy `POST /finance/cashflow/conditional-obligations/from-import` wymaga
   `Idempotency-Key` oraz ciała `ConditionalRecurringObligationCreate` z
   `import_evidence_id`.
3. Zwraca istniejący zapis dla tego samego ownera, action, key i dokładnie
   tego samego canonical requestu. Ponowne użycie klucza z innym ciałem zwraca
   konflikt. Powtórzenie z drugim kluczem dla tego samego dowodu zwraca
   istniejące zobowiązanie, nie drugi wpis.
4. Zapis jest odrzucany, jeśli dowód nie należy do ownera, nie wskazuje
   bank-importowanego wydatku, posting nie jest rachunkiem ownera albo
   request nie zgadza się z dowodem (`primary_account_id`, waluta lub
   bezwzględna kwota native). Niepewny/niepełny dowód nie przechodzi.
5. Odpowiedź jest standardowym `ConditionalRecurringObligationResponse`;
   receiptem jest `FinanceCommandReceipt` z action
   `conditional_obligation.create_from_import`.

## Zadania TDD

### 1. Kontrakt danych i migracja

**Pliki:** `backend/app/finance/models.py`,
`backend/app/finance/imports/models.py`,
`backend/migrations/versions/<revision>_conditional_obligation_import_evidence.py`,
`backend/tests/test_finance/test_conditional_recurring_obligations_migration.py`

1. Najpierw dodać offline testy grafu Alembic i DDL:
   - jedna głowa po `d4e5f6a7b8c9`;
   - nullable `import_evidence_id`;
   - FK owner-scoped `("import_evidence_id", "user_id")` do
     `bank_import_evidence ("id", "user_id")`;
   - `UNIQUE ("user_id", "import_evidence_id")` (wiele manualnych rekordów
     bez dowodu pozostaje legalne);
   - downgrade najpierw bierze `ACCESS EXCLUSIVE` i odmawia przed DDL, gdy
     istnieje powiązane zobowiązanie.
2. Zielona implementacja:
   - dodać redundantny, lecz wymagany przez PostgreSQL composite unique
     `uq_bank_import_evidence_owner` do `ImportEvidence`;
   - model deklaracji dostaje nullable `import_evidence_id`, composite FK i
     unique constraint;
   - migracja addytywnie dodaje unique do evidence, kolumnę, FK i unique
     constraint do deklaracji;
   - downgrade lockuje tabelę deklaracji, sprawdza tylko nie-null linki i
     odmawia bez częściowego DDL; po bezpiecznej odmowie usuwa constraints,
     kolumnę i redundantny unique evidence.

### 2. Serwis i HTTP import-specific

**Pliki:** `backend/app/finance/schemas.py`,
`backend/app/finance/conditional_recurring_obligations.py`,
`backend/app/finance/router.py`,
`backend/tests/test_finance/test_conditional_recurring_obligations.py`,
`backend/tests/test_finance/test_conditional_recurring_obligations_integration.py`

1. Napisać najpierw testy czerwone dla:
   - obligatoryjnego UUID dowodu i nagłówka idempotencji;
   - zgodnego owner-scoped dowodu zapisującego deklarację oraz receipt bez
     zmiany licznika transakcji/postings;
   - retry tym samym kluczem dającego ten sam ID; ten sam klucz z innym
     payloadem daje konflikt;
   - drugi klucz z tym samym dowodem daje ten sam ID;
   - cudzego/missing dowodu, podmienionego rachunku, waluty albo kwoty,
     transferu/innego źródła i niepełnego postingu nie zapisuje;
   - zwykły endpoint nadal pozwala na dwa legalne manualne rekordy.
2. Dodać `ConditionalRecurringObligationFromImportCreate` jako kompozycję
   danych create plus `import_evidence_id` (extra forbidden), a nie rozszerzać
   zwykłego kontraktu.
3. Dodać domain error ze stabilnym kodem/statusami 404 dla niewidocznego
   dowodu, 409 dla retry z innym payloadem/istniejącego nieważnego konfliktu
   i 422 dla niezgodności dowodu. Router ma commit/rollback wyłącznie dla
   nowej komendy.
4. Serwis:
   - bierze transakcyjną advisory lock na `(owner, action, idempotency key)`,
     potem sprawdza receipt i hash canonical JSON;
   - odczytuje `ImportEvidence`, `Posting` i `FinancialTransaction`
     `FOR UPDATE`, z predykatami ownera; sprawdza `transaction.source ==
     "bank_import"`, `type == "expense"`, konto na postingu oraz kwotę/walutę;
   - waliduje oba konta przez istniejące `_validate_accounts`;
   - próbuje zapisać deklarację w `begin_nested()`, aby przechwycić naruszenie
     unique bez zatruwania zewnętrznej transakcji; po konflikcie odczytuje
     owner-scoped rekord po exact evidence i zwraca go;
   - w sukcesie lub reużyciu zapisuje receipt z response JSON oraz flushuje.
     Żadna ścieżka nie wywołuje serwisu transakcji/księgi.

### 3. Konkurencja PostgreSQL i downgrade

**Pliki:** `backend/tests/test_finance/test_conditional_recurring_obligations_integration.py`

1. Użyć dwóch `AsyncSession`/transakcji i `asyncio.gather` na wspólnym
   synthetic `ImportEvidence`; różne Idempotency-Key. Obie odpowiedzi kończą
   się prawidłowo tym samym zobowiązaniem, a SQL count wynosi jeden.
2. Powtórzyć ten sam request/klucz jako retry; potwierdzić jeden receipt,
   jeden link i brak zmian ledgeru.
3. Sprawdzić owner isolation, dowód innego rachunku oraz drugi, odrębny dowód
   (może utworzyć drugi wpis).
4. Te testy mają marker `integration` i używają istniejącego guarded fixture.
   Lokalny brak `ADVISOR_TEST_DB_PERMIT` jest raportowany jako blokada przed
   I/O; testu nie wolno omijać ani zmieniać guarda. Gotowe testy uruchomi
   oficjalne permit-guarded CI dopiero po odrębnej zgodzie na publikację.

### 4. Frontend i UI

**Pliki:** `backend/app/finance/schemas.py`, `backend/app/finance/queries.py`,
`frontend/src/api/finance.ts`,
`frontend/src/components/finance/TransactionSearch.tsx`,
`frontend/src/components/finance/imports/RecurringExpenseProposal.tsx`,
`frontend/src/components/finance/imports/RecurringExpenseProposal.test.tsx`,
`frontend/src/components/finance/TransactionSearch.test.tsx`

1. Test-first: historia przekazuje exact evidence ID; importowy formularz
   walutowy używa nowego hooka, wysyła evidence ID i nagłówek z jednorazowym
   UUID przechowywanym do retry, nie zwykły create. Błąd command pokazuje
   komunikat i zachowuje ten klucz dla „Ponów”.
2. Testy PLN potwierdzają, że nadal trafia do zwykłego edytowalnego formularza
   harmonogramu i nie wywołuje endpointu importowego. Test EUR/USD potwierdza
   native amount, `unknown`, evidence ID i brak PLN/FX.
3. Gdy exact evidence ID brakuje, nie otwierać działania importowego; nie
   próbować odzyskiwać dowodu przez nazwę, kwotę ani pierwszy debit.

### 5. Weryfikacja i dokumentacja

1. Backend offline: focused pytest, Ruff, mypy/compileall, `alembic heads`,
   migracyjny test DDL i `git diff --check`.
2. Frontend: focused i pełny Vitest, ESLint, TypeScript i build.
3. Uruchomić permit-guarded integration command normalnie; jeśli brak permitu,
   odnotować jego oczekiwane zatrzymanie przed I/O. Nie uruchamiać CI, push,
   merge ani deploy.
4. Zaktualizować `CHANGELOG`, `TASKS`, `JOURNAL`: kontrakt exact evidence,
   DB uniqueness, testy, wynik i ograniczenie permitu.

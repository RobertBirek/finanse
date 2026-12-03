# Rozbudowa finansów po audycie

Użytkownik zatwierdził realizację całego audytu, etapami implementacyjnymi na jednej gałęzi i jednym wydaniem. Historia budżetów zaczyna się od wdrożenia. Symulator ma obsługiwać raty, PLN/EUR/USD i edytowalny kurs referencyjny z istniejącego źródła.

## Stan implementacji

- [x] Zachowanie okresu w linkach do ustawień budżetu.
- [x] Bieżące saldo z zapytania kont zamiast miesięcznego podsumowania.
- [x] Ponowienie zapytania prognozy po błędzie.
- [x] Podstawowy raport sześciu miesięcy i różnica wydatków względem poprzedniego miesiąca.
- [x] Raport różnic kategorii z przejściem do transakcji składających się na wynik.
- [x] Rozstrzyganie niepewnych płatności przez wybór istniejącej transakcji lub decyzję „Jeszcze niewykonana”.
- [x] Model powiązań dla wystąpienia harmonogramu z unikalnością przypisania płatności, blokadami domenowymi i idempotencją. Aktualizacja i usunięcie transakcji muszą ponownie walidować decyzję.
- [x] Lista „Do sprawdzenia” z istniejących danych płatności, dokumentów i importów, z akcjami rozwiązującymi problem.
- [x] Wersje budżetów obowiązujące od miesiąca, stan początkowy od miesiąca wdrożenia, starsze okresy z jawnym brakiem historycznego planu.
- [x] Symulator rat i walut na wspólnym silniku prognozy. Jawny kurs referencyjny z datą, edycja kursu i oddzielna prowizja. Decimal i najmniejsze jednostki waluty. Zachowanie statusu niepełnej prognozy.
- [x] Zapis wyników uzgodnień salda przez jawne działanie, historia i data ostatniego zgodnego uzgodnienia na koncie. Historyczne zmiany księgi unieważniają aktualność wyniku.
- [ ] Testy właściciela, współbieżności, idempotencji, granic miesięcy, hierarchii budżetów, kursów, rat i niepełnej prognozy.
- [ ] Przeglądarkowe testy pełnych przepływów na danych syntetycznych, mobile i klawiatura.
- [ ] Jeden PR, pełne CI i odbiór dokładnego main.
- [ ] Pakiet migracji, świeża kopia i próba odtworzenia, zgodny rollback aplikacji oraz akceptacja dokładnych obrazów i migracji przed produkcją.
- [ ] Po odbiorze produkcji zastosowanie skilla finanse-post-deploy-cleanup.

## Istniejąca logika do wykorzystania

- Doradca używa finance/cashflow_scenario.py do symulacji pojedynczego wydatku i finance/spending_comparison.py do porównania okresów.
- FinanceCommandReceipt przechowuje potwierdzenia harmonogramu. Ręczne powiązania wymagają oddzielnego modelu z ograniczeniami bazy.
- balance_reconciliation.py wykonuje porównanie bez zapisu.
- Budżety są obecnie pojedynczym limitem na kategorię. Istniejący interfejs API należy zachować dla dotychczasowych klientów.

## Warunki wydania

Zmiany budżetów i decyzji mają migracje chroniące zapisane dane przed downgrade. Stary obraz aplikacji nie jest automatycznie zgodny z nowym schematem: w szczególności nie zna wersji budżetów ani ochrony przypisanych transakcji. Przed produkcją konieczny jest osobny, sprawdzony wariant rollbacku dla docelowego schematu oraz pełna próba odtworzenia świeżej kopii, zgodnie z `/deploy`.

# P12 — Centrum kontroli zadłużenia

## Zakres i źródła

Punktem wyjścia jest P11, rewizja `1383db6`. Widok `/finances/loans`
korzysta z dotychczasowych odczytów umów, Allegro Pay, kart i obserwacji
z wyciągów. Dodaje wspólne zapytanie o rachunki przez `useAccounts`.
Uprawnienia i filtrowanie właściciela pozostają w istniejących endpointach.
Panel nie wprowadza zapisu, migracji ani zmian w zasadach księgowania.

## Ustalenia i decyzje

1. **Wysoki priorytet.** W `frontend/src/pages/FinanceLoans.tsx:175`
   przegląd 30 dni pomijał raty sprzed dzisiaj. Wystarczyła jedna częściowo
   pokryta rata z wczoraj, by lista przyszłych rat była pusta. Nowy panel
   rozdziela zaległości i przyszłe terminy. Zaległość to niepokryta część
   raty z terminem przed dzisiejszą lokalną datą. Nieprzypisany przelew
   może powodować pozorną zaległość.
2. **Wysoki priorytet.** Przy jednej karcie, planie i wyciągu ich kwoty
   mogą opisywać to samo zadłużenie. Zgodnie z
   `backend/app/finance/credit_card_views.py:37–55` kapitał planu i minimum
   z wyciągu mają różne znaczenie. Saldo zadłużenia karty jest liczone raz.
   Pozostałe minimum z najnowszego wyciągu ma oddzielny termin. Kapitał
   planów karty i pozycje z wyciągów Velo nie zwiększają sumy.
3. **Średni priorytet.** W `frontend/src/pages/FinanceLoans.tsx:344`
   zwinięcie szczegółów mogło sugerować brak zobowiązań. Panel pozostaje
   widoczny po zwinięciu, a link z umowy lub Allegro Pay prowadzi do
   właściwych szczegółów. Dla kart otwiera ustawienia konkretnej karty.

## Jak czytać wynik

- Suma rat obejmuje pozostałe kwoty z aktywnych harmonogramów umów
  i zakupów Allegro Pay, z kosztami. Kwoty pochodzą z pól w groszach.
  Wpłaty częściowe zmniejszają należność po przypisaniu. Kilka rat z tym
  samym terminem w jednej pozycji ma wspólną kwotę na ten dzień.
- Ujemne salda rachunków typu kredyt lub karta poza rozpoznanymi planami
  widnieją osobno w wartości księgowej PLN. Widok nie szacuje kursów,
  kosztów spoza harmonogramów ani zobowiązań niezarejestrowanych w aplikacji.
- Duplikat rachunku w źródłach, brak planu umowy, błąd pobierania,
  niespójna suma lub przekroczenie bezpiecznego zakresu liczb całkowitych
  wstrzymują podsumowanie i prognozę. Pozostałe pozycje można przejrzeć.
- Prognoza przy terminowej spłacie i bez nowych zobowiązań jest ostatnim
  terminem niepokrytych rat. Zaległości, otwarty dług karty, niezweryfikowane
  obserwacje z wyciągów i wskazania do sprawdzenia blokują prognozę.
  Wówczas ostatni termin w planie ma wyłącznie znaczenie informacyjne.
  Nie modelujemy dostępności gotówki ani nowych odsetek poza planem.

## Odbiór

`debtProjection.test.ts` sprawdza między innymi datę graniczną, płatności
częściowe, dwa źródła dla jednego rachunku, uzgodnienie wyciągu, brak planu
i zakres liczb. W `loans.spec.ts` scenariusze obejmują komputer i telefon,
oba motywy, sterowanie klawiaturą, dostępność, błąd odczytu harmonogramu,
prognozę i przejście do szczegółów. Próby wykorzystują dane syntetyczne.

# P10 — Uzgadnianie rat z przelewami

## Stan wyjściowy

W d104dfb w pliku `backend/app/finance/loans.py` ręczne wyszukiwanie
wymagało otwarcia konkretnej raty. Mogło pokazać przelew przypisany już
do Allegro Pay, który zapis następnie odrzucał. Wspólne zapytanie
`eligible_transfers` wyklucza takie operacje oraz inne przypisane przelewy.

## Reguły i granice

- Dla właściciela aktywnej umowy liczą się zaksięgowane przelewy PLN do dziś,
  z dwoma przeciwstawnymi zapisami tej samej kwoty, z rachunku spłaty na
  rachunek zadłużenia. Źródłem są dane aplikacji.
- W aktualnym harmonogramie data przelewu musi pokrywać się z terminem,
  a kwota z pozostałą należnością co do grosza. Wiele rat lub przelewów
  dla tej pary wymaga ręcznego wyboru. Inne daty i wpłaty częściowe można
  obsłużyć w szczegółach raty.
- Odczyt nie zmienia danych. Identyczność daty i kwoty może być przypadkowa,
  dlatego użytkownik potwierdza każde przypisanie. Serwis sprawdza właściciela,
  blokuje rekordy i ponownie wyznacza dopasowanie. Skrót porównuje stan
  propozycji i nie zastępuje autoryzacji.
- Zapis i cofnięcie dotyczą wyłącznie powiązania. Zmienia się pozostała
  należność w harmonogramie. Kwoty i salda w księdze pozostają bez zmian.

## Odbiór

W `test_loans.py` sprawdzić zakres właściciela, niezmienność księgi po
ponowieniu, dopłatę, wyłączenie planu, wpłatę oczekującą, inną datę,
konkurencyjne raty oraz HTTP 409 po pojawieniu się drugiego przelewu.
W `loans.spec.ts` sprawdzić na telefonie i komputerze potwierdzenie z klawiatury,
przejście do ręcznej decyzji oraz komunikat po utracie aktualności.

## P11 — Dni wolne, różnice kwot i kilka przelewów

### Ustalenia na 6516f4d

1. Średni priorytet. W `backend/app/finance/loan_reconciliation.py:75`
   termin w Nowy Rok wykluczał księgowanie 31 grudnia i 2 stycznia.
   Nowy filtr obejmuje cały ciąg wolnych dni wraz z sąsiednimi dniami
   roboczymi. Dla terminu roboczego pozostaje ten sam dzień.
2. Średni priorytet. W `backend/app/finance/loans.py:240` dwa przelewy
   wymagały oddzielnych zapisów. Przerwanie pracy po pierwszym zostawiało
   częściowo pokrytą ratę. Teraz jedno żądanie obejmuje identyfikatory
   wszystkich widocznych przelewów i skrót propozycji.
3. Średni priorytet. W `PaymentReview.tsx:36` widok zakładał pełną zgodność
   kwoty. Teraz pokazuje kwoty i daty składowe, sumę oraz pozostałą należność
   lub nadwyżkę. Różnica jednego grosza pozostaje widoczna.

### Kwalifikacja i zapis

Kalendarz obejmuje weekendy i cykliczne polskie święta według
[ustawy o dniach wolnych od pracy](https://eli.gov.pl/api/acts/DU/2025/296/text/T/D20250296L.pdf).
To wskazówka do przeglądu. Harmonogram umowy pozostaje bez zmian.
Kalendarz nie uwzględnia indywidualnych zasad banku, jednorazowych dni wolnych
ani pełnej historii przepisów. Przed terminem można wskazać wyłącznie
wpłaty zaksięgowane do dziś.

Dokładne dopasowanie z P10 ma pierwszeństwo. Przelewy objęte sporem
o dokładne dopasowanie pozostają zarezerwowane do ręcznej decyzji.
Z pozostałych wpłat można zatwierdzić cały jednoznaczny zestaw, którego
suma nie przekracza należności. Aplikacja nie wybiera podzbiorów.
Przy wspólnej wpłacie dla kilku rat lub przekroczeniu należności przez
kilka wpłat użytkownik sprawdza raty ręcznie. Pojedyncza nadwyżka
nie otrzymuje tokenu. System nie klasyfikuje jej jako prowizji.

Serwis blokuje umowę, ratę i transakcje w stabilnej kolejności, weryfikuje
właściciela, ponownie sprawdza skład grupy i zapisuje powiązania w jednej
transakcji. Ponowienie kompletnego przypisania jest bezpieczne. Po odpięciu
jednej z kilku wpłat stara propozycja wymaga odświeżenia. Każde powiązanie
można cofnąć osobno. Księga i oryginalne dokumenty pozostają bez zmian.

### Weryfikacja

- `test_loan_payment_dates.py` obejmuje weekend, przełom roku, Wielkanoc,
  Boże Ciało i zmianę kalendarza w grudniu 2025.
- `test_loans.py` sprawdza obcego właściciela, próbę podmiany zestawu,
  ponowienie, częściowe odpięcie, zmianę listy, nakładanie terminów,
  niedopłatę i nadwyżkę. Porównuje księgę przed operacjami i po nich.
- `loans.spec.ts` obejmuje telefon i komputer, oba motywy dla grupy,
  klawiaturę, jedno żądanie, brak akcji zapisu dla nadwyżki i widoczną
  kwotę pozostałą po spłacie częściowej. Dane są syntetyczne.

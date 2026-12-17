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

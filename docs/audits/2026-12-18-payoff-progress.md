# P15 · Monitorowanie nadpłat

Przegląd względem 9cf80ce. W widoku kredytów przygotuj plan z aktywnych
harmonogramów, sprawdź założenia i porównaj spłaty. Przy rekomendacji
z nadpłatami wybierz „Zapisz plan do monitorowania”. Rozwiń „Postęp planu
spłaty”, aby wrócić do celów po ponownym otwarciu strony.

Dla każdego kredytu i miesiąca wpisz łączną nadpłatę kapitału potwierdzoną
przez bank. Jeśli w tym samym miesiącu nadpłacono 100 zł i potem 50 zł,
skoryguj potwierdzenie do 150 zł. Wpisanie 0 wycofuje potwierdzenie.
Odczyt zwykłych rat korzysta z istniejących powiązań w aplikacji.
Powiązań przelewów i nadpłat użytkownika nie sumujemy.

## Ryzyka i zabezpieczenia

- **P1. Zapis nieaktualnego celu.** Zmiana prognozy lub harmonogramu po
  podglądzie powoduje konflikt. W `backend/app/finance/payoff_progress.py:65–132`
  serwer ponownie przygotowuje plan, sprawdza skrót wejścia i wyniku oraz
  pobiera cele z własnej symulacji. Ręczne scenariusze i spłata bez nadpłat
  nie tworzą celów. Identyfikator żądania umożliwia powtórzenie zapisu.
- **P1. Obcy plan lub utrata korekty.** Odczyt i zmiana w
  `payoff_progress.py:178–240` sprawdzają właściciela. Blokada właściciela,
  blokady wierszy i wersja planu chronią równoległe operacje. Korekta
  zastępuje kwotę. Odrzucamy potwierdzenia przyszłych miesięcy.
  Plan zarchiwizowany jest tylko do odczytu. Datą oceny celów pozostaje
  dzień archiwizacji. Zapis kolejnego planu wymaga zamknięcia poprzedniego.
- **P1. Zawyżony postęp.** W `payoff_progress.py:135–175` zaliczamy dla
  każdego celu mniejszą z kwot planowanej i potwierdzonej. Widok
  `frontend/src/components/finance/loans/PayoffProgress.tsx` wyodrębnia
  nadwyżki i planowane prowizje. Po zmianie rewizji ostrzega zamiast
  wyświetlać pokrycie rat z innego harmonogramu.
- **P2. Zakres danych.** Wynik mierzy wyłącznie realizację nadpłat
  w pełnych miesiącach prognozy. Dane o nadpłatach pochodzą z deklaracji
  użytkownika. Nie potwierdzają rzeczywistego salda kredytu, uzyskanych
  oszczędności ani całkowitego oddłużenia. Korygowanie kwoty zachowuje
  aktualną wartość bez historii każdej edycji. Odczyt historii pobiera
  wszystkie plany właściciela po rozwinięciu panelu.

## Migracja i odbiór

Migracja `89d13a760bec` → `2a683c1d9e47` tworzy puste tabele
`payoff_plans` i `payoff_targets`, indeks jednego aktywnego planu na
właściciela i klucze złożone powiązane z rewizją harmonogramu. Nie przenosi
danych ani nie zmienia księgi. Cofnięcie schematu jest blokowane po zapisie
planu, również zarchiwizowanego. Wydanie wymaga procedury `/deploy`,
weryfikacji kopii i oddzielnego planu powrotu aplikacji.

`test_payoff_progress.py` sprawdza izolację, wersje, korektę, ponowienie,
brak zapisów księgowych i rozdzielenie celów. `test_payoff_migration.py`
sprawdza migrację w obie strony i ochronę danych. Scenariusze
`payoff-preparation.spec.ts` i `payoff-progress.spec.ts` obejmują zapis,
odczyt po odświeżeniu, korektę i archiwizację na telefonie i komputerze
z syntetycznym API. Nie wykonano testów na portfelu produkcyjnym.

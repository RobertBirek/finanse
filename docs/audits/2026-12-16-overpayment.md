# Symulacja nadpłaty w widoku kredytów

Audyt zakresowy dla P3 z 16 grudnia 2026. Baza `bd2ff58`, kontynuacja
[przeglądu finansów](2026-12-14-ux-finance.md). Zakres obejmuje zwykły
kredyt w PLN i porównanie trzech scenariuszy na dzień zapłaty raty.

## Źródła i ryzyka

1. **Wysoki priorytet.** `backend/app/finance/loans.py:443–461` sumuje kapitał,
   odsetki i opłaty, a następnie odejmuje wpłaty. Przy częściowej spłacie
   potraktowanie wyniku jako kapitału zniekształciłoby kolejne odsetki.
   Także saldo po racie w `loan_schedule_models.py:146` jest opcjonalną
   pozycją planu. W formularzu wymagamy kapitału potwierdzonego na dzień
   symulacji. Test API odrzuca brak kapitału i próbę podania ID umowy.
2. **Wysoki priorytet.** `backend/app/finance/loan_schemas.py:73–93` nie
   opisuje zasad zmiany stopy ani prowizji. Kwoty rat z planu nie wystarczą
   do wyliczenia przyszłego kosztu. Użytkownik podaje nominalną stopę
   roczną i kwotę prowizji. Testy obejmują zmianę stopy, zerowe odsetki
   oraz prowizję większą od oszczędności.
3. **Średni priorytet.** Zmiana założeń po wysłaniu żądania może pozostawić
   na ekranie poprzednie porównanie. Formularz anuluje oczekujące żądanie
   i usuwa wcześniejszy wynik. Test przeglądarkowy zmienia kwotę po obliczeniu.

## Model i ograniczenia

`POST /api/finance/loans/overpayment/preview` wymaga sesji i podlega ochronie
CSRF routera finansów. Model korzysta wyłącznie z ciała żądania. Nie czyta
umów, nie tworzy płatności i nie zapisuje prognozy. Kwoty są w groszach,
stopy w punktach bazowych. Wynik ma nagłówek `Cache-Control: no-store`.

Data określa punkt startowy tuż po zapłacie pełnej raty. Zakładamy brak
zaległości, całą nadpłatę na kapitał i osobną prowizję. Okresy są pełnymi
miesiącami 30/360. Rata równa wynosi P × r / (1 − (1 + r)⁻ⁿ), gdzie P to
kapitał, r to roczna stopa nominalna podzielona przez 12, a n to liczba rat.
Przy zerowej stopie dzielimy P przez n. Raty i miesięczne odsetki zaokrąglamy
do grosza, połówki w górę. Ostatnia rata rozlicza pozostały kapitał i odsetki.

Wariant z niższą ratą zachowuje termin. Wariant krótszy zachowuje ratę
bazową do ustalenia nowego terminu. Opcjonalna zmiana stopy po wskazanej
liczbie rat przelicza ratę na pozostały okres każdego scenariusza. Suma
obejmuje cały kapitał wraz z nadpłatą, odsetki i jednorazową prowizję.
Wynik pomija refundacje, kolejne zmiany stopy i rozliczenia między ratami.
Nie zastępuje harmonogramu ani wyceny wcześniejszej spłaty z banku.

## Weryfikacja

- `backend/tests/test_finance/test_overpayment.py` sprawdza rachunek rat,
  pełną spłatę, zaokrąglenia, zmianę stopy i niezależność żądań z podstawioną
  tożsamością. Test routera omija rzeczywistą sesję oraz middleware aplikacji.
- `frontend/e2e/overpayment.spec.ts` sprawdza formularz na syntetycznym API,
  na telefonie i komputerze w obu motywach. Obejmuje otwarcie klawiaturą,
  błędną kwotę, porównanie, zmianę danych i reset.
- Pozostaje odbiór z pełną sesją oraz porównanie z aktualną kalkulacją banku
  dla konkretnej daty. Wyników testów nie należy odnosić do stanu portfela.

## Uzupełnianie danych z aktywnego importu

Po wybraniu aktywnej umowy w widoku kredytów można wskazać ratę w polu
„Źródło danych”. Szczegóły umowy zawierają teraz `overpayment_options`.
Backend korzysta z już pobranych pozycji aktywnej wersji harmonogramu.
Sprawdza właściciela, umowę, wersję, pochodzenie wiersza oraz zgodność
każdego salda z sumą późniejszych części kapitałowych. Wymaga kolejnych
numerów i miesięcy. Brak salda, nieciągłość, częściowa spłata lub przyszła
rata oznaczona jako opłacona pozostawiają użytkownikowi tryb ręczny.

Data startu przypada dziś lub później. Ostatniej raty nie można wybrać,
bo po pełnej spłacie nie ma już kapitału do nadpłaty. Wartości po wskazanej
racie są planowane przy założeniu terminowej spłaty do tego dnia.
Użytkownik potwierdza to założenie i podaje stopę, prowizję oraz nadpłatę.
Zmiana źródła czyści dane, potwierdzenie i wynik. Do obliczeń trafiają
wyłącznie parametry scenariusza, bez identyfikatora umowy lub dokumentu.

Testy w `test_overpayment_options.py` obejmują granicę roku, składniki
rat, niespójny plan i obcego właściciela. Test w `test_activation.py`
wymaga syntetycznej bazy i sprawdza odczyt po aktywacji importu. W testach
przeglądarkowych źródłem danych jest syntetyczna odpowiedź API.

## P4 · Płynność do wypłaty

Puste pole bufora pozostawia symulację P3 bez odczytu budżetu. Kwota
od zera włącza prognozę dla zalogowanego użytkownika. Symulacja nie
zmienia ustawień, harmonogramu ani księgi.

Prognoza sumuje konta budżetowe. Okres zaczyna się dziś i kończy dzień
przed kolejną wypłatą. Nadpłata i prowizja obciążają saldo na początku
wybranego dnia, przed wpływami. Zachowujemy dotychczasowe raty w prognozie
i nie zakładamy oszczędności z nowego harmonogramu. W pozostałych dniach
sprawdzamy salda zamknięcia. Prognoza nie rozstrzyga kolejności operacji
w ciągu dnia ani dostępności pieniędzy na konkretnym koncie.

Od najniższego salda od otwarcia dnia nadpłaty do końca okresu odejmujemy
bufor i podaną prowizję. Limit mieści się między zerem a kapitałem.
Jeśli już wcześniej brakowało środków na bufor, limit wynosi zero.
Pierwsze naruszenie i największy niedobór dotyczą całego okresu.
Nie pokazujemy limitu dla dat spoza okresu, niepełnej prognozy,
pominiętych zobowiązań ani kwot poza zakresem.

Testy w `test_overpayment_liquidity.py` obejmują m.in. przejściowy niedobór
przed wpływem i koszt prowizji. Test dwóch właścicieli w `test_cashflow.py`
wymaga syntetycznej bazy. Playwright sprawdza formularz z odpowiedziami
symulowanego API.

## P5 · Strategie spłaty kilku kredytów

Na koniec wybranego miesiąca użytkownik podaje kapitał po racie, liczbę
pozostałych miesięcy, nominalną stopę roczną i stałą opłatę za każdą
nadpłatę dla co najmniej dwóch umów w PLN. Może pobrać kapitał i okres
z aktywnego harmonogramu P3 po potwierdzeniu terminowych spłat. Lista
źródeł dotyczy jednego wspólnego miesiąca. Formularz wyklucza ponowne
wybranie umowy. Dla ręcznych danych użytkownik odpowiada za ich kompletność
i unikalność. Nazwy i identyfikatory pozostają w przeglądarce.

Pierwsza rata przypada w kolejnym miesiącu. Model zakłada stałą stopę,
równe raty 30/360 i skracanie okresu. Wszystkie kwoty oblicza backend
w groszach. Każdy wariant ma ten sam miesięczny budżet. Użytkownik
sam uwzględnia w nim rezerwę na inne wydatki. P4 sprawdza bieżący okres
do wypłaty i nie przesądza o dostępności środków w kolejnych miesiącach.

1. W każdym miesiącu najpierw pokrywamy wszystkie raty. Niedobór kończy
   dany wariant bez prognozy końca spłaty. Przy niedoborze w wariancie
   bazowym nie podajemy oszczędności pozostałych wariantów.
2. Wariant bazowy pozostawia nadwyżkę. Lawina wybiera najwyższą stopę,
   śnieżna kula najmniejsze saldo po racie. Remisy rozstrzyga kolejność
   wpisania. Po zamknięciu kredytu pozostała nadwyżka może trafić na kolejny
   kredyt jeszcze w tym samym miesiącu.
3. Prowizja mieści się w budżecie i obciąża każdą dodatnią nadpłatę.
   Jeżeli środków nie wystarcza na opłatę i choć grosz nadpłaty, w tym
   miesiącu kończymy rozdział nadwyżki. Nie przenosimy jej na kolejny miesiąc.
   Koszt może przewyższać zaoszczędzone odsetki.

Uwierzytelniony endpoint `POST /api/finance/loans/strategies/preview`
nie pobiera zapisanych umów ani nie zapisuje wyników. Obowiązują ustawienia
`LOAN_PREVIEW_MAX_MONTHS` i `LOAN_STRATEGY_MAX_LOANS` (domyślnie 30 umów).
Zmiana `backend/app/config.py` wymaga sprawdzenia zakresu przed wydaniem.

Testy `test_repayment_strategy.py` obejmują bilans kosztów, miesięczny budżet,
prowizje, zaokrąglenia, remis, zmianę roku i kontrolę dostępu.
`repayment-strategy.spec.ts` sprawdza przepływ z danymi syntetycznymi.

## P6 · Warunki z aktywnego harmonogramu i bufor strategii

Po wyborze raty P3 i P5 pobierają podpowiedzi dla wskazanej umowy
i aktywnej wersji harmonogramu. Odczyt działa również dla wcześniejszych
importów bez ponownego przesyłania pliku. Dotyczy wyłącznie powiązanego
tekstowego PDF z obsługiwanego importu harmonogramu w PLN. Osobne umowy,
aneksy, skany i pozostałe pliki użytkownika pozostają poza tym odczytem.

### Pochodzenie i ograniczenia

- Endpoint `GET /api/finance/loans/{loan_id}/schedule/{revision_id}/terms`
  sprawdza właściciela, aktywną wersję, status źródła i rewizję importu.
  Używa istniejącego odczytu oryginału z kontrolą sumy oraz limitami PDF.
  Ponownie sprawdza wersję po odczycie. Nowszy odczyt źródła lub niezgodna
  wersja blokuje automatyczne podpowiedzi. Brak pliku pozwala wpisać
  parametry ręcznie.
- Parser przyjmuje wybrane jednoznaczne etykiety stałej stopy rocznej
  i kwotowej prowizji za nadpłatę w PLN. Wartość zero musi wystąpić
  w dokumencie. Nie wyprowadza stopy z RRSO ani z proporcji odsetek do
  kapitału. Sprzeczne wartości, zmienna stopa, prowizja procentowa
  i rozpoznane ograniczenia okresowe pozostawiają właściwe pole puste.
- Data obowiązywania pochodzi z aktywnego planu. Sam status wersji
  w aplikacji nie potwierdza aktualności warunków w banku. Rozpoznanie
  etykiet nie analizuje wszystkich zastrzeżeń umownych. Przed symulacją
  użytkownik sprawdza wartości, może je zmienić i potwierdza założenia.
- API zwraca jedynie podpowiedzi, datę i stan odczytu z nagłówkiem
  `Cache-Control: no-store`. Tekst PDF pozostaje w backendzie.
  Odczyt nie zmienia oryginału, aktywnej wersji, rat ani księgi.

### Płynność do wypłaty

Puste pole bufora pozostawia dotychczasowe porównanie bez odczytu kont.
Po wpisaniu kwoty, również zera, `POST /api/finance/loans/strategies/liquidity`
pobiera prognozę dla zalogowanego użytkownika. Przy pełnym pokryciu okresu
pokazuje, czy można dziś odłożyć sumę nadpłat i ich prowizji z pierwszego
miesiąca danej strategii. Uwzględnia najniższe saldo do wypłaty, łącznie
z otwarciem bieżącego dnia. Raty obowiązkowe pozostają w prognozie
i nie są ponownie odejmowane.

Niedobór to dodatnia część różnicy między sumą bufora i odkładanej kwoty
a minimalnym saldem. Przy niepełnym okresie lub wyłączonych zobowiązaniach
ocena jest niedostępna. To test odłożenia środków dzisiaj, bez rezerwacji
pieniędzy i bez prognozowania płynności przez cały czas spłaty.

## P7 · Osobna umowa lub aneks

W symulatorze nadpłaty lub przy wybranym kredycie w porównaniu strategii
użyj „Odczytaj umowę lub aneks”. Wybierz aktualny tekstowy PDF z Dokumentów.
Wybór zastępuje oba pola warunków, także wartości wpisane ręcznie.
Nie zmienia kapitału, liczby rat ani danych zapisanych w aplikacji.
Powrót do „Bez osobnego dokumentu” przywraca podpowiedzi harmonogramu,
jeśli wybrano ratę. W trybie ręcznym przywraca puste pola.

`GET /api/finance/loans/documents/{document_id}/terms` przyjmuje wyłącznie
aktywny, przetworzony PDF właściciela. Odczyt weryfikuje sumę oryginału
i ponawia kontrolę dokumentu po ekstrakcji. Odpowiedź nie zawiera tekstu.
Nie jest potrzebne połączenie z Dyskiem Google, AI ani nowy import.

Parser wymaga rozpoznawalnego nagłówka umowy kredytu, pożyczki lub aneksu.
Obsługuje etykiety P6 i wybrane zdania o stałym oprocentowaniu rocznym
i prowizji w PLN. Nie analizuje całego znaczenia umowy ani kolejności
aneksów. Skany, nieobsługiwane klauzule i sprzeczne stawki mogą wymagać
ręcznego wpisania danych. Użytkownik sprawdza aktualność warunków i ich
powiązanie z kredytem. Aplikacja nie łączy wartości z kilku dokumentów.

## P8 · Przypisywanie dokumentów do kredytów

Na stronie Kredyty rozwiń „Umowy i aneksy” i wybierz przetworzony PDF.
Dopasowanie dotyczy jednego wybranego pliku. Pozostałe dokumenty nie są
automatycznie odczytywane. Aplikacja porównuje numer z nagłówka lub
osobnego pola z numerem aktywnego harmonogramu bankowego i potwierdzonymi
powiązaniami. Nie dopasowuje po nazwisku, nazwie pliku ani kwocie.
Rozpoznawane numery zawierają cyfrę. Przy braku wyniku lub kilku kandydatach
sprawdź oryginał i wybierz kredyt. Sprzeczne numery blokują zapis.

Zatwierdzenie powtarza kontrolę właściciela, oryginału i dopasowania.
Jeden dokument można przypisać do jednego kredytu. Przy zmianie przypisania
najpierw potwierdź odłączenie. Oryginał pozostaje w Dokumentach.
Powiązania i ich cofnięcia mają wpisy w dzienniku audytu.

Lista pokazuje umowę, potem aneksy w kolejności liczbowej, a na końcu
aneksy bez rozpoznanego numeru. Ostrzega o powtórzeniach i lukach.
Numer nie potwierdza daty obowiązywania. Oba symulatory wyróżniają dostępne
pliki przypisane do wskazanego kredytu. Użytkownik nadal wybiera źródło
warunków. Nie ma scalania klauzul, zmiany rat ani zapisów księgowych.

### Wydanie

Migracja 89d13a760bec po 72af304de698 dodaje pustą tabelę
`loan_document_links`. Klucze obce obejmują identyfikator właściciela.
Nie ma wstecznego przypisywania dokumentów. Cofnięcie migracji jest
blokowane przy istniejących powiązaniach. Wymagane osobne wydanie z migracją.

## P9

Audyt z 17 grudnia 2026. Baza `f9a76e1`, trasa `/finances/loans`.

1. **Wysoki priorytet.** Jeżeli umowa podaje prowizję, a aneks tylko stopę,
   wybór kolejnego pliku zastępuje oba pola w komponencie
   `frontend/src/components/finance/loans/TermFields.tsx` (wiersze 53–60).
   W osobnym trybie użytkownik wskazuje dwa przypisane pliki oraz źródło
   każdego parametru. Zmiana źródła unieważnia potwierdzenie. Scenariusze
   w `frontend/e2e/loan-documents.spec.ts` obejmują oba symulatory i prowizję 0 zł.
2. **Wysoki priorytet.** Odczyt pojedynczego PDF w
   `backend/app/finance/loan_terms.py` (wiersze 183–190) sprawdza właściciela
   dokumentu. Porównanie wymaga dodatkowo dwóch różnych powiązań z tym samym
   aktywnym kredytem. GET `/api/finance/loans/{loan_id}/document-comparison`
   przyjmuje identyfikatory powiązań `first` i `second`. Przed odczytem i po nim
   sprawdza właściciela, status, archiwizację i skróty. Nieważna para zwraca
   pustą listę. Odpowiedź ma nagłówek `Cache-Control: no-store`. Testy
   w `test_comparison.py` obejmują obcego właściciela i odłączenie.
3. **Średni priorytet.** Data zawarcia, kolejność i kwota początkowa mogą
   prowadzić do błędnego wyboru parametrów. Widok osobno pokazuje datę
   wejścia w życie, kwotę udzieloną i pozostały kapitał, gdy tekst PDF
   zawiera obsługiwaną etykietę. Wartości te nie zastępują danych po racie.
   Brak rozpoznanej klauzuli nie oznacza braku warunku w umowie.

Obsługiwane są tekstowe PDF, kwoty PLN, stała roczna stopa i kwotowa prowizja
od nadpłaty. Porównanie nie wykonuje OCR, nie rozstrzyga skuteczności aneksu,
nie zapisuje wyboru, nie zmienia rat ani księgi. Formularz można uzupełnić
ręcznie. Kolejny odbiór obejmuje testy PostgreSQL w CI.

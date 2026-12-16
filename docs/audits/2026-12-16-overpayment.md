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

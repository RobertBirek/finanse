# P14 · Przygotowanie planu spłaty

Przegląd względem 7fbce67. Na stronie kredytów rozwiń „Porównaj strategie
spłaty” i wybierz „Przygotuj mój plan spłaty”. Sprawdź listę umów i źródła
warunków. Podaj budżet, bufor i wydatki poza prognozą. Po potwierdzeniu
symulator porównuje te same trzy warianty co P13.

## Ryzyka i odbiór

- **P1. Brak kapitału po minionej racie.** Dzień po terminie płatności
  dotychczasowe opcje zaczynały się od następnej raty.
  `backend/app/finance/overpayment_options.py:19–37` w trybie przygotowania
  uwzględnia bieżący miesiąc od pierwszego dnia. Nadal weryfikuje ciągłość
  harmonogramu i zgodność kapitału z kolejnymi ratami bankowymi.
  `payoff_preparation.py:56–98` wyklucza zaległość, częściową spłatę,
  opłacony przyszły termin i brak zweryfikowanego salda po racie.
  Całkowicie pokryte umowy pozostają widoczne poza symulacją.
- **P1. Pominięcie lub dwukrotne policzenie raty.** Wystarczy inna kwota,
  data, identyfikator lub drugie wystąpienie tej samej raty w prognozie.
  `payoff_preparation.py:79–139` porównuje każdą umowę i wszystkie należne
  raty w horyzoncie prognozy. Rozbieżność blokuje przygotowanie całości.
  Pozostałe zobowiązania ujęte w saldach prognozy nadal wpływają na limit.
- **P1. Obliczenie na nieaktualnych danych.** Zmiana salda, raty lub rewizji
  między przygotowaniem a obliczeniem powoduje HTTP 409.
  `loan_router.py:291–322` pobiera prognozę i umowy zalogowanego właściciela
  przy obu odczytach. Skrót porównuje dane, autoryzację zapewnia sesja.
  Podgląd nie aktualizuje umów ani księgi. Odpowiedzi mają nagłówek no-store.
- **P2. Łączenie sprzecznych warunków.** W
  `frontend/src/components/finance/loans/TermFields.tsx:37–126` źródłem
  pierwszego wyboru jest harmonogram. Przy braku obu pól i braku konfliktu
  można odczytać jedyny przypisany, dostępny PDF. Kilka dokumentów wymaga
  oceny użytkownika. Zmiana źródła zastępuje oba pola. Stopa i prowizja są
  edytowalnymi założeniami wymagającymi potwierdzenia.

## Zakres kontroli

`test_payoff_preparation.py` sprawdza poprzedni termin, błędy uzgodnień,
zmianę danych między odczytami, izolację dwóch właścicieli i brak zapisów.
`payoff-preparation.spec.ts` obejmuje odczyt dokumentu, potwierdzenie,
wynik, odświeżenie po konflikcie i blokadę niepełnego zestawu. Testy używają
syntetycznych danych na komputerze i telefonie, w jasnym i ciemnym motywie.

Przygotowanie dotyczy aktywnych umów kredytowych w PLN. Kart i zakupów
Allegro Pay nie zamienia w kredyty ratalne. Potrzebne są co najmniej dwie
umowy do spłaty. Pozostaje dostępna symulacja ręczna. Kontrola prognozy
nie dowodzi kompletności danych bankowych poza aplikacją. Lista aktywnych
umów korzysta z istniejącego odczytu szczegółów dla każdej umowy.
Nie mierzono wydajności dla dużych portfeli.

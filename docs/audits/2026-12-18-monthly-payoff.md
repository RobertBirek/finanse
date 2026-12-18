# P13 · Plan nadpłat z prognozą

Przegląd zmiany względem 438a70d w widoku `/finances/loans`.
W sekcji „Porównaj strategie spłaty” włącz „Planuj nadpłaty z prognozą”.
Podaj budżet na wszystkie raty, bufor, miesięczne wydatki poza prognozą
i warunki co najmniej dwóch kredytów w PLN. Potwierdź dane po opłaceniu
rat za bieżący miesiąc.

## Ryzyka i zabezpieczenia

- **P1. Utrata bufora przed wpływem.** Nadpłata mieszcząca się w saldzie na
  dzień wypłaty może naruszyć bufor wcześniej. W `backend/app/finance/monthly_payoff.py:55–94`
  sprawdzamy ciągłość najdłuższego okna porównawczego (obecnie 90 dni),
  pominięte zobowiązania i niższe z sald otwarcia oraz zamknięcia każdego dnia.
  Rezerwujemy pełną kwotę pozostałych wydatków za każdy rozpoczęty miesiąc,
  w tym oba niepełne. Ujemny wynik wstrzymuje rekomendację. Dodatkowe środki
  odkładamy od początku każdego pełnego miesiąca po bieżącym. Dzielimy wolną
  kwotę przez liczbę dotychczasowych rezerwacji i zaokrąglamy w dół do grosza.
  Ostatni częściowy miesiąc nadal może obniżyć limit.
- **P1. Podwójne odjęcie rat lub pominięcie opłat.** Raty obciążają już salda
  prognozy. Osobno sprawdzamy, ile zostaje z budżetu na spłaty po wymaganych
  ratach bez wcześniejszego zamykania kredytów. Limit to mniejszy z obu pułapów.
  W `backend/app/finance/repayment_strategy.py:75–130` każda nadpłata zużywa
  limit wraz z prowizją. Po oknie pozostają wyłącznie wymagane raty.
  W `monthly_payoff.py:96–112` porównujemy całkowite koszty wykonalnych
  wariantów. Remis wygrywa brak nadpłat, potem lawina. Wynik dotyczy trzech
  scenariuszy, bez optymalizacji wszystkich możliwych kwot i terminów.
- **P1. Nieaktualne założenia.** W `backend/app/finance/loan_router.py:290–305`
  POST `/api/finance/loans/strategies/monthly` pobiera jedną prognozę dla
  zalogowanego użytkownika. Odpowiedź ma `no-store`. Nazwy z formularza
  pozostają w przeglądarce. Zmiana pola w `StrategyPreview.tsx:65–80` i obsłudze
  formularza przerywa żądanie, usuwa wynik i wymaga ponownego potwierdzenia.
  Symulacja nie zapisuje harmonogramu ani operacji w księdze.

## Odbiór i ograniczenia

`test_monthly_payoff.py` obejmuje przełom roku, wpływ po otwarciu dnia,
wydatek na końcu okna, ograniczenie budżetem, prowizje, wszystkie trzy wybory,
niekompletne dane i izolację właściciela. `repayment-strategy.spec.ts`
sprawdza kwoty w groszach, potwierdzenie klawiaturą, zmianę wydatków oraz
komunikat o pominiętych zobowiązaniach na komputerze i telefonie z atrapą API.

Użytkownik potwierdza zgodność rat z prognozą oraz realność wpływów i kosztów.
Symulator nie uzgadnia ręcznych pozycji z bankiem. Prognoza dzienna nie zna
kolejności księgowań w ciągu dnia. Obowiązują równe raty, stała stopa, 30/360
i stała prowizja za nadpłatę. Przed kolejną decyzją trzeba odświeżyć wyliczenie.
Odbiór automatyczny na danych syntetycznych nie obejmuje danych produkcyjnych.

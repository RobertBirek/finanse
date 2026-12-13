# Audyt funkcjonalny i dostępności z 13 grudnia 2026

Punktem odniesienia był `907b3780cdf686536b5d75978f07256743a2dcf7`.
Badanie objęło lokalny build, syntetyczne odpowiedzi API, kod serwisów i testy domenowe.
Nie używano danych ani sesji użytkowników produkcji.

## Wyniki i priorytety

| Priorytet | Obserwacja | Działanie |
| --- | --- | --- |
| P0 | W badanym zakresie nie wykryto utraty danych ani uszkodzenia księgi. | Zachować testy bilansowania i izolacji właściciela. |
| P1 | Projekt mógł nie pokazać żadnej transakcji po 10 nowszych wpisach z innych projektów. | API stosuje filtr projektu i właściciela przed limitem. Widok pobiera pięć najnowszych powiązań i pokazuje opis użytkownika. |
| P1 | Zmiana zadania na „Zablokowane” wysyłała niedozwolony status. Dla anulowanego zadania brakowało opcji. | Lista operuje na czterech statusach obsługiwanych przez API. Anulowanie jest jawnie podpisane. Nie migrowano istniejących danych. |
| P2 | Filtr projektów wysyłał ignorowany parametr. W szczegółach widać było kody statusów i priorytetów. | Filtrowanie kompletnej listy po stronie klienta, wspólne polskie etykiety, osobny filtr anulowanych projektów. Po utworzeniu projektu widok wraca do wszystkich. |
| P2 | Terminy datowane bez godziny mogły przesunąć się na poprzedni dzień w strefach na zachód od UTC. | Lista i szczegóły projektu używają wspólnego formatera dat kalendarzowych. |
| P2 | Tydzień i miesiąc pamiętały niezależne daty. Dodatkowe wpisy na komputerze były ukryte za licznikiem bez akcji. | Wspólna data, przycisk rozwijania i zwijania dnia. „Dzisiaj” zachowuje tryb. Usunięto ostrzeżenia o niepełnej liście oparte wyłącznie na liczbie wpisów po pobraniu wszystkich stron. |
| P2 | Błąd pobierania umów w sekcji nadchodzących rat miał za niski kontrast. | Użyto koloru błędów motywu oraz kontroli Axe dla tej sekcji. |
| P3 | Wszystkie badane trasy miały tytuł karty „Personal Advisor”. | Kolejna partia powinna dodać nazwę widoku do tytułu bez nazw projektów, kwot i innych danych prywatnych. |

## Jak sprawdzono

- Chromium 1440 × 900 oraz 375 × 850, strefa Europe/Warsaw. Skan 35 tras z App.tsx w każdym rozmiarze uwzględniał aliasy, przekierowania i identyfikatory syntetyczne. Porównano szerokość dokumentu z oknem, błędy strony i reguły Axe WCAG A/AA 2.0 i 2.1. Brak przepełnienia dokumentu i wyjątków strony. Cztery wskazania kontrastu dotyczyły jednego komunikatu na dwóch adresach i obu rozmiarach.
- W 22 z 70 obserwacji co najmniej jedna odpowiedź API kończyła się błędem z powodu ograniczeń danych testowych. Dotyczyło to Inbox, szczegółów projektu, kredytów i ich aliasu, osób i szczegółów osoby, dokumentów finansowych, szczegółów importu oraz ustawień kredytów, szczegółów karty i kategoryzacji. Te obserwacje opisują obsługę brakujących danych. Sam skan nie potwierdza pełnego przebiegu operacji. Adres logowania w sesji testowej przekierował na Dzisiaj.
- Osobny pomiar 500 projektów w America/Los_Angeles, po połowie aktywnych i zakończonych, termin 20 października 2026. Po wyborze aktywnych liczba kart zmalała z błędnych 500 do 250, liczba żądań listy z 2 do 1. Wszystkie 250 widocznych terminów zachowało właściwą datę. Pojedynczy pomiar od kliknięcia do 250 elementów w DOM wyniósł 386 ms przy 375 px i 338 ms przy 1440 px. To pomiar lokalny przy równoległych testach.
- Przegląd finansów objął sumowanie ze znakiem w groszach, rozdzielenie transferów od przychodów i wydatków w podsumowaniu oraz filtrowanie właściciela. Dodano test dzielenia kosztu na 1–16 pozycji z losowaną kolejnością i kontrolą odchylenia o grosz. Nie uzgadniano rzeczywistych sald z bankiem.
- Regresje obejmują `projects.spec.ts`, `loans.spec.ts`, `UiReliability.test.tsx`, `test_ledger.py` i `test_annotation_search.py`. Test integracyjny sprawdza starsze powiązanie mimo nowszego wydatku, offset, odrzucenie błędnego UUID i izolację właściciela. Wymaga jednorazowej bazy CI.

## Dalsze sprawdzenia

Dla widoków z częściowym błędem danych warto rozszerzyć wspólny zestaw syntetyczny o poprawne odpowiedzi i porównać obie ścieżki w kolejnych skanach. Kolejny pomiar wydajności listy projektów powinien objąć powtarzalne próby na urządzeniu mobilnym. Obecny filtr zakłada zwracanie kompletnej listy projektów przez API. Jeżeli pojawi się paginacja, filtr trzeba zastosować po stronie serwera przed podziałem na strony.

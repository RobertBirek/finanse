# Audyt UX i plan rozwoju finansów z 14 grudnia 2026

Punktem odniesienia był `0d762ab8493977a77141325a40570cdd2bce1ae1`. Badanie objęło lokalny build produkcyjny, dane syntetyczne, kod obu warstw i testy domenowe. Nie odczytywano danych użytkownika. Plan poniżej nie zmienia reguł księgowania.

## Domknięcie audytu interfejsu

W każdym wierszu sprawdzono dwa rozmiary Chromium (375 × 850 i 1440 × 900) i oba motywy. Sprawdzono odpowiedzi HTTP, wyjątki strony, widoczny kontekst widoku, tytuł karty, szerokość dokumentu, komunikaty błędów oraz automatyczne reguły Axe WCAG A i AA 2.0 i 2.1. Załadowano prawidłowe odpowiedzi API, w tym poprawne puste listy. Skan nie zastępuje testu każdej akcji ani ręcznego audytu dostępności.

| Widok | Przypadek testowy | Wynik |
| --- | --- | --- |
| Inbox | Nieprzetworzony wpis | 4/4 |
| Projekt | Szczegóły aktywnego projektu | 4/4 |
| Kredyty i pożyczki | Umowa z harmonogramem | 4/4 |
| Dawny adres Allegro Pay | Przekierowanie do kredytów | 4/4 |
| Osoby | Lista z osobą testową | 4/4 |
| Szczegóły osoby | Historia prezentów i suma | 4/4 |
| Faktury i paragony | Pusta lista dokumentów | 4/4 |
| Szczegóły importu | Weryfikacja wyciągu | 4/4 |
| Ustawienia kredytów | Umowa z ratami | 4/4 |
| Szczegóły karty | Wyciąg i limit karty | 4/4 |
| Kategoryzacja | Polityka bez aktywnych reguł | 4/4 |
| Przegląd finansów | Widoczność informacji o ratach przy limicie | 4/4 |
| Płynność | Informacja o ratach przy prognozie | 4/4 |

Po rozszerzeniu badania o dwa ostatnie ekrany skorygowano też kontrast informacji o ratach na panelu przeglądu finansów w jasnym motywie. W końcowym przebiegu przeszły wszystkie 52 kontrole.

W pierwszej próbie jasnego motywu ostrzeżenie o różnicy między planem a płatnością miało za niski kontrast. Ten sam element wystąpił w sześciu przypadkach (trzy adresy na dwóch ekranach). Po zmianie koloru ostrzeżeń zależnie od motywu skan nie zgłosił naruszeń. Osobny test w `e2e/loans.spec.ts` chroni przypadek z danymi.

### Pozostałe poprawki

- **P1. Utrata szkicu.** Na ekranach Dzisiaj i Inbox sukces wcześniejszego zapisu mógł usunąć nową treść. Formularze zachowują zmieniony tekst i ignorują kolejną próbę wysłania w trakcie zapisu. Test opóźnia odpowiedź, wpisuje kolejny tekst i ponownie naciska Enter. Oczekuje jednego żądania i zachowania szkicu.
- **P2. Projekty.** Pusty filtr pozwala wrócić do wszystkich projektów jednym przyciskiem. Pole nazwy respektuje limit 200 znaków API. Podczas tworzenia pola są tylko do odczytu. Po błędzie można wznowić edycję, a ponowne otwarcie usuwa stary komunikat. Długie nazwy i opisy zawijają się na wąskim ekranie.
- **P3. Tytuły kart.** Etykiety pochodzą z nawigacji. Szczegóły mają stałe nazwy. Tytuł nie zawiera identyfikatorów, parametrów wyszukiwania, danych osób, kwot ani nazw projektów.

### Wydajność listy projektów

Chromium na tym samym serwerze, 500 projektów, 250 aktywnych, po pięć naprzemiennych prób obu kompilacji dla każdego rozmiaru. Mierzono czas od wywołania kliknięcia lub dotknięcia filtra do obecności 250 nagłówków kart w DOM. Każda próba wykonała jedno pobranie listy. Strefa America/Los_Angeles pozwoliła dodatkowo sprawdzić terminy datowane bez godziny.

| Szerokość | Mediana przed | Mediana po | Zakres po |
| --- | ---: | ---: | ---: |
| 375 px, dotyk | 171 ms | 114 ms | 80–287 ms |
| 1440 px | 181 ms | 138 ms | 90–507 ms |

Komponent karty pomija ponowne renderowanie przy niezmienionych danych. Rozrzut jest duży. Wynik pokazuje zachowanie w symulacji, nie gwarantuje przyspieszenia na fizycznym telefonie.

## Kontrola obliczeń i testy lokalne

Test `backend/tests/test_finance/test_cashflow_projection.py` odtwarza saldo dzień po dniu dla 3100 powtarzalnych scenariuszy z okresem od 1 do 31 dni do wypłaty. Przy pełnym horyzoncie sprawdza, czy dodatni limit pozwala uniknąć ujemnego salda i czy kolejny grosz dziennie przekroczyłby możliwości budżetu. Przy zbyt krótkim horyzoncie wynik musi być niedostępny. Test sprawdza obliczenia dla przekazanych przepływów. Kompletność źródeł tych przepływów wymaga osobnej kontroli.

Lokalnie przeszło 811 testów Vitest, 12 testów Playwright dla zmienionych funkcji oraz 68 wybranych testów backendu. Filtr lokalny pominął 68 testów wymagających szerszego środowiska. Kontrole lint, typów i build frontendu zakończyły się powodzeniem.

## Co już działa w finansach

| Potrzeba | Stan w kodzie | Luka |
| --- | --- | --- |
| Prognoza 30/60/90 dni | Ustawienia → Finanse → Prognoza pozwalają wybrać 1–90 dni. Domyślnie 30. API `GET /api/finance/cashflow/forecast` zwraca serię dzienną. | Szybkie porównanie okresów bez zmiany zapisanych ustawień. |
| Ile można wydać | `cashflow_projection.py` wyznacza limit równomiernych wydatków do dnia przed wypłatą. Dla każdego dnia dzieli prognozowane saldo w groszach przez liczbę dni od dziś włącznie i wybiera najmniejszy wynik, co najmniej zero. Niepełny horyzont lub znane pominięte koszty przed wypłatą wyłączają wynik. | Jednorazowy wydatek dziś i dzienny limit mają różne znaczenie. Nie należy mnożyć limitu przez liczbę dni, aby uzyskać dostępną dziś kwotę. |
| Subskrypcje | `subscription_review.py` szuka trzech kolejnych miesięcy jednoznacznych obciążeń, w tym co najmniej jednego z wyciągu. Przegląd finansów pokazuje kolejny termin, brak lub niejednoznaczność. `recurring_discovery.py` oddzielnie obsługuje decyzje o utworzeniu harmonogramu. | Sygnał sam nie zmienia prognozy. Potrzebna jest czytelna informacja, czy dana seria jest już ujęta. |
| Ryzyko braku środków | Widok Płynność pokazuje minimum i ostrzeżenia o budżetach. Symulator `POST /api/finance/cashflow/scenario` zwraca pierwszy dzień ujemnego salda, osobno wskazuje ujemne saldo początkowe i raty poza horyzontem. | Brakuje analogicznej daty i kwoty niedoboru dla prognozy bazowej bez uruchamiania scenariusza. |
| Kredyty i nadpłaty | `loans.py` i `loan_schedule_projection.py` rozdzielają plan, aktywną wersję i płatności. Symulator modeluje nowy wydatek w ratach, kurs i prowizję. | Nie znalazłem przeliczenia istniejącej umowy po nadpłacie. Saldo księgowe nie wystarcza do wyznaczenia kapitału ani kosztu odsetek. |

### Najważniejsza luka

`get_cashflow_forecast` w `backend/app/finance/cashflow.py` uwzględnia pozycje zaplanowane, decyzje o dopasowaniu, zatwierdzone zobowiązania z dokumentów oraz wyłączenia zobowiązań warunkowych. Sam wpis w harmonogramie kredytu nie dodaje przyszłej raty do tej projekcji. Oznacza to ryzyko zawyżonego limitu, jeżeli rata nie jest odwzorowana inną drogą. Nie weryfikowano, czy dotyczy to portfela użytkownika. Przy obu prezentacjach limitu dodano informację o zakresie prognozy.

## Proponowana kolejność prac

1. **P1. Pokrycie rat przed wypłatą.** Najpierw pokazać w trybie odczytu powiązania i niepewne pozycje. Dla aktywnej wersji harmonogramu porównać termin, konto płatnicze, należność i już przypisane wpłaty. Uznawać pokrycie na podstawie jawnego powiązania. Podobieństwo daty lub kwoty może być wskazówką do sprawdzenia. W kolejnym kroku uwzględnić niepokrytą część dokładnie raz. Przy niejednoznaczności wstrzymać limit i wskazać powód. Testy obejmą częściową spłatę, zdublowany plan, zmianę wersji, wycofanie przypisania, brak uprawnień i dzień wypłaty. Prognoza nie tworzy transakcji.
2. **P1. Pierwszy niedobór i kwota dostępna dziś.** Z jednej projekcji backendu zwrócić pierwszą ujemną datę, brakującą kwotę i minimum z salda otwarcia oraz dni przed wypłatą. Pokazać osobno kwotę jednorazową i dzienną. Nie podawać kwoty przy niepełnych danych. Sprawdzić scenariusz, w którym wpływ pod koniec okresu maskuje wcześniejszy niedobór.
3. **P2. Porównanie 30/60/90 dni i subskrypcje.** Parametr horyzontu tylko dla bieżącego odczytu. Dla subskrypcji wykorzystać istniejące sygnały, pokazać połączenie z planem i umożliwić przegląd rozbieżności. Zmiana widoku nie zapisuje ustawień i nie tworzy drugiego planu.
4. **P3. Symulacja nadpłaty.** Najpierw ustalić źródło potwierdzonego kapitału, oprocentowania, prowizji i reguł umowy. Porównać skrócenie okresu z obniżeniem raty. Przy brakach danych pokazać ograniczenia zamiast pozornej oszczędności. Symulację oddzielić od rzeczywistej spłaty.

Kryterium wspólne dla kolejnych etapów stanowią obliczenia w backendzie w najmniejszych jednostkach waluty, izolacja użytkowników, brak zapisów przy podglądzie oraz testy regresji na syntetycznej bazie i w przeglądarce. W tej partii nie wdrażano nowych mechanizmów finansowych.

# Audyt Personal Advisor z 13 grudnia 2026

Punktem odniesienia był main `7858b68424fbe26249484fea995c06d2f3148206`.
Pomiary poniżej dotyczą izolowanego worktree z poprawkami `15bf568` i refaktorem finansów.
Baza PostgreSQL 16 korzystała z pamięci tymczasowej. Redis 7 odpowiedział na PING w odizolowanej sieci.
Nie odczytywano danych użytkowników ani produkcyjnych sekretów.

## Spójność i kompletność

- Przy zmianie roku kalendarz Warszawy wyprzedzał domyślny miesiąc raportów o godzinę.
  Wspólny zegar obsługuje daty biznesowe. Techniczne znaczniki czasu pozostały w UTC.
- PATCH wpisu Inbox dopuszczał zmianę powiązań i statusu. Obecnie przyjmuje wyłącznie treść.
  Dwie równoległe próby konwersji jednego wpisu dały jedno zadanie.
  Próba klasyfikacji po konwersji zwróciła 409, zmiana statusu przez PATCH zwróciła 422.
- Test HTTP na PostgreSQL potwierdził liczniki i kompletność 600 zadań i 130 wpisów,
  odczyt updated_at po edycji zadania, projektu i bloku oraz wyłączenie bloku kończącego się na granicy.
- Paginacja z przesunięciem nie zapewnia wspólnego obrazu bazy dla kolejnych żądań.
  Klient wykrywa powtórzenia i puste strony przy niepełnym wyniku. Zmiana kolejności
  między stronami przy jednoczesnych zapisach nadal może wymagać odświeżenia.

## Wydajność

| Pomiar | Wynik |
|---|---|
| Główny pakiet gzip przed zmianami | 123,51 kB |
| Główny pakiet gzip po zmianach | 123,52 kB |
| Chromium, Dzisiaj, 600 zadań | 2 żądania listy, 469 ms do widoczności ostatniego zadania |
| Chromium, Inbox, 130 wpisów | 1 żądanie listy, 491 ms do widoczności ostatniego wpisu |
| PostgreSQL, przykładowy odczyt 500 z 601 zadań z licznikiem okienkowym | 1,85 ms, indeks ix_tasks_user_id |

Czasy są pojedynczymi pomiarami na współdzielonym hoście. Chromium korzystał z odpowiedzi syntetycznych.
Plan SQL sprawdzono na uproszczonym sortowaniu po priorytecie, terminie i identyfikatorze.
Pomiary nie uzasadniają dodawania indeksu ani dalszego dzielenia głównego pakietu.
Klient pobiera wszystkie strony potrzebne do lokalnego grupowania. Zużycie pamięci i liczba
elementów DOM rosną wraz z liczbą rekordów.

Szczegóły karty wcześniej wymagały dwóch dodatkowych zapytań na plan i trzech na wyciąg.
Obecnie odczyt rat i spłat wymaga dwóch zapytań na niepustą listę planów,
a rozliczenie wpłat i sald historycznych dwóch na niepustą listę wyciągów.
Test licznika SQL potwierdził identyczną liczbę zapytań dla jednego i dwóch wyciągów
z różnymi saldami zamknięcia.

## Kontrole i ograniczenia

- Porównanie posortowanego OpenAPI przed i po samym refaktorze dało identyczny wynik.
- Przegląd objął filtrowanie po właścicielu, wygasanie i unieważnianie sesji, CSRF,
  politykę zatwierdzania narzędzi Doradcy oraz ponawianie zadań po zapisaniu dokumentu.
  Sprawdzenie kodu nie weryfikuje zachowania rzeczywistego proxy ani odporności kolejki na awarię.
- Czysta instalacja zależności zgodnych z CI przeszła pip check, Ruff i mypy.
  npm audit --omit=dev zwrócił zero zgłoszeń. Nie zmieniano starego środowiska głównego checkoutu.
- Testy integracyjne i migracyjne wymagające wystawionego pozwolenia wykonuje CI.
  Nie wykonywano migracji produkcji, odtworzenia kopii ani operacji na księdze użytkownika.

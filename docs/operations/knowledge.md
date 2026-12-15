# Prywatna baza wiedzy Finanse

Stan procedury zależy od osobnego uruchomienia infrastruktury. Samo
scalenie tego dokumentu nie uruchamia usługi.

## Praca z tablicą

Właściciel loguje się przez HTTPS na docs.finanse.birek.online. Przy
pierwszym logowaniu odbiera hasło początkowe przez SSH, zmienia je
i może włączyć TOTP. Po potwierdzeniu zmiany usuwa plik startowy.
Dostęp do MCP ma tylko Codex uruchomiony przez operatora na VPS.
Każdy kolejny agent wymaga osobnej decyzji i osobnego tokenu.

1. W sesji `codex-finanse` użyj `search_notes`, następnie `get_child_notes`
   i `get_note_content`. Wybierz właściwą kartę pod „01 · Kanban”.
   Sprawdź identyfikator rodzica, aby uniknąć edycji kopii z archiwum.
2. Jeśli karty brakuje, utwórz jedną notatkę tekstową przez `create_note`.
   Wpisz cel, kryteria odbioru i źródła. Przez `set_attribute` ustaw etykietę
   `status` na „Plan”, „W toku”, „Do sprawdzenia” lub „Gotowe”.
   Odczytaj wynik przez `get_attributes`. Nie duplikuj kart po błędzie zapisu.
3. Przy zmianie etapu dopisz przez `append_to_note` datę, wynik, dowód,
   ryzyko i następny krok. Decyzje dodawaj do dziennika. Po wydaniu
   uzupełnij stan o SHA i wynik kontroli. Wyraźnie oddziel PR od produkcji.
   Zadanie obejmujące wdrożenie kończy się po weryfikacji produkcji.
4. Przeczytaj wpis ponownie. Nie wstawiaj danych osobowych, transakcji,
   oryginałów dokumentów, tokenów, haseł ani surowych logów. Po utracie
   połączenia zgłoś zakres do uzupełnienia. Nie obchodź MCP przez bazę,
   ETAPI lub publiczny serwer pośredniczący.

## Dokumentacja techniczna i historia

Zmiany procedur, kodu i specyfikacji przechodzą przegląd w Git.
Po scaleniu operator sprawdza aktualny SHA `origin/main` i wykonuje
podgląd `python3 -B /docker/finanse/docs/sync.py preview SHA`.
Po sprawdzeniu zmian pod kątem poufności uruchamia tę samą komendę
z `publish` zamiast `preview`. SHA oznacza pełną rewizję. Filtr wzorców
jedynie wspomaga przegląd. Import przez MCP dopisuje wersje według
sumy zawartości. Usunięcie dokumentu z Git nie usuwa archiwum.
W razie konfliktu po przerwaniu importu sprawdź wskazany identyfikator
i prywatny indeks przed wznowieniem. Nie usuwaj notatek w celu ponowienia.
Karty i decyzje aktualizuj przy pracy nad zadaniem, bez harmonogramu.

## Kopie i odtwarzanie

Timer `finanse-docs-backup.timer` codziennie o 03:45 UTC tworzy kopię
SQLite, konfiguracji i indeksu w osobnym szyfrowanym repozytorium restic.
Usługa sprawdza odtworzone pliki, integralność bazy i obecność notatek.
Kontroluj wynik usługi i zajętość dysku. Nie ma automatycznego kasowania.
Repozytorium i klucz są na tym samym VPS. Przechowuj poza serwerem
oddzielnie kopię repozytorium i klucz. Chroń je jak dostęp do całej bazy.

Odtwarzaj wybrany snapshot do nowego prywatnego katalogu. Sprawdź
`PRAGMA integrity_check`, dopasowanie indeksu i otwarcie tablicy w izolowanej
instancji zgodnej wersji. Przed przełączeniem uzyskaj zgodę operatora.
Zachowaj pierwotny wolumen, przywróć indeks razem z bazą, unieważnij stare
tokeny i sprawdź dostęp właściciela oraz MCP przed otwarciem ruchu.

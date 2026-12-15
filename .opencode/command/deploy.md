---
description: Przygotuj wersjonowany release i wdróż wyłącznie po zgodzie użytkownika
---

Użyj finanse-release-operations. Po potwierdzeniu wydania uzgodnij stan karty i dokumentacji przez finanse-knowledge.

Produkcja: `https://finanse.birek.online`, VPS Docker Compose. Nie migruj do Cloudflare.

Dla zwykłych zmian aplikacji używaj zainstalowanego `finanse-release <pełny SHA>`.
Kontroler sprawdza pakiet z zaliczonego pushu do chronionego `main`.
Potwierdzenie pełnego SHA zatwierdza dokładne obrazy, odczyty produkcji,
kopię z próbą odtworzenia, wdrożenie i ewentualny rollback aplikacji.
Stałe środowisko dev zostało usunięte.
Zmiany UI sprawdzaj w przeglądarce, po zalogowaniu, jeśli jest to wymagane,
na syntetycznych danych. Same zmiany dokumentacji nie wymagają wdrożenia aplikacji.

[Instalacja i odbiór](../../docs/operations/one-command-release.md).

Poniższa procedura obowiązuje dla migracji, zmian infrastruktury lub narzędzi
wydania oraz rozbieżności z zatwierdzonym stanem produkcji.

1. Przed wdrożeniem przeczytaj `docs/operations/backup-restore.md`, sekcję
   „Versioned Application Releases And Rollback”, oraz prywatne metadane
   `/opt/finanse/webapp/releases/active-release.json`. Ustal aktywny override,
   rewizje poszczególnych usług i istniejący rollback. Wznów od ostatniej
   ważnej bramki opisanej w „Przekazanie wydania między agentami”.
   Prowadź jeden prywatny zapis poza Git:

   ```text
    Kandydat / aktywna rewizja:
    Przypięte obrazy i wejścia / rollback:
    Zmiany od ostatniego zatwierdzonego stanu / źródła / braki:
    Ostatnia zaliczona bramka / ścieżka do dowodu:
   Następny krok / warunek STOP:
   Brakująca zgoda / zakres / liczba uruchomień:
   ```

   Nie wypisuj sekretów. Przed pierwszym odczytem produkcji sprawdź fazę Git
   na docelowym checkoutcie, pod docelowym UID i w czystym środowisku launchera.
   Nie zmieniaj właściciela ani `safe.directory`, żeby wymusić przejście.
2. Wymagaj zatwierdzenia dokładnej rewizji i zakresu wdrożenia. Przejście testów
   lub scalenie PR samo w sobie nie upoważnia do wdrożenia.
   Dla wydania aplikacji w projekcie jednoosobowym użyj wariantu opisanego
   w „Wydanie z jednym operatorem”. Jedna akceptacja może objąć dokładne
   obrazy i deskryptor oraz wskazany w nim odczyt pod blokadą. Wymaga
   dowodów i potwierdzonego stanu oczekiwanego. Odczyt poza tą ścieżką,
   instalacja narzędzi, migracja i zmiana infrastruktury mają własny zakres zgody.
   Po uzyskaniu zgody obejmującej odczyt rzeczywistego środowiska uruchom
   readonly przez przejrzany i zaakceptowany launcher V2, zgodnie z sekcją
   „Read-only release preflight” w procedurze. Nie uruchamiaj checkera z kandydata.
   Najpierw wymagane są dokładne zewnętrzne piny pakietu/runtime, toolchainu,
   opcjonalnego scope proof i prywatny receipt rzeczywistej zgody administratora.
   Lokalny odbiór kodu nie jest zgodą na pakowanie/instalację ani odczyty produkcji.
    Podaj pełne SHA, pełną listę Compose/env/projekt/PG, prywatny scratch0700
    oraz zatwierdzony inventory i jego SHA256. Oprzyj spis na wcześniejszych
    dowodach lub zatwierdzonych zmianach. Nie wydawaj inventory z bieżących
    obserwacji ani nie zmieniaj aktywnych metadanych, aby kontrola przeszła.
    Sam wskaż operatorowi pakiet do przeglądu, dokładny SHA-256 i różnice;
    brak potwierdzonego stanu oczekiwanego oznacza STOP. Po autoryzowanej zmianie
    konfiguracji lub odtworzeniu usług utrwal nowy stan i pełną listę
    zachowanych migratorów, nawet jeśli się nie zmieniła. Nie przenoś zgody
    V2 na inne wejścia lub kandydata.
   `blocked`/exit2 oznacza STOP; exit0 to klasyfikacja źródeł/schematu, nie zgoda
   lub production-ready. Oceń zewnętrzny env/mounty/ingress osobno.
   Sprawdź również gotowość każdej zmienionej funkcji, nie tylko health API.
   Dla sekretu zapisz wyłącznie obecność, poprawność formatu i zgodność między
   wymaganymi usługami; brak odnotuj jawnie, nie zgłaszaj funkcji jako gotowej.
   Domyślne unknown scope nadal blokuje; jedynie exact review proof dla plików
   checkera/deploy może uznać konkretną zmianę tooling. Nie pozwala to instalować
   narzędzi, zmieniać etykiet aplikacji lub pomijać wcześniejszego blocked V1.
   `no_rollout` dla samych docs/testów/zatwierdzonego tooling oznacza brak nowych bajtów aplikacji:
   nie buduj i nie restartuj identycznych usług wyłącznie dla nowszej etykiety.
   `app_only` na już zmigrowanym schemacie nie upoważnia do ponownego backfillu;
   `migration_then_app` wymaga osobnej zgody na dokładną migrację.
   Po zmianie stanu raport jest nieaktualny; przed mutacją ponów sprawdzenie
   pod istniejącym deploylock. Bramka nie zastępuje żadnego z dalszych dowodów.
3. Przy ustaleniu docelowego headu, przed budową, sprawdź fizyczny
   runtime odtwarzania i porównaj jego graf z bieżącym oraz docelowym
   schematem. Gdy potrzebna jest zmiana, dołącz przełączenie i osobne
   dowody `rehearsal` oraz `after_rollout` do jednego arkusza wydania.
   Zobacz „Stałe wskazanie narzędzia odtwarzania”.
   Gdy instalujesz nowy runtime, rozpakuj pakiet do prywatnego katalogu,
   usuń zapis grupowy i publiczny z rozpakowanych plików oraz katalogów
   bez zmiany bitów wykonywania. Po instalacji uruchom odczytową kontrolę
   `restore_runtime_pointer.py --check-target <fizyczny-katalog> --revision <pełny-SHA>`
   przejrzanym helperem zawierającym tę opcję. Pod blokadą wydania ponów tę
   kontrolę przed zatrzymaniem usług i ponownie przed zmianą schematu.
   Błąd kończy przygotowanie wydania.
   Uruchom testy, lint, typy i build. Przygotuj wersjonowany pakiet przez
   `ops/prepare_release.py` i skontroluj wynikowy Compose. Zmiana
   `backend/requirements.txt` wymaga nowego, zweryfikowanego runtime; nie obchodź
   zabezpieczenia przez podanie fałszywej rewizji starego obrazu.
   Po zbudowaniu backendu/workera obowiązkowo uruchom `ops/verify_release.py`
   dla gotowego pakietu i numerycznych non-root UID:GID obu usług z finalnego
   wyrenderowanego Compose (nie z domyślnego USER obrazu). Zachowaj JSON dowodu
   dla dokładnych image IDs. Błąd/timeout/import/read-access oznacza STOP przed
   `compose up`; nie obchodź go przez root lub podłączenie produkcyjnego env/DB.
   Jeśli obrazy przebudowano/przetagowano lub zmieniono docelowego użytkownika,
   bramkę uruchom ponownie i porównaj IDs dowodu z obrazami wdrożenia.
4. Przed przełączeniem sprawdź pin rzeczywiście używanego narzędzia restore
   i zgodność drzewa migracji ze schematem snapshotu oraz docelowym headem.
   Wykonaj i zweryfikuj kopię, wiążąc odtworzenie z pełnym ID snapshotu;
   sam udany cykliczny restore z selektorem `latest` tej bramki nie zamyka.
   Zachowaj obrazy rollbacku oraz identyfikatory usług danych. Uzgodnij
   obrazy, override i schemat rollbacku z próbą; rozbieżność oznacza STOP.
   Nie uruchamiaj importów, migracji ani napraw historycznych transakcji jako
    niejawnego kroku deployu.
   Dla migracji harmonogramów sprawdź
   [warunki rollbacku aplikacji](../../docs/operations/recurring-rollback-compat.md).
5. Stosuj pełną listę Compose: bazowy `/docker/finanse/compose.yaml`,
   `/docker/finanse/compose.prod.yaml` oraz zatwierdzony `compose.release.yaml`,
   z istniejącym plikiem środowiska. Używaj `up -d --no-deps --no-build` tylko
   dla zatwierdzonych usług. Sam frontend można wymienić wyłącznie wtedy, gdy
   nie wymaga nowego API; nowe endpointy wymagają spójnego backendu i frontendu.
6. Sprawdź rewizje/obrazy, brak host mountu `/app`, niezmienione usługi danych,
    HTTPS, pliki statyczne, API health, odrzucenie anonimowych odczytów oraz logi.
   Zapisz świeże dowody retencji, gotowości workera i wymaganego okna obserwacji.
   Nie wykonuj mutacji danych użytkownika w ramach smoke testu.
7. Przy awarii użyj zapisanego, zgodnego pakietu rollbacku w granicach zgody.
   Nie wybieraj celu z niespójnych metadanych. Publikuj `verified-live` atomowo
   pod blokadą, zgodnie z „Odbiorem i publikacją metadanych” w runbooku.
   Nie dziedzicz flag sukcesu i nie zastępuj brakującego dowodu statusem.
   Zapisz w PR wynik bez prywatnych artefaktów.

Nie używaj samodzielnego bazowego Compose, `make up` ani `make restart`:
może to odtworzyć stare mounty kodu i ominąć wersjonowany release. Nie usuwaj
obrazów lub kopii rollbacku bez osobnej zgody.

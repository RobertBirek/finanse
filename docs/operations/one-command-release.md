# Jedno polecenie wydania aplikacji

## Przygotowanie i wznowienie wydania

Uruchom `finanse-release <pełny SHA> --plan`. Kontroler wybiera push do
chronionego `main` dla podanej rewizji. Wynik `waiting_for_ci` i kod 2
oznaczają, że można ponowić to samo polecenie po zakończeniu CI.
Wynik `ci_failed` wskazuje nieudany przebieg. Po sukcesie kontroler sprawdza
identyfikator artefaktu, sumę ZIP z GitHub, manifest i archiwum obrazów.
Przechowuje jeden zweryfikowany ZIP w prywatnym katalogu stanu i ponownie
sprawdza jego sumę przed użyciem. Przerwane pobieranie ponawia od początku.

Pakiet do decyzji powstaje w `plan-<SHA>.json` w katalogu stanu.
Przy wydaniach wymagających deskryptora podaj zatwierdzoną ścieżkę i sumę
przy pierwszym planowaniu. Kolejne wywołania dla tej rewizji odczytują je
z pakietu. Gdy stan to `awaiting_approval`, uruchom `finanse-release <pełny SHA>`.
Zmiana artefaktu, deskryptora, kontrolera lub stanu wyjściowego wymaga
ponownego `--plan`. Zatwierdzenie wydania następuje w terminalu.
Kontrole produkcji, kopii, odtworzenia i workera odbywają się przy wdrożeniu.

Polecenie `finanse-release <pełny SHA> --status` odczytuje lokalny zapis.
Pokazuje ostatni zapisany etap, czas od gotowości identycznego pakietu do
zgody i czasy etapów po zgodzie. Przy bezpośrednim wydaniu mierzy oczekiwanie
od wyświetlenia pytania w terminalu. Czas CI w pakiecie obejmuje czas od utworzenia przebiegu
do jego zakończenia. Stan `recovery_required` wskazuje dziennik przerwanego
przełączenia i obowiązującą procedurę `--recover`. Stan `rolled_back` oznacza
potwierdzony powrót do poprzedniego wydania.

## Wydanie z jednym operatorem

Ten wariant obsługuje wydanie `app_only` w zakresie `reports_ingress_v1`.
Użyj wdrożonego kontrolera w wersji kontraktu 3 i standardowego deskryptora
V2. W miejsce pól `external_review`, `external_review_sha256` i
`external_report` podaj `caddy_config_sha256` oraz `approval_sha256`.
Pierwsze pole przypina zaakceptowany stan pliku `/etc/caddy/Caddyfile` w
kontenerze `caddy`. Drugie przypina prywatny plik wskazany w polu `approval`.
Ten plik zawiera wszystkie pola receipt V2 poza `operator_reference`.
Warianty deskryptora są rozłączne.

Operator może sam przejrzeć pochodzenie spisu, zmiany narzędzi, dowody CI,
readiness, próbę funkcji oraz zakres przekazany narzędziu postflight.
Suma Caddyfile i tożsamości ingressu muszą pochodzić z potwierdzonego stanu
oczekiwanego. Rozbieżność z bieżącą konfiguracją zatrzymuje wydanie.
Kontroler po potwierdzeniu operatora tworzy tymczasowy receipt V2 z datą,
pełną rewizją i sumą deskryptora w `operator_reference`. Launcher sprawdza
receipt przy odczycie pod blokadą. Osobnej zgody na zakres wymagają instalacja nowych
narzędzi, dostęp do wskazanego konta oraz wcześniejsza zmiana konfiguracji
workera. Dopuszczalność izolacji przeglądarki również podlega ocenie operatora.

Uruchom `finanse-release <rewizja> --plan --preflight-descriptor <plik>
--preflight-descriptor-sha256 <suma>`. Wariant jednoosobowy podaje obrazy,
rollback i zakres kontroli po akceptacji. Plan nie używa launchera do odczytu
produkcji. Właściwe wydanie uruchom tymi samymi argumentami bez `--plan`.
Wpisz razem pełną rewizję i sumę deskryptora wyświetlone przez kontroler.
To potwierdzenie obejmuje odczyt w ramach wydania i operacje wydania, w tym
kopię, próbę odtworzenia oraz rollback. Jeśli operator wyraźnie zatwierdził
te wartości poza terminalem, zachowaj źródło jego zgody razem z pakietem.

Pod blokadą kontroler sprawdza aktualny spis, schemat i gotowość workera.
Porównuje ID kontenera Caddy, ID i skład dedykowanej sieci, DNS widziany
z frontendu i sumę Caddyfile. Przed załadowaniem obrazów potwierdza też zdrowie
HTTPS i odmowę anonimowego dostępu. Dalej sprawdza wyrenderowany Compose,
odtwarza kopię i ponawia kontrolę ingressu tuż przed przełączeniem. Po
przełączeniu do publikacji `verified-live` wymagane są zielony postflight
funkcji wraz z unieważnieniem sesji i ponowna zgodność ingressu. Błąd na tym
etapie uruchamia rollback. W metadanych wydania pozostają sumy obu raportów
ingressu.

## Wydanie z osobno przejrzanym zakresem V2

Dla zakresu wymagającego `/deploy` nie wystarcza domyślna klasyfikacja
kontrolera. Opcja `--preflight-descriptor <plik> --preflight-descriptor-sha256
<SHA256>` włącza ponowny V2 pod blokadą wdrożenia, przed załadowaniem obrazów,
kopią lub przełączeniem. Deskryptor jest prywatnym plikiem JSON root 0600
w katalogach root niedostępnych dla innych. Jego dokładny hash i wszystkie
wejścia wymagają osobnego przeglądu i akceptacji. Pominięcie jednej z dwóch
opcji blokuje wydanie. Bez tych opcji obowiązuje dotychczasowa, węższa
klasyfikacja zwykłych wydań.

Deskryptor standardowy zawiera dokładnie pola `python`, `python_sha256`, `bundle`,
`launcher_sha256`, `bundle_sha256`, `toolchain`, `toolchain_sha256`,
`approval`, `inventory`, `inventory_sha256`, `scope`, `scope_sha256`,
`review_report`, `readiness_report`, `repository`, `postgres_service`,
`external_review`, `external_review_sha256`, `external_report`, `verifier`,
`verifier_sha256`, `feature_plan`, `feature_plan_sha256`, `postflight_tool`
i `postflight_tool_sha256`. Ścieżki są
bezwzględne; pliki uruchamialne i deskryptor muszą mieć zaufanego właściciela
i uprawnienia. Launcher sprawdza pin pakietu, toolchainu, spisu, dowodu zakresu,
readiness oraz rzeczywisty receipt akceptacji. Kontroler przekazuje bieżący
override jako ostatni Compose i weryfikuje schemat, rewizje, obrazy wszystkich
usług oraz piny raportu. Wynik inny niż `app_only` albo oczekująca migracja
blokują przełączenie. Nieznana dodatkowa bramka, w tym konieczność przebudowy
i weryfikacji runtime'u po zmianie zależności backendu, wymaga osobnej procedury.

Po wyrenderowaniu docelowego Compose kontroler uruchamia osobno zaakceptowany,
przypięty verifier obrazów z rzeczywistymi numerycznymi UID:GID backendu i workera.
Sprawdza wynik i ID obrazów, użytkowników oraz usunięcie kontenerów próbnych.
Brak takiego dowodu zatrzymuje wydanie przed kopią i przełączeniem.

`external_review` jest niezależnie zaakceptowanym prywatnym JSON 0600 o polach
`version` (1), `candidate` (pełny SHA), `inventory_sha256`, `image_ids`
(backend, worker, frontend), `result` (`accepted_no_open_critical_or_important`)
i `report_sha256`. Ostatnie pole przypina dokładne bajty `external_report`,
który opisuje osobny przegląd konfiguracji, w tym sieci i ingressu. Nie twórz
rekordu akceptacji bez rzeczywistego niezależnego przeglądu. V2 nie sprawdza
konfiguracji zewnętrznej i zielony wynik nie oznacza gotowości produkcyjnej.
Właściwe zgody na narzędzia, odczyt, obrazy i wydanie oraz pozostałe bramki
kopii, próby odtworzenia i rollbacku nadal obowiązują. Zmiana kandydata lub
wejść unieważnia odpowiednie dowody. Zapisany raport z preflightu jest wiązany
z metadanymi dopiero po zaliczonym wydaniu.

Plan funkcji i przejrzane narzędzie po przełączeniu są obowiązkowe
dla tej ścieżki. Plan 0600 zawiera dokładnie `version`, `candidate`, `image_ids`,
`ci_run`, posortowane `changed_paths`, `scope`, `account_email`, `caddy_id`,
`ingress_network_id`, `ingress_network_name`, `backend_container`, `frontend_container`,
`browser_image_id`, `synthetic_evidence`,
`synthetic_evidence_sha256`, `browser_security`, `openssl_sha256`, `docker_sha256`,
`ca_bundle_sha256` i `review_result`. Obsługiwany zakres
`reports_ingress_v1` ogranicza zmiany aplikacji do raportów i wskazanych plików
frontendu ingressu; inne wymagają osobnej procedury. Potwierdzenie przeglądu
ma wartość `accepted_no_open_critical_or_important`. W trybie jednoosobowym
operator używa go po sprawdzeniu przypiętego narzędzia i dowodów funkcji.
Standardowy deskryptor zachowuje wymóg niezależnego przeglądu.
Prywatny dowód syntetyczny wiąże tę
samą rewizję, obrazy i push CI oraz wyniki testu przeglądarki, unieważnienia
sesji, jej izolacji i syntetycznego testu ingressu.

Wartość `browser_security` jawnie określa wariant izolacji:
`container_only_network_none_chromium_sandbox_disabled`. W przeprowadzonych
próbach sandbox Chromium nie uruchamiał się z powodu ograniczeń hosta; izolację
zapewniał kontener bez sieci, bez uprawnień, z ograniczonym przekazem. Wariant
ten wymaga oddzielnej oceny i nie jest równoważny działającemu sandboxowi Chromium.

Kontroler sprawdza pin osobno zaakceptowanego narzędzia poza checkoutem i ID
osobno zaakceptowanego obrazu przeglądarki. Po przełączeniu, pod tą samą
blokadą, przekazuje plan narzędziu przez standardowe wejście i akceptuje tylko
ograniczony wynik związany z tymi samymi obrazami, CI, Caddy i siecią. Wynik
musi potwierdzać wyrenderowanie raportu, wymagane odczyty, konfigurację ingressu,
izolację i wyłącznie odczytowy przekaz, sprawdzenie TLS źródła oraz unieważnienie
krótkiej sesji. Tokeny, adres konta i dane finansowe nie mogą trafić do wyniku.
Brak narzędzia lub dowodu blokuje wydanie przed przełączeniem; błąd po
przełączeniu uruchamia zatwierdzony rollback przed publikacją `verified-live`.
Instalacja narzędzia i obrazu, dostęp do wskazanego konta oraz samo wydanie
wymagają odpowiednich osobnych zgód. Obecny prototyp testu jest syntetyczny
i nie stanowi gotowego narzędzia produkcyjnego.

Przed przygotowaniem kopii użyj `finanse-release <pełny SHA> --plan`.
Polecenie podaje obrazy z właściwego CI, wersję kontraktu, sumę kontrolera,
cel rollbacku i powody zatrzymania. Uruchomione z checkoutu pokazuje także
rozbieżność z wersją zainstalowaną na VPS. Ze standardowym zatwierdzonym
deskryptorem V2 wykonuje odczyt pod blokadą. Kod 2 oznacza niespełniony warunek.

Dla `rebuild_and_verify_runtime` deskryptor zawiera dodatkowo
`restore_runtime_manifest` i `restore_runtime_manifest_sha256`.
Manifest jest prywatnym plikiem JSON z polami `version` (1), `candidate`,
`runtime_root` i `files` (mapa względnych ścieżek do SHA-256). Obejmuje
źródła odtwarzania i pełne środowisko Python. Kontroler porównuje źródła
z Git i sprawdza pliki przed próbą oraz po niej. Wrapper odtwarza tę samą
kopię osobno na aktywnym i przygotowanym runtime w izolowanych bazach.
Brak zgodnego dowodu zatrzymuje przełączenie. Wydanie bez migracji zachowuje
wskaźnik działającego runtime; szersze operacje pozostają w `/deploy`.

Przed przełączeniem kontroler wymaga workera obsługującego łagodne
zatrzymanie ARQ. Sprawdza także aktywne zadania cykliczne. Worker z wcześniejszego
wydania, który nie obsługuje tego protokołu, wymaga osobnego przejścia przez
`/deploy`; kontroler zatrzyma się przed backupem i przełączeniem.

Dla starszego obrazu z ARQ obsługującym `job_completion_wait` przygotuj
jednorazowy override wyłącznie workera. Zachowaj dokładny obraz, UID:GID,
środowisko, sieci, mounty i pozostałe ustawienia. W przypiętym poleceniu
startowym zastosuj dokładną listę argumentów `WORKER_BRIDGE_COMMAND`
z kontrolera (bez dodatkowego entrypointu). Zachowuje ona standardowy CLI
ARQ i ustawia okno łagodnego zatrzymania na 120 sekund. Kontroler rozpoznaje
wyłącznie tę dokładną konfigurację. Zmianę polecenia traktuj jako zmianę
konfiguracji w `/deploy`, z osobnym planem powrotu.

Pierwsze zatrzymanie dotyczy nadal starego procesu. Przed nim wymagane są
blokada wdrożenia, zatrzymanie dopływu pracy i potwierdzony brak pracy
aktywnej lub możliwości jej rozpoczęcia. Sam pusty wynik skanowania Redis
nie wystarcza, bo działający worker może uruchomić zadanie cykliczne.
Jeśli nie ma udowodnionej procedury odgrodzenia starego procesu, zatrzymaj
operację. Po zmianie sprawdź start workera i zapisz zweryfikowany stan Compose
oraz nowe ID kontenera przed zwykłym wydaniem. Próba syntetyczna potwierdziła
dokończenie aktywnego zadania po TERM z włączonym ustawieniem w starym obrazie
`8645372`; nie dowodzi bezpiecznego zatrzymania procesu uruchomionego bez niego.

Dziennik `pending-release.json` powstaje przed zatrzymaniem workera.
Po przerwaniu operacji pod blokadą uruchom `finanse-release --recover`.
Przy poprzednich aktywnych metadanych narzędzie odtwarza poprzednie obrazy
i potwierdza aktualne ID kontenerów. Jeśli nowe zweryfikowane metadane zdążyły
zostać opublikowane, narzędzie najpierw sprawdza ich hash, schemat i działające
usługi, po czym kończy aktualizację stanu kontrolera. Nieznany stan pozostawia
dziennik i wymaga decyzji operatora.

Po zaliczonym pushu do `main` uruchom `finanse-release <pełny SHA>` na VPS.
Wpisanie pełnego SHA zatwierdza wyświetlone obrazy i powrót do poprzedniego wydania.
Polecenie zapisuje dowody prywatnie. Komunikat STOP oznacza, że wydanie wymaga
decyzji operatora. Po rollbacku można ponowić wydanie po potwierdzeniu
odtworzonego stanu oraz nowych ID kontenerów.

## Jednorazowe uruchomienie

1. Zrecenzuj zmianę narzędzi i włącz ją do historii `main` **bez squashowania**.
   Udostępnij na `main` zgodną historię obecnej produkcji, bez naruszania
   niezależnych zmian w roboczym checkoutcie. Zapisz zaakceptowany commit
   integrujący narzędzia jako `bootstrap_anchor` i aktualną pełną rewizję jako
   `bootstrap_previous`. Ta wyjątkowa granica działa tylko na pierwszym wydaniu
   i musi mieć taki sam kod aplikacji oraz migracje jak aktywna produkcja.
2. Z zatwierdzonego checkoutu zainstaluj jako root `finanse-release` w
   `/usr/local/sbin` oraz `backup-restore` i katalog `backup-bin` razem w
   `/usr/local/lib/finanse-release`. Pliki i katalogi muszą należeć do root i nie
   być zapisywalne przez grupę ani innych. Zapisz na VPS osobne poświadczenie
   GitHub (fine-grained token ograniczony do repozytorium Finanse z Actions
   i Contents tylko do odczytu) w pliku root 0600. Polecenie nie używa
   domyślnego logowania administratora GitHub. Repozytorium użyte przez
   kontroler jest osobnym checkoutem Git z odczytem zdalnego `main`; kontroler
   nie uruchamia żadnego skryptu z pobranego commitu.
3. Przygotuj prywatny katalog stanu obok istniejących wydań produkcyjnych, np.
   `/opt/finanse/webapp/releases/one-command`, i zapisz w nim `active.json` (0600).
   `init-baseline <zatwierdzony inventory V2> <zatwierdzony SHA256> <aktywne metadane> <dowód poprzedniego wydania>`
   generuje propozycję bez odczytu Dockera. Sprawdź i zatwierdź ją niezależnie.
   Późniejsze stany wynikają z zaliczonego i jawnie zatwierdzonego wydania.
4. Ustaw `/etc/finanse-release/config.json` (root, 0600). Użyj dokładnych wartości
   z zatwierdzonego spisu i plików instalacji. Przykładowe pola:

```json
{
  "github": "RobertBirek/finanse",
  "github_token_file": "/etc/finanse-release/github-actions-read.token",
  "remote": "https://github.com/RobertBirek/finanse.git",
  "repository": "/var/lib/finanse-release/git",
  "state": "/opt/finanse/webapp/releases/one-command",
  "active_release": "/opt/finanse/webapp/releases/active-release.json",
  "workflow_sha256": "SHA256 zaakceptowanego .github/workflows/ci.yml",
  "bootstrap_anchor": "zaakceptowany pełny SHA wdrożenia narzędzi",
  "bootstrap_previous": "pełny aktywny SHA",
  "backup_restore": "/usr/local/lib/finanse-release/backup-restore",
  "lock": "/run/lock/finanse-deploy.lock",
  "project": "finanse",
  "url": "https://finanse.birek.online",
  "compose": ["/docker/finanse/compose.yaml", "/docker/finanse/compose.prod.yaml"],
  "env_file": "/docker/finanse/.env",
  "postgres_os_user": "70:70",
  "psql": "/usr/local/bin/psql",
  "pg_socket": "/var/run/postgresql",
  "pg_port": "5432",
  "pg_database": "zgodnie z zatwierdzonym spisem",
  "pg_role": "zgodnie z zatwierdzonym spisem",
  "containers": {
    "backend": "finanse-backend", "worker": "finanse-worker",
    "frontend": "finanse-frontend", "postgres": "finanse-postgres",
    "redis": "finanse-redis", "stirling": "finanse-stirling"
  }
}
```

Przed zatrzymaniem zapisów w ręcznym wydaniu z migracją uruchom pod blokadą
wdrożenia `finanse-release --check-backup`. Polecenie sprawdza ścieżkę skryptu
z wyrenderowanego celu `backup` produkcyjnego Makefile oraz dostępność jego
checkoutu Git. Zwykłe wydanie wykonuje tę kontrolę pod własną blokadą.
Przejście kontroli ścieżki nadal wymaga osobnego dowodu świeżej kopii i próby
odtworzenia podczas wydania. Kopia z kontrolą retencji i każde odtworzenie
mają po dwie godziny, zgodnie z limitami zadań systemd. W razie przerwania
plik `backup-restore.stage` w katalogu próby wskazuje wykonywaną operację.
Przełączenie wymaga pełnej weryfikacji tego samego świeżego snapshotu.

## Odbiór

Workflow dispatch na gałęzi służy do prób. Kontroler produkcji akceptuje tylko
artefakt udanego pushu do chronionego `main` i przypięte bajty workflow.
Przed pierwszym przełączeniem przećwicz trzy obrazy i rollback w osobnym
projekcie Docker z syntetyczną bazą i kolejką. Sprawdź próbę z błędnym
identyfikatorem obrazu i zmienionym Compose. Te próby nie potrzebują sekretów
produkcyjnych.

Po pierwszym zaliczonym wydaniu przez nową ścieżkę usuń routing tylko
`dev.finanse.birek.online`, zatrzymaj jego projekt Compose i zachowaj checkout,
konfigurację, wolumeny i kopie. Przed usunięciem routingu sprawdź jego dokładną
konfigurację i wykonaj kopię umożliwiającą przywrócenie adresu.

Zaliczenie obejmuje trzy kolejne zwykłe wydania, każde z jedną zgodą i bez
ręcznych kroków pomiędzy zgodą a obserwacją produkcji. Cel to 15 minut od
zgody. Czas CI licz oddzielnie. Jeśli dłużej trwa kopia lub test, odnotuj
opóźnienie i zachowaj bramkę.

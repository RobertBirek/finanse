# Kod źródłowy bezpośrednio na produkcji — wariant do odbioru

Status: **przygotowanie, nie aktywacja**. Zatwierdzony tryb obrazowy obowiązuje
do chwili osobnego zatwierdzenia i wykonania zmiany infrastruktury. Ten plik nie
 jest zgodą na odczyt sekretów, przełączenie usług ani migrację bazy.

## Zachowanie po zatwierdzonym przełączeniu

`/opt/finanse` staje się źródłem kodu produkcyjnego. Zapis pliku frontendu lub
backendu zmienia usługę przed commitem i przed sprawdzeniem przez CI. Błędna lub
niedokończona edycja może wyłączyć aplikację albo zmienić prawdziwe dane; restart
backendu wykonuje jego zwykły kod startowy. Vite udostępnia przeglądarce kod
źródłowy frontendu, więc nie wolno umieszczać w nim sekretów. Backend montuje
`app` tylko do odczytu. Migracje i instalacja zależności pozostają oddzielnymi
operacjami, wymagającymi zwykłej procedury i osobnych zgód.

Nginx przyjmuje wyłącznie host `finanse.birek.online`, przekazuje API i zachowuje
dotychczasowe limity uploadu, a pozostałe żądania i WebSocket kieruje do Vite.
Na starcie przypina pojedynczy adres Caddy rozwiązywany w sieci ingress; nagłówki
adresu i protokołu przyjmuje wyłącznie od tego adresu. Nadzorca sprawdza DNS co
dwie sekundy i zatrzymuje frontend, jeśli adres się zmieni lub DNS przestanie
działać; kontener po restarcie przypina adres ponownie. W krótkim okresie do
wykrycia zmiany obowiązuje poprzedni pin, dlatego zmiany sieci i odtwarzanie
Caddy wymagają kontrolowanego skoordynowania z frontendem. Vite działa jako
nieuprzywilejowany użytkownik, w osobnej sieci wewnętrznej bez dostępu do sieci
bazy i z przypiętymi zależnościami na wolumenie tylko do odczytu. Zmiana
`package.json` lub `package-lock.json` zatrzymuje Vite: trzeba zbudować i
zweryfikować nowy obraz oraz użyć nowego wolumenu zależności. Wolumen nie jest
źródłem prawdy o wersji; zachowaj pełny identyfikator obrazu, hash lockfile i
nazwę świeżego wolumenu. Katalog `/opt/finanse/frontend/node_modules` musi
istnieć jako punkt montowania, ale jego zawartość nie jest używana.

Watcher workera uruchamia osobny proces ARQ i przy zmianie kodu zatrzymuje
pobieranie kolejnych zadań, czeka na zakończenie aktualnych i uruchamia nowy
proces. Timeout każdego zadania oraz okres zatrzymania kontenera wyznaczają
maksymalny czas oczekiwania; zbyt duża konfiguracja nie uruchomi workera.
Nagłe zabicie kontenera lub hosta nadal może przerwać zadanie. Zmiana samego
watchera lub zależności Pythona wymaga kontrolowanego odtworzenia kontenera;
nie stosuj restartu podczas aktywnego zadania bez jego bezpiecznego zamknięcia.

Po zakończeniu logicznej zmiany uruchom adekwatne testy, lint i kontrolę typów,
sprawdź różnice, a następnie utwórz commit i prześlij go przez wymagane reguły
chronionego `main`. GitHub może nie odpowiadać bieżącym bajtom produkcji; zapisuj
w dzienniku stan drzewa, czas i wynik kontroli. Nie wykonuj automatycznych
commitów. W trybie live istniejący `finanse-release` i jego `active.json` nie
opisują działającego kodu: nie uruchamiaj go ani nie publikuj metadanych
`verified-live`, dopóki nie przywrócono i nie zweryfikowano trybu obrazowego.

## Przygotowanie do przeglądu i przełączenia

1. Sprawdź bieżący stan niezależnie zatwierdzonego inventory, aktywnego wydania,
   obrazy i ich identyfikatory, pełny wyrenderowany Compose, konfigurację proxy,
   runtime odtwarzania, bieżący i docelowy schemat bazy oraz zależności. Zapisz
   dowody prywatnie, bez wypisywania sekretów. Nie zastępuj inventory samym
   odczytem stanu bieżącego.
2. Wykonaj odpowiednie kontrole repozytorium i próby `acceptance.compose.yaml`
   na osobnym projekcie z syntetyczną bazą i kolejką: login, HTTPS/WSS, odmowa
   obcego Host, aktualizacja UI i API, aktywne zadanie przy zmianie, błędny kod,
   powrót obrazów oraz brak migracji przy starcie. Porównaj stan bazy przed i po
   restarcie i zakres udowodnionej zgodności rollbacku.
3. W osobnej procedurze wykonaj wymagane migracje po zgodzie na dokładny zakres;
   potwierdź kopię, odtworzenie i zgodność starej aplikacji z docelowym schematem.
   Bez tego nie montuj nowszego kodu wymagającego nowych tabel.
4. Zbuduj Vite z dokładnego, przejrzanego commitu; zanotuj ID obrazu, hash
   lockfile oraz nowy, nieużywany wolumen zależności. Przejrzyj `compose.live.yaml`,
   dokładny plik Nginx i zmiany w Compose względem aktywnego wydania. Sprawdź
   działanie WSS przez rzeczywisty npmplus i czy przyjmuje tylko żądany host.
5. Przedstaw operatorowi dokładne SHA, identyfikatory obrazów, pełny zakres usług,
   pliki Compose, migracje i sposób powrotu. Po osobnej zgodzie wykonaj procedurę
   zmiany infrastruktury pod blokadą wdrożenia. Ta instrukcja sama nie jest
   bezpieczną komendą produkcyjną: aktywny override i wejścia należy ustalić ze
   świeżych, zatwierdzonych dowodów, a nie z historycznych ścieżek.
6. Po zmianie sprawdź HTTPS/WSS, logowanie, zdrowie API, brak anonimowego dostępu,
   kontenery i obrazy, worker, niezmienione usługi danych oraz logi. Sprawdź
   widoczność zaakceptowanej zmiany bez mutowania danych użytkownika. Jeśli bramka
   nie przejdzie, przywróć wcześniej uzgodniony wariant obrazowy tylko po
   potwierdzeniu zgodności jego schematu.

Przy powrocie użyj zatwierdzonych, pełnych plików Compose w prawidłowej kolejności
bez override live, poprzednich obrazów i uzgodnionego sposobu zamknięcia workera.
Po przełączeniu potwierdź stan usług i odśwież niezależnie wymagane metadane oraz
inventory. Nie przywracaj snapshotu bazy, nie cofaj migracji ani nie usuwaj
wolumenów jako niejawnej części rollbacku aplikacji.

## Uruchomienie izolowanej bazy do prób

Do prób używaj tylko obrazów wskazanych w recenzji, bez produkcyjnego pliku env,
sieci, dokumentów ani wolumenów. Następujące polecenia są przeznaczone dla
czystego, izolowanego checkoutu; kopiują kod do katalogu tymczasowego. Zastąp
cztery identyfikatory `sha256:...` pełnymi lokalnymi ID obrazów z recenzji.

```bash
LIVE_DRILL_DIR=$(mktemp -d /tmp/finanse-live-drill.XXXXXX)
mkdir -p "$LIVE_DRILL_DIR"/{frontend,backend,ops}
rsync -a --exclude=node_modules --exclude=dist frontend/ "$LIVE_DRILL_DIR/frontend/"
mkdir -p "$LIVE_DRILL_DIR/frontend/node_modules"
rsync -a --exclude=__pycache__ backend/app backend/migrations backend/alembic.ini "$LIVE_DRILL_DIR/backend/"
cp -a ops/live-production "$LIVE_DRILL_DIR/ops/"
mkdir -p "$LIVE_DRILL_DIR/backend/tests/test_ops"
cp backend/tests/test_ops/live-caddy.Caddyfile "$LIVE_DRILL_DIR/backend/tests/test_ops/"
LIVE_DRILL_PROJECT="finanse-live-drill-$(basename "$LIVE_DRILL_DIR" | tr '[:upper:]' '[:lower:]' | tr -cd '[:alnum:]-')"
TEST_VITE_IMAGE="finanse-live-vite:$LIVE_DRILL_PROJECT"
docker build -f ops/live-production/Dockerfile.vite -t "$TEST_VITE_IMAGE" .
export LIVE_SOURCE="$LIVE_DRILL_DIR"
export TEST_BACKEND_IMAGE='sha256:...'
export TEST_WORKER_IMAGE='sha256:...'
export TEST_FRONTEND_IMAGE='sha256:...'
export TEST_CADDY_IMAGE='sha256:...'
export TEST_VITE_IMAGE
docker compose -p "$LIVE_DRILL_PROJECT" -f ops/live-production/acceptance.compose.yaml up -d --wait postgres redis
docker compose -p "$LIVE_DRILL_PROJECT" -f ops/live-production/acceptance.compose.yaml run --rm --no-deps backend alembic upgrade head
docker compose -p "$LIVE_DRILL_PROJECT" -f ops/live-production/acceptance.compose.yaml up -d backend worker live-vite caddy frontend
```

Port `127.0.0.1:5179` należy zwolnić przed próbą. Polecenie migracji dotyczy
wyłącznie nowej syntetycznej bazy w projekcie powyżej, a nie danych użytkownika.
Pisz testowe zmiany wyłącznie w `$LIVE_DRILL_DIR`. Nie kieruj przeglądarki do
rzeczywistej domeny przez publiczny DNS: zastosuj mapowanie nazwy do `127.0.0.1`.
Po próbie można zamknąć i usunąć jedynie utworzony wyżej projekt syntetyczny oraz
jego wolumeny poleceniem `docker compose -p "$LIVE_DRILL_PROJECT" -f
ops/live-production/acceptance.compose.yaml down -v`; nie używaj go dla projektu
`finanse`. Potwierdź nazwę projektu przed wykonaniem polecenia.

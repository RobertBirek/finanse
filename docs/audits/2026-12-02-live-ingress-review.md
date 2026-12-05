# Live mode — przegląd i izolowana próba Caddy

Przegląd kandydata `0aa965f` wykrył, że istniejący frontend i pierwotna
konfiguracja live ufają adresowi `172.24.0.2`, który w sprawdzonej konfiguracji
należał do frontendu, a faktyczny Caddy w sieci ingress miał `172.24.0.3`.
Mogło to powodować przypisywanie żądań adresowi proxy oraz wspólny licznik limitu
logowania dla tego samego e-maila. Poprzedni test TLS kierował ruch bezpośrednio
na Nginx i nie dowodził właściwego przekazania IP i protokołu przez Caddy.

Poprawka live rozpoznaje Caddy przez DNS prywatnej sieci, przypina jego pojedynczy
adres IPv4, odrzuca obce nagłówki Host i przekazuje protokół wyłącznie od
przypiętego proxy. Nadzorca zatrzymuje frontend, jeśli DNS lub adres się zmieni;
Docker ponawia start z nowym pinem. Odstęp prób wynosi dwie sekundy, ale czas
wykrycia zależy również od DNS i planowania procesów; zmiany Caddy i sieci trzeba koordynować z
frontendem. Powrót do poprzedniego obrazu przywraca również dotychczasowe
zachowanie starej konfiguracji proxy.

W odizolowanym projekcie z Caddy, Nginx i syntetycznym backendem sprawdzono:
rzeczywisty łańcuch HTTPS, odrzucenie podszytych XFF/protokołu od klienta i od
bezpośredniego nieufnego kontenera, odrzucenie Host `localhost`, IP oraz obcej
domeny, a także automatyczne odtworzenie frontendu po zmianie adresu Caddy.
Próba z rzeczywistym Vite oraz syntetyczną bazą i kolejką potwierdziła aktualizację
widoku przez HTTPS/WSS, logowanie i ochronę CSRF w trybie produkcyjnych ustawień
bezpieczeństwa oraz limit rozmiaru uploadu. Powtórzenie tych prób umożliwia
`backend/tests/test_ops/live_ingress_drill.py` (część dotyczącą Caddy i Nginx).

Próby są syntetyczne. Nie zastępują zatwierdzonego preflightu, sprawdzenia
rzeczywistej konfiguracji po zmianie, próby migracji na kopii danych ani odbioru
produkcji. Zmiana kandydata unieważnia wcześniejsze dowody związane z SHA.

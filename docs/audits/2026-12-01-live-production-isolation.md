# Live production — próby izolowane

Status: materiał do przeglądu, nie zgoda na instalację ani przełączenie.
Baza i kolejka prób były odrębne od produkcji, na syntetycznych danych. Kod
frontendu i backendu kopiowano do katalogu tymczasowego. W próbie użyto lokalnych
obrazów wydania `4ce74a70171e6fd17ebf367840e4e3b3ad104573` jako punktu
porównania, a nie jako dowodu bieżącego stanu produkcji.

## Sprawdzone scenariusze

- Migracje do `e6f7a8b9c0d1` uruchomiono jawnie na pustej bazie syntetycznej;
  uruchomienie usług live nie wykonywało migracji.
- Login w przeglądarce i uwierzytelniony odczyt kont działały. Anonimowy odczyt
  zwracał 401, nieznany Host dla Vite 403, zbyt duży upload 413.
- Przy syntetycznej konfiguracji bezpieczeństwa `production` i HTTPS sprawdzono
  ciasteczka Secure/HttpOnly/SameSite, odmowę POST bez dowodu CSRF i poprawne
  wylogowanie po podaniu tego dowodu.
- Przeglądarka po HTTPS odebrała zmianę widoku przez WSS. Sprawdzono zmianę
  backendu, błąd składni obu części i odzyskanie działania po poprawce.
- Vite nie rozwiązywał adresu syntetycznej bazy w odizolowanej sieci. Zmiana
  pliku zależności zatrzymała Vite. Próba zapisu do wolumenu zależności
  zamontowanego tylko do odczytu została odrzucona.
- Długie zadanie syntetyczne zostało ukończone raz przed restartem workera.
  Dodatkowo serię szybkich zmian obsłużono bez zatrzymania nadzorcy. Testy
  jednostkowe obejmują konfigurację czasu zamknięcia i gotowość workera.
- W oddzielnej próbie faktyczny import syntetycznego wyciągu został celowo
  opóźniony po przydzieleniu zadania; zmiana kodu wywołała łagodne zamykanie,
  a import osiągnął `ready` w pierwszej próbie przed restartem procesu.
- Na schemacie syntetycznym uruchomiono starszy obraz backendu i frontendu:
  działały health, strona, logowanie, uwierzytelniony odczyt kont i odmowa
  anonimowego odczytu. To ograniczona próba, a nie dowód pełnej zgodności
  rollbacku z prawdziwymi danymi lub wszystkimi zadaniami workera.

Sprawdzenie prawdziwego stanu, próba na zatwierdzonym snapshotcie, zgodność
rollbacku z rzeczywistymi danymi i schematem, pełna lista wejść oraz ich zgody
pozostają odrębnymi bramkami produkcyjnymi. W próbie HTTPS użyto tymczasowego
certyfikatu, a nie rzeczywistej konfiguracji npmplus.

---
description: Zaktualizuj Kanban, dziennik decyzji i wersjonowane dokumenty projektu
---

Użyj finanse-knowledge. Przy wznowieniu sprawdź dotychczasowe wpisy i identyfikator zdarzenia.

Zaktualizuj dokumentację projektu po zakończonej sesji. Przeczytaj najpierw
aktualne wersje plików, żeby zachować konwencję i nie nadpisać historii.

Po uruchomieniu Trilium stosuj [procedurę bazy wiedzy](../../docs/operations/knowledge.md).
Przez MCP zaktualizuj kartę Kanban, dopisz wynik kontroli i następny krok.
Przy zmianie decyzji lub wydaniu uzupełnij właściwą notatkę. Potwierdź
zapis odczytem. Jeśli MCP jest niedostępne, zgłoś zaległy wpis.

W Git zachowaj historię plików. Aktualizuj je w zakresie zmiany.

1. `docs/CHANGELOG.md` — dodaj wpis w formacie [wersja] — data z sekcjami
   Added / Changed / Fixed (Keep a Changelog, Semantic Versioning).
2. `docs/TASKS.md` — zaktualizuj statusy zadań ([] pending, [~] in progress,
   [x] done, [-] cancelled). Nowe zadania dodaj do właściwej iteracji.
3. `docs/JOURNAL.md` — dopisz wpis sesji na górze: cel, co zrobiono,
   decyzje techniczne, znane problemy, następna sesja.

Po aktualizacji pokaż użytkownikowi podsumowanie zmian w dokumentacji.

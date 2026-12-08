# ADR-007 — Aktualizacje projektów z szablonu przez Copier

- **Status:** accepted
- **Data:** 2026-12-08
- **Decyzja:** właściciel („Copier, v0.1.29 czeka”, sesja jarvis 8.12.2026), wykonanie jarvis (D-027)
- **Zastępuje:** ADR-006 w części „jak plik trafia do projektu” (lista plików i start sesji zostają)
- **Issue:** tai#302

> Po ludzku: projekt brał poprawki z szablonu własnym skryptem, który kopiował pliki w całości.
> Każdy dopisek projektu trzeba było przyjmować ręcznie z powodem, a aktualizacja bywała „dwa
> razy z rzędu”. Od teraz robi to Copier: nakłada tylko to, co w szablonie się zmieniło, a dopiski
> projektu zostają. Przy konflikcie w pliku pojawiają się znaczniki do rozstrzygnięcia, nic nie
> ginie po cichu. Tak samo działa już szablon grupavist (site-template, jego ADR-002 z 4.12.2026).

## Kontekst

`scripts/update-from-template.py` (ADR-006) porównuje pliki projektu z wydanym `main` szablonu
i kopiuje te, których projekt nie zmienił. Plik zmieniony w projekcie zostaje i wraca w każdym
raporcie, dopóki ktoś nie przyjmie go jako celowo innego (`--accept`, `--accept-section`,
`.claude/template-accepted.json`, tai#286, tai#292). Projekt nie zapisuje, z której wersji
szablonu pochodzi, więc nie da się scalić zmian trójstronnie. Skutek: przy każdym wydaniu
ceremonia w kilkunastu projektach i ten sam spór o te same pliki.

## Decyzje

1. **Copier jako mechanizm aktualizacji** (`copier update`). Zapisuje w projekcie wersję szablonu
   (`.copier-answers.yml`, pole `_commit`) i scala trójstronnie: zmiana szablonu między wersją
   projektu a nową + dopiski projektu. Konflikt = znaczniki `<<<<<<<` w pliku.
   - odrzucone: **własny skrypt dalej** — scalanie trójstronne i zapis wersji to dokładnie to, co
     Copier robi; `--accept` był łataniem braku scalania
   - odrzucone: **actions-template-sync** (GitHub Action) — przy konflikcie wygrywa szablon
     (`-X theirs`), dopiski projektu giną; nie zapisuje wersji; zużywa minuty CI w każdym projekcie
   - odrzucone: **cruft** — wymaga układu cookiecutter (`{{cookiecutter...}}`), czyli przebudowy repo

2. **`copier.yml` to jedyna lista plików projektu.** Lista jest wprost dozwolona: `*` wyklucza
   wszystko, `!wzorzec` wpuszcza pliki szablonu (te same co w `template-files.json`) i `CLAUDE.md`
   (plik mieszany, scalany trójstronnie). Reszta repo (ADR-y tai, README, testy szablonu, skille)
   do projektu nie trafia. Zgodność obu list pilnuje `tests/test_copier_template.py`, dopóki
   `template-files.json` jest potrzebny starym projektom.

3. **Przejście istniejącego projektu bez ręcznej roboty.** Ostatnie `update-from-template.py --apply`
   z wydania, które ma `copier.yml`, zapisuje `.copier-answers.yml` z tagiem tego wydania
   (`adopt_copier`). Wydanie bez `copier.yml` niczego nie zapisuje: Copier liczyłby różnicę od wersji
   bez listy plików i mógłby skasować pliki projektu. Od zapisu skrypt tylko odsyła do `copier update`.

4. **Nowy projekt** (`new-project.py --init`) zapisuje `.copier-answers.yml` z tagiem klonu i usuwa
   `copier.yml` (szablon Copiera żyje tylko w tai).

5. **Aktualizacja zawsze na gałęzi i przez PR:**
   `git switch -c chore/template-vX.Y.Z && copier update --vcs-ref vX.Y.Z`, przegląd `git diff`,
   rozstrzygnięcie znaczników, PR.

6. **Start sesji tylko informuje.** Projekt z `.copier-answers.yml`: `git ls-remote --tags` na
   adresie szablonu, nowszy tag niż `_commit` → jedna linia z poleceniem i dopiskiem „nie aktualizuj
   bez zgody właściciela”. Bez sieci = cisza. Niczego nie zmienia.

## Konsekwencje

- `.claude/template-accepted.json`, `--accept` i `--accept-section` przestają być potrzebne po
  przejściu projektu; zostają w skrypcie, dopóki ostatni projekt nie przejdzie, potem do usunięcia.
- Aktualizacja wymaga Copiera na maszynie (`pipx install copier`) i dostępu gita do repo tai
  (prywatne: `gh auth setup-git`).
- Skille dalej synchronizuje `update-skills.py` (poza Copierem).

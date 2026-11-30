# iRacing Overlay – Relative, Standings i prognoza iRatingu

Lekki overlay w stylu RaceLab: przezroczyste okna zawsze na wierzchu, które czytają telemetrię iRacinga na żywo.

## Co pokazuje

**Relative** – 3 auta przed tobą i 3 za tobą (liczbę zmienisz w panelu):
- pozycja w klasie z paskiem koloru klasy, numer auta, kierowca
- licencja (kolorowy badge, np. `A 3.4`), iRating (`2.4k`)
- **ΔiR** – ile iRatingu zyska/straci ten kierowca, jeśli wyścig skończy się teraz
- luka w sekundach (`-` przed tobą, `+` za tobą)
- kolory: **czerwonawy** = auto okrążenie przed tobą (przepuść), **niebieski** = auto, które dublujesz, `PIT` = w alei serwisowej
- stopka: SOF, okrążenia/czas do końca, temperatura toru, twoja prognoza iR

**Standings** – tabela z podziałem na klasy (twoja klasa pierwsza):
- pozycja, ▲/▼ zyskane/stracone pozycje od startu, nr, kierowca, licencja, iR, **ΔiR**
- ostatnie i najlepsze okrążenie (najszybsze w klasie na fioletowo), strata do lidera (`+1L` = okrążenie)
- nagłówek klasy z SOF i liczbą aut
- przy długiej stawce: czołówka + okno wokół ciebie (jak w RaceLab)
- stopka: `PROGNOZA iR 2150 → 2187`

**Inputs** – gaz (zielony), hamulec (czerwony), sprzęgło (niebieskie): wykres z ostatnich ~5 s, słupki w %,
kierownica obracająca się z kątem skrętu w stopniach (L/P), bieg i prędkość.

**Radar** – twoje auto na środku; auta z przodu/tyłu w odległości do 16 m, auta obok (wg spottera iRacinga)
na lewym/prawym pasie. Auto bliżej niż 8 m albo obok ciebie świeci na **żółto**, a przy boku pojawia się żółty pasek.
Domyślnie radar pokazuje się tylko, gdy ktoś jest blisko.

**Zegar** – aktualna godzina, dzień i czas do końca sesji.

**Ostatnie wyścigi i licencje** – zakładka w panelu. Wyścig zapisuje się sam (do `history.json`), gdy dojedziesz
do mety z włączoną aplikacją: tor, auto, SOF, miejsce, twój najlepszy czas i najlepszy w sesji, incydenty, zmiana iR.
Pasek licencji uzupełnia się po wejściu do sesji danej kategorii (iRacing podaje w sesji tylko bieżącą licencję).

Overlaye są rysowane z wygładzaniem (Pillow) i wyświetlane z przezroczystością per piksel, Inputs i Radar do 60 kl./s.

## Plik .exe bez instalowania Pythona (GitHub buduje go za ciebie)

1. Załóż darmowe konto na github.com i utwórz nowe repozytorium (**New repository**, np. `iracing-overlay`).
2. Kliknij **„uploading an existing file”** i przeciągnij **zawartość** tego folderu (razem z folderem `.github`).
   Jeśli przeglądarka pominie ukryty folder `.github`: w repo kliknij **Add file → Create new file**, wpisz nazwę
   `.github/workflows/build.yml` i wklej zawartość tego pliku.
3. Wejdź w zakładkę **Actions**. Budowanie rusza samo (albo kliknij **Build EXE → Run workflow**) i trwa ok. 2 minut.
4. Otwórz zakończone zadanie i na dole, w sekcji **Artifacts**, pobierz **iRacingOverlay** (zip z `iRacingOverlay.exe`).

Plik .exe zapisuje `config.json` obok siebie, więc trzymaj go w osobnym folderze.
Windows SmartScreen może ostrzec o nieznanym wydawcy: kliknij **Więcej informacji → Uruchom mimo to**.
Tryb demo włączasz w panelu checkboxem.

Masz Pythona? `build_exe.bat` zbuduje ten sam plik lokalnie w `dist\`.

## Uruchamianie ze źródeł (Python)

1. Zainstaluj Pythona 3.10+ z python.org (zaznacz **„Add Python to PATH”**; tkinter jest w zestawie).
2. Rozpakuj folder gdziekolwiek.
3. Kliknij **`start.bat`** – zainstaluje `pyirsdk` i uruchomi aplikację.
   Albo ręcznie: `pip install -r requirements.txt` i `python main.py`.

**`demo.bat`** uruchamia symulowany wyścig multiclass – ustaw sobie okna bez odpalania iRacinga.

## Ważne: tryb ekranu w iRacingu

Overlaye nie są widoczne w trybie **pełnoekranowym (exclusive fullscreen)**.
W iRacingu ustaw **Windowed / Borderless** (w grze: Options → Graphics, albo `app.ini` → `[Graphics] fullScreen=0`, `borderless=1`).

## OBS (stream / nagrywanie)

W panelu: zakładka **OBS / Stream**. W OBS dodaj **Źródło → + → Przeglądarka** i wklej adres:
- `http://localhost:8186/stream` – wszystkie overlaye w jednym źródle, w tych miejscach co na ekranie
  (ustaw szerokość/wysokość źródła na rozdzielczość ekranu),
- `http://localhost:8186/overlay/standings` (oraz `relative`, `inputs`, `radar`, `clock`) – pojedynczy overlay.

Tło jest przezroczyste. Overlaye trafiają do OBS także po „Ukryj”, więc możesz streamować z czystym ekranem.
Opcja „Dostęp z sieci lokalnej” pozwala użyć adresu z drugiego komputera (zamiast `localhost` wpisz IP tego PC).

## Start Layouts

Jak w RaceLab: po uruchomieniu aplikacji kliknij **▶ Start Layouts** na dolnym pasku panelu, a overlaye pojawią się nad iRacingiem.
**■ Stop Layouts** je wyłącza. Kłódki 🔒 / 🔓 obok blokują i odblokowują przesuwanie.

Jeśli overlay pokaże komunikat „Błąd: …” albo coś się nie wyświetla, szczegóły są w pliku `iRacingOverlay.log` obok .exe.

## Ustawianie pozycji i rozmiaru (jak w RaceLab / iOverlay)

1. Naciśnij **Ctrl+Shift+L** (działa także w grze) albo kliknij w panelu **„Ustaw pozycje i rozmiar overlayów”**.
2. Overlaye dostają niebieską ramkę. Bez iRacinga pokazują dane demo, żeby było widać ich pełny rozmiar.
3. **Przeciągnij** overlay myszką. Przyciąga się do krawędzi ekranu i do innych overlayów.
4. **Rozmiar:** przeciągnij niebieski róg w prawym dolnym rogu albo użyj **kółka myszy** nad overlayem (albo suwaka w panelu).
5. Naciśnij ponownie **Ctrl+Shift+L**, żeby zablokować. Kliknięcia znowu przechodzą do gry.

**Ctrl+Shift+H** ukrywa i pokazuje wszystkie overlaye. **Resetuj pozycje** przywraca domyślne miejsca, gdy overlay zgubi się poza ekranem.
Pozycje i rozmiary zapisują się od razu do `config.json`.

## Panel sterowania

- włącz/wyłącz Relative i Standings, „tylko moja klasa”
- rozmiar każdego overlaya osobno, przezroczystość, liczba wierszy

Ustawienia, pozycje overlayów i historia wyścigów są w `%APPDATA%\iRacingOverlay` – wspólne dla każdej wersji .exe.

## Jak liczony jest iRating

iRacing nie publikuje oficjalnego wzoru. Aplikacja używa wzoru społeczności (tego samego co RaceLab i inne overlaye):
dla każdej pary kierowców w klasie liczone jest prawdopodobieństwo wygranej z rozkładu opartego na `1600/ln 2`,
suma daje „oczekiwany wynik”, a zmiana to `(liczba pokonanych − oczekiwane − poprawka) × 200 / liczba startujących`.
Liczone osobno dla każdej klasy, na podstawie bieżących pozycji. Wynik zwykle mieści się w kilku punktach od rzeczywistego;
prognoza ma sens tylko w wyścigu (w treningu i kwalifikacjach kolumna jest pusta).

## Pliki

| plik | co robi |
|---|---|
| `main.py` | panel sterowania, pętla odświeżania, config |
| `telemetry.py` | odczyt z iRacinga (pyirsdk), tryb demo, obliczenia relative |
| `overlays.py` | rysowanie okien Relative i Standings |
| `irating.py` | prognoza iRatingu i SOF |

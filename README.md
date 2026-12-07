# Quiet Hours Studio

Narzędzie, które samo produkuje filmy „sleep stories” (spokojne historie do zasypiania dla dorosłych, po angielsku) na YouTube. Ty tylko przeglądasz gotowe filmy w panelu www i wrzucasz zatwierdzone do YouTube Studio: około 15 minut tygodniowo.

![Przykładowa miniatura](docs/przyklad-miniatura.jpg)

Przykładowy krótki film demo (1:48, z historii testowej): [docs/przyklad-demo.mp4](docs/przyklad-demo.mp4). Prawdziwe filmy mają około 25 minut i 10 scen.

Model głosu Kokoro (~340 MB) nie jest w repozytorium, bo GitHub nie przyjmuje plików powyżej 100 MB. Pobiera go `setup.ps1`.

## Jak to działa

```
Claude pisze historię ──► Kokoro czyta ją na głos ──► program rysuje ilustracje i miniaturę
        (płatne, ~1 zł)        (darmowe, lokalnie)            (darmowe, lokalnie)
                                        │
                                        ▼
            tło dźwiękowe (deszcz/fale/pad) + montaż ffmpeg ──► film 1080p ~25 min
                                        │
                                        ▼
               panel www: oglądasz → Zatwierdź / Odrzuć → pobierasz → YouTube Studio
```

- **Historia:** Claude (model `claude-opus-5-5`) pisze oryginalną, spokojną historię, tytuł, opis, tagi, tekst na miniaturę i dobiera wygląd każdej sceny. Pamięta tytuły poprzednich filmów, żeby się nie powtarzać.
- **Głos:** [Kokoro](https://github.com/thewh1teagle/kokoro-onnx) działa na procesorze serwera, bez opłat. Licencja Apache 2.0 pozwala na użytek komercyjny. Domyślny głos: męski brytyjski `bm_george`.
- **Obraz:** nocne krajobrazy (góry, las, jezioro, morze, wioska, śnieg, łąka) rysowane przez sam program. Nie są to zdjęcia stockowe ani obrazy z generatora AI, więc nie ma z nimi problemów prawnych, a kanał ma jeden rozpoznawalny styl.
- **Dźwięk:** generowany deszcz, fale albo miękki akord. Możesz też podać folder z własną muzyką.
- **Harmonogram:** narzędzie samo pilnuje, żeby czekało kilka filmów (domyślnie 5), ale robi maksymalnie 2 nowe dziennie. Ten limit chroni przed kosztami, gdyby coś się psuło.

## Wymagania

- Windows 10/11 lub Windows Server, najlepiej 4+ rdzenie CPU i 8 GB RAM (karta graficzna niepotrzebna).
- Python 3.11 lub nowszy: <https://www.python.org/downloads/> (przy instalacji zaznacz **Add python.exe to PATH**).
- Około 1 GB na narzędzie i model głosu oraz około 80 MB na każdy 25-minutowy film.
- Konto z kluczem API Claude: <https://platform.claude.com> → Settings → API keys. Doładuj kilka dolarów: jedna historia to około $0.20-0.30.

## Instalacja

1. Skopiuj folder narzędzia na serwer, **w krótką ścieżkę**, np. `C:\QuietHours` (Windows ma limit 260 znaków na ścieżkę).
2. Otwórz PowerShell w tym folderze i uruchom:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\setup.ps1
   ```

   Skrypt tworzy środowisko Pythona, instaluje pakiety, pobiera model głosu (~350 MB) i tworzy plik `.env`.
3. Otwórz plik `.env` w Notatniku i uzupełnij:
   - `ANTHROPIC_API_KEY`: twój klucz Claude,
   - `PANEL_PASSWORD`: hasło do panelu,
   - `PANEL_HOST`: `127.0.0.1` (panel tylko z samego serwera, np. przez RDP) albo `0.0.0.0` (panel z sieci).
4. Test bez kosztów: krótki film demo z przykładową historią, bez Claude.

   ```powershell
   .\.venv\Scripts\python.exe -m app generate --demo
   ```

   Gotowy film znajdziesz w `data\videos\00001\`.
5. Uruchom panel: `.\start.ps1` i otwórz <http://127.0.0.1:8080>.
6. Żeby narzędzie działało stale i startowało razem z Windows, uruchom PowerShell **jako administrator**:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install-autostart.ps1
   ```

## Codzienna obsługa

1. Otwórz panel. Sekcja **Do przeglądu** pokazuje gotowe filmy.
2. Obejrzyj początek i przewiń kilka miejsc. Jeśli coś ci się nie podoba, popraw tytuł lub opis albo kliknij **Odrzuć** (narzędzie zrobi w to miejsce nowy).
3. **Zatwierdź**: film dostaje proponowaną datę publikacji (domyślnie codziennie o 21:00).
4. W sekcji **Zatwierdzone** kliknij film, pobierz mp4 i miniaturę, a tytuł, opis i tagi skopiuj przyciskami **Kopiuj**.
5. W YouTube Studio: Utwórz → Prześlij film → wklej dane → „Nie, to nie są treści dla dzieci” → **Zaplanuj** na podaną datę.
6. W panelu kliknij **Oznacz jako opublikowany** (możesz wkleić link). Zwalnia to miejsce w kolejce na nowy film.

Najwygodniej raz w tygodniu zatwierdzić i zaplanować 7 filmów naraz. Ustaw wtedy w `channel.toml`: `buffer = 9`, `max_per_day = 3`.

Pole **Temat** w panelu pozwala zamówić konkretną historię („a night train through snowy mountains”). Bez tematu Claude wybiera sam.

## Ustawienia (`channel.toml`)

Najważniejsze opcje (opisy są w pliku):

| Sekcja | Opcja | Co zmienia |
|---|---|---|
| `[channel]` | `name`, `style_notes`, `description_footer` | nazwa kanału, styl historii, stopka opisu |
| `[story]` | `target_minutes`, `scenes`, `effort` | długość filmu, liczba obrazów, staranność (i koszt) Claude |
| `[voice]` | `voice`, `speed`, pauzy | głos i tempo lektora |
| `[ambience]` | `type`, `volume_db`, `music_dir` | tło: `rain` / `waves` / `pad` / `none`, głośność, własna muzyka |
| `[schedule]` | `buffer`, `max_per_day`, `publish_time` | ile filmów ma czekać, limit dzienny, godzina publikacji |

Po zmianie ustawień zrestartuj narzędzie (`Ctrl+C` i `.\start.ps1`, albo `Stop-ScheduledTask QuietHoursStudio; Start-ScheduledTask QuietHoursStudio`).

Jeśli wynikowe filmy są krótsze lub dłuższe niż `target_minutes`, popraw `words_per_minute` (więcej słów na minutę = dłuższe teksty).

## Czas i koszty

- Claude: około $0.20-0.30 za historię (~1 zł). Koszt każdego filmu i suma z bieżącego miesiąca są widoczne w panelu.
- Głos, grafika, dźwięk i montaż: 0 zł, liczy je procesor serwera.
- Na testowym laptopie (Intel i5 mobilny) 25-minutowy film powstaje w około 20-30 minut: czytanie przez Kokoro trwa ~15-20 min, montaż ~5 min. Serwer z mocniejszym procesorem zrobi to szybciej. Podczas montażu ffmpeg zajmuje około 1 GB RAM. Gotowy film ma około 80 MB. Szybszy, nieco mniej dokładny model głosu: pobierz `kokoro-v1.0.int8.onnx` z tej samej strony i ustaw go w `[voice] model_file`.

## Dostęp do panelu z zewnątrz

Panel ma logowanie hasłem, ale działa po zwykłym HTTP (bez szyfrowania). Bezpieczne opcje:
- zostaw `PANEL_HOST=127.0.0.1` i łącz się z serwerem przez RDP,
- albo użyj VPN (np. Tailscale) i ustaw `PANEL_HOST=0.0.0.0`, z portem otwartym tylko w VPN.

Nie wystawiaj portu panelu bezpośrednio do internetu.

## Automatyczny upload przez API YouTube (opcjonalnie, później)

Domyślnie wyłączony. Google blokuje filmy wrzucane przez API jako **prywatne**, dopóki projekt nie przejdzie audytu. Gdy będziesz gotowy:
1. Google Cloud Console → nowy projekt → włącz „YouTube Data API v3” → utwórz dane logowania OAuth „Aplikacja komputerowa” → pobierz JSON jako `secrets\client_secret.json`.
2. `.\.venv\Scripts\python.exe -m pip install -r requirements-youtube.txt`
3. `.\.venv\Scripts\python.exe -m app youtube-auth` (jednorazowe logowanie w przeglądarce na serwerze).
4. Złóż wniosek o audyt API (YouTube API Services - Audit and Quota Extension Form).
5. Po akceptacji ustaw `[youtube] upload_enabled = true`. Zatwierdzone filmy będą wtedy wysyłane i planowane automatycznie.

Ta część nie była testowana z prawdziwym kontem YouTube. Przy pierwszym uruchomieniu sprawdź pierwszy wysłany film.

## Zasady YouTube: przeczytaj

- YouTube nie monetyzuje treści „masowo produkowanych i powtarzalnych”. Twoje przeglądanie, poprawki i odrzucanie słabszych filmów to realny wkład człowieka, więc nie pomijaj go. Od czasu do czasu dopisz własne pomysły na tematy.
- Opis każdego filmu informuje, że historia powstała z pomocą AI i jest czytana syntetycznym głosem (stopka w `channel.toml`). W YouTube Studio pytanie o treści zmienione lub syntetyczne dotyczy realistycznych treści. Sprawdź aktualne zasady i odpowiadaj zgodnie z prawdą.
- Filmy oznaczaj jako „nie dla dzieci”: są dla dorosłych.

## Rozwiązywanie problemów

- **Log:** `data\studio.log`. Błędy widać też w panelu (sekcja „Odrzucone i błędy”, przycisk „Spróbuj ponownie”).
- **„Brak klucza Claude”:** uzupełnij `ANTHROPIC_API_KEY` w `.env` i zrestartuj.
- **„Brak plików modelu Kokoro”:** uruchom ponownie `setup.ps1`.
- **Błędy ścieżek / „za długa nazwa”:** przenieś narzędzie do krótszej ścieżki, np. `C:\QuietHours`, i uruchom `setup.ps1` jeszcze raz.
- **Podgląd wyglądu grafik:** `.\.venv\Scripts\python.exe -m app preview` zapisze przykładowe obrazy do `data\preview`.
- **Miejsce na dysku:** po opublikowaniu możesz usuwać stare filmy przyciskiem **Usuń** w panelu (kasuje pliki z serwera, nie z YouTube).

## Pliki

```
app/            kod (story.py - Claude, tts.py - głos, visuals.py - grafika, audio.py - tło,
                video.py - montaż, pipeline.py - całość, worker.py - harmonogram, web.py - panel)
channel.toml    ustawienia kanału i produkcji
.env            klucz API i hasło panelu (nie udostępniaj)
data/           baza, gotowe filmy, log
models/         model głosu Kokoro
```

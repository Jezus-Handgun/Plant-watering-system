# Automatyczny system nawadniania roślin z aplikacją webową oparty na Raspberry Pi

Repozytorium zawiera oprogramowanie do projektu dyplomowego (praca inżynierska).

| | |
|---|---|
| Uczelnia | Uniwersytet WSB Merito w Poznaniu, Wydział Zamiejscowy w Chorzowie |
| Kierunek | Informatyka |
| Specjalność | Programowanie |
| Autorzy | Jakub Bunar, Sebastian Goździński |
| Kierownik naukowy | dr n. fiz. Adam Kachel |
| Rok | 2027 |

## Opis systemu

System działa na Raspberry Pi 4. Co minutę sprawdza, czy gleba jest sucha. Jeśli tak, włącza
pompkę na ustawiony czas (domyślnie 1 s), o ile minął minimalny odstęp od ostatniego podlania
i nie wyczerpano limitu tygodniowego. Aplikacja webowa pokazuje aktualny stan
gleby, historię pomiarów i podlań z ostatnich 7 dni. Z panelu można też podlać roślinę ręcznie,
zatrzymać pompkę i zmienić ustawienia automatu.

Sonda daje tylko dwa stany: SUCHO albo MOKRO. Próg ustawia się potencjometrem na module
komparatora. Odczyt blisko progu potrafi skakać, dlatego program robi kilka odczytów pod rząd
i wybiera wynik większościowy.

## Sprzęt

| Element | Model | Rola |
|---|---|---|
| Komputer | Raspberry Pi 4 Model B, 2 GB RAM | sterowanie, serwer WWW, baza danych |
| Sonda wilgotności | HW-080 (rezystancyjna) | elektrody w glebie |
| Moduł komparatora | HW-103 (LM393) | zamienia sygnał sondy na stan cyfrowy SUCHO/MOKRO |
| Przekaźnik | HW-307 (1 kanał, cewka 5 V) | włącza i wyłącza zasilanie pompki |
| Dioda LED | czerwona 5 mm | dopasowanie poziomu 3,3 V do wejścia przekaźnika, wskaźnik pracy pompki |
| Pompka | mini pompa zanurzeniowa 5 V z wtykiem USB-A | podlewanie, ok. 28 ml/s |
| Gniazdo USB-A | HW-766 | gniazdo dla wtyku pompki, zasilane przez przekaźnik |

## Połączenia

Numery pinów to numery **fizyczne** na złączu 40-pin Raspberry Pi.

| Skąd | Dokąd | Uwagi |
|---|---|---|
| HW-103 VCC | pin 1 (3,3 V) | sonda tylko z 3,3 V, z 5 V uszkodziłaby wejście GPIO |
| HW-103 GND | pin 6 (GND) | |
| HW-103 DO | pin 11 (GPIO17) | 0 = mokro, 1 = sucho |
| HW-307 VCC | pin 2 (5 V) | |
| HW-307 GND | pin 14 (GND) | |
| HW-307 IN | pin 13 (GPIO27) przez diodę LED | katoda (krótka nóżka) do GPIO, anoda do IN |
| HW-307 COM | pin 4 (5 V) | zasilanie pompki |
| HW-307 NO | HW-766 VBUS | styk NC zostaje wolny |
| HW-766 GND | pin 9 (GND) | |

Przekaźnik HW-307 jest sterowany stanem niskim. Bez diody stan wysoki 3,3 V z GPIO nie
wyłączał przekaźnika. Dioda LED ma spadek napięcia ok. 1,8 V, więc działa jak próg:

- GPIO w stanie niskim: przekaźnik włączony, pompka pracuje, LED świeci,
- GPIO w stanie wysokim albo pin nieustawiony (np. przy starcie Pi): przekaźnik wyłączony.

W kodzie przekaźnik jest ustawiony tak:

```python
OutputDevice(27, active_high=False, initial_value=False)
```

Okablowanie należy zmieniać tylko przy wyłączonym Pi i odłączonym zasilaniu.

## Oprogramowanie

| Warstwa | Technologia |
|---|---|
| Język | Python 3.13 |
| Backend | Flask, serwer waitress |
| Baza danych | SQLite |
| Sterowanie GPIO | gpiozero (+ lgpio) |
| Frontend | HTML, CSS i czysty JavaScript (wykres w SVG, bez zasobów z internetu) |
| Zależności i uruchamianie | uv |
| Linter i formatowanie | Ruff |
| Testy | pytest |

Aplikacja działa w jednym procesie. Serwer WWW obsługuje panel i API, a automat podlewania
działa w osobnym wątku tej samej aplikacji. Dzięki temu tylko jeden program korzysta z pinów GPIO.

## Struktura katalogów

```
app/            aplikacja Flask
  __init__.py   create_app(): składa sprzęt, bazę, automat i endpointy
  api.py        endpointy /api/...
  controller.py automat podlewania (decyzja: podlać czy nie) i sterownik sprzętu
  db.py         baza SQLite: schemat, migracje, zapytania
  templates/    strona panelu
  static/       CSS i JavaScript panelu
hardware/       obsługa sprzętu, niezależna od Flaska
  sensor.py     sonda (GPIO17, odczyt większościowy)
  pump.py       pompka przez przekaźnik (GPIO27, limit czasu)
  fake.py       tryb symulacji: atrapy pinów do testów i pracy bez Pi
scripts/        skrypty: test sondy, kalibracja pompki, raport
tests/          testy pytest na atrapach, bez sprzętu
systemd/        plik usługi uruchamiającej aplikację przy starcie Pi
docs/           wyniki testów sprzętu i kalibracji pompki
run.py          start aplikacji
```

## Instalacja

Potrzebny jest [uv](https://docs.astral.sh/uv/). Na Raspberry Pi przed instalacją zależności
trzeba doinstalować pakiety do zbudowania biblioteki `lgpio`:

```bash
sudo apt-get install swig liblgpio-dev
```

Po rozpakowaniu archiwum instalację zależności uruchamia się w katalogu projektu:

```bash
uv sync
```

## Uruchomienie

### Na komputerze, bez Raspberry Pi

Tryb symulacji zastępuje piny GPIO atrapami. Pompka i sonda są wtedy udawane.
Sonda pokazuje stale MOKRO, więc automat nie podlewa. Podlewanie ręczne z panelu działa.

Windows (PowerShell):

```powershell
$env:HARDWARE_MODE="simulation"; uv run python run.py
```

Linux:

```bash
HARDWARE_MODE=simulation uv run python run.py
```

Panel: `http://localhost:5000`.

### Na Raspberry Pi

```bash
uv run python run.py
```

Panel: `http://raspi.local:5000` (z innego komputera w tej samej sieci).

Dane zapisują się w `instance/podlewanie.db`, a log automatu w `automat.log`.

### Usługa systemd

Aby aplikacja uruchamiała się razem z Pi, instaluje się ją jako usługę `podlewanie`
(jednorazowo, z katalogu projektu).
Plik usługi zakłada użytkownika `raspi` i katalog `/home/raspi/plant-watering-system`.
Przy innych nazwach trzeba go poprawić.

```bash
sudo cp systemd/podlewanie.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now podlewanie.service
```

Przydatne polecenia:

| Cel | Polecenie |
|---|---|
| Stan usługi | `systemctl status podlewanie --no-pager` |
| Logi na żywo | `journalctl -u podlewanie -f` |
| Zatrzymanie | `sudo systemctl stop podlewanie` |
| Start | `sudo systemctl start podlewanie` |

Usługa uruchamia Pythona z `.venv` projektu (`.venv/bin/python run.py`), a nie przez `uv run`.
Dzięki temu start nie potrzebuje internetu. Po awarii usługa uruchamia się ponownie po 10 s.

## API

| Metoda | Adres | Co robi |
|---|---|---|
| GET | `/api/status` | aktualny stan: gleba, pompka, automat, ostatnie podlanie |
| POST | `/api/water` | ręczne podlanie, JSON `{"sekundy": 1–10}` |
| POST | `/api/stop` | natychmiastowe zatrzymanie pompki |
| GET | `/api/settings` | ustawienia automatu |
| PUT | `/api/settings` | zmiana ustawień automatu, JSON z wybranymi polami: `automat_wlaczony`, `czas_podlewania_s`, `przerwa_h`, `limit_tygodniowy` |
| GET | `/api/history/pomiary`, `/api/history/podlania` | historia pomiarów i podlań, paginacja parametrami `limit` (1–500, domyślnie 50) i `przed_id` |

## Zabezpieczenia

- jedno podlewanie trwa najwyżej 10 s, pompka jest wyłączana w bloku `finally`, także przy błędzie,
- minimalny odstęp między podlaniami (domyślnie 12 h, w panelu 12–72 h) chroni przed zalaniem rośliny,
  gdy woda nie dojdzie do sondy albo sonda błędnie pokazuje SUCHO: automat podlewa najwyżej raz na ten odstęp,
- automat może podlać najwyżej określoną liczbę razy w tygodniu (domyślnie 7, w panelu 1–14),
  licznik jest w bazie, więc restart go nie zeruje,
- po starcie aplikacji automat najpierw odczekuje minimalny odstęp, więc częste restarty nie powodują
  wielokrotnego podlewania,
- odłączenie przewodu DO sondy daje odczyt MOKRO, więc nie powoduje podlewania,
- gdy sonda stale pokazuje SUCHO (np. po wyjęciu z gleby), liczbę podlań ograniczają tylko
  minimalny odstęp i limit tygodniowy,
- przy starcie Pi i po zamknięciu programu przekaźnik jest wyłączony (pompka nie rusza sama).

Panel nie ma logowania. Każdy w tej samej sieci może podlać roślinę lub zmienić ustawienia,
dlatego system powinien działać tylko w zaufanej sieci lokalnej.

## Testy

Testy działają na atrapach pinów, więc nie potrzebują Raspberry Pi:

```bash
uv run pytest
```

Linter i formatowanie:

```bash
uv run ruff check .
uv run ruff format .
```

## Skrypty na Raspberry Pi

Skrypty uruchamia się jako moduły (`-m`), z katalogu projektu. Usługa `podlewanie` trzyma piny GPIO,
więc przed skryptami sprzętowymi trzeba ją zatrzymać (`sudo systemctl stop podlewanie`),
a potem uruchomić z powrotem (`sudo systemctl start podlewanie`).

| Skrypt | Co robi |
|---|---|
| `uv run python -m scripts.test_sondy` | co sekundę wypisuje odczyt sondy (surowy i większościowy), Ctrl+C kończy |
| `uv run python -m scripts.kalibracja_pompki 5` | włącza pompkę na podaną liczbę sekund (max 10), ilość wody mierzy się wagą lub miarką |
| `uv run python -m scripts.raport` | raport z bazy: podsumowanie każdego dnia i lista podlań w formacie Markdown |

Przed kalibracją skrypt pyta, czy pompka jest w wodzie, a wąż skierowany do naczynia.
Pompka pracująca na sucho przegrzewa się.

Raport otwiera bazę tylko do odczytu, więc można go zrobić przy działającej usłudze.
Domyślnie czyta `instance/podlewanie.db`, inną bazę podaje się jako argument.

## Dokumentacja

- [docs/testy.md](docs/testy.md): wyniki testów sprzętu i kalibracji pompki.

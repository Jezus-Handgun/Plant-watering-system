# Automatyczny system podlewania roślin

Praca inżynierska. Raspberry Pi 4 co minutę odczytuje wilgotność gleby i gdy gleba jest sucha,
włącza na kilka sekund pompkę. Panel w przeglądarce pokazuje stan gleby, historię z ostatnich
7 dni i pozwala podlać roślinę ręcznie.

## Sprzęt

| Element | Model | Połączenie |
|---|---|---|
| Sonda wilgotności + komparator | HW-080 + HW-103 (wyjście cyfrowe: sucho/mokro) | GPIO17 |
| Przekaźnik | HW-307, sterowany stanem niskim przez diodę LED | GPIO27 |
| Pompka | mini pompa 5 V (~28 ml/s) przez gniazdo USB-A HW-766 | styk NO przekaźnika |

## Oprogramowanie

Python 3.13, Flask + waitress, SQLite, gpiozero. Zależności i uruchamianie: [uv](https://docs.astral.sh/uv/).

```
app/        aplikacja Flask: API (/api/...), automat podlewania, baza, panel
hardware/   sonda i pompka (gpiozero), tryb symulacji bez Raspberry Pi
scripts/    skrypty na Pi: test sondy, kalibracja pompki, raport z testów
tests/      testy (pytest) na atrapach pinów — bez sprzętu
systemd/    usługa uruchamiająca aplikację przy starcie Pi
docs/       decyzje projektowe, wyniki testów, instrukcja na obronę
```

## Uruchomienie

Na komputerze, bez Raspberry Pi (symulacja sprzętu), panel pod `http://localhost:5000`:

```powershell
uv sync
$env:HARDWARE_MODE="simulation"; uv run python run.py
```

Na Raspberry Pi aplikacja działa jako usługa `podlewanie` i startuje razem z systemem;
panel: `http://raspi.local:5000`. Instalacja usługi: [docs/obrona.md](docs/obrona.md).

Testy i linter:

```
uv run pytest
uv run ruff check .
```

## Zabezpieczenia automatu

- jedno podlewanie trwa maks. 10 s (pompka wyłączana w `finally`, także przy błędzie),
- po każdym podlaniu przerwa na wsiąkanie (domyślnie 24 h, zakres 12–168 h),
- limit podlań automatu na tydzień (domyślnie 7, zakres 1–14), zapisany w bazie — restart go nie zeruje,
- odłączona sonda czyta się jako MOKRO, więc awaria sondy nie powoduje podlewania.

## Dokumentacja

- [docs/decyzje.md](docs/decyzje.md) — decyzje projektowe: co wybrano, jakie były alternatywy i dlaczego,
- [docs/testy.md](docs/testy.md) — wyniki testów sprzętu i kalibracji pompki,
- [docs/obrona.md](docs/obrona.md) — uruchomienie na obronie, sieć, testy długoterminowe.

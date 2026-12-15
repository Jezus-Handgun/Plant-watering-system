"""Zasymulowane dane z ostatnich 7 dni w bazie — do zrzutów ekranu panelu.

Pomiary co minutę i podlania wynikają z prostego modelu gleby: po podlaniu (3 s, ~83 ml)
ziemia jest mokra i wysycha w około 2 dni, w dzień szybciej niż w nocy. O podlaniach decyduje
prawdziwa klasa Automat, więc minimalny odstęp między podlaniami i limit tygodniowy są
zachowane tak samo jak w działającym systemie. Wychodzą 3 podlania automatu, mniej więcej co 2 dni.

Przed pierwszym zapisem robi kopię bazy (<baza>.kopia, kolejne uruchomienia jej nie
nadpisują), potem zastępuje pomiary i podlania z ostatnich 7 dni.
Usługę trzeba na ten czas zatrzymać (na Pi, z katalogu projektu):
    sudo systemctl stop podlewanie
    ~/.local/bin/uv run python -m scripts.symulacja
    sudo systemctl start podlewanie
Powrót do prawdziwych danych (przy zatrzymanej usłudze):
    cp instance/podlewanie.db.kopia instance/podlewanie.db
"""

import math
import random
import shutil
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

from app.controller import TYDZIEN_S, Automat, Decyzja
from app.db import Baza

DOMYSLNA_BAZA = "instance/podlewanie.db"
ODSTEP_S = 60
PROG_SUCHO = 0.3  # wilgotność modelu (0–1), poniżej której sonda pokazuje SUCHO
PRZYROST_NA_S = 0.18  # ile wilgotności daje 1 s pracy pompki (~28 ml)


def wysychanie_na_h(t: float) -> float:
    # W dzień (słońce, wyższa temperatura) gleba schnie kilka razy szybciej niż w nocy.
    # Średnio ok. 0,0094/h: po podlaniu (+0,54) ziemia wysycha do progu w 2–2,5 dnia.
    czas = datetime.fromtimestamp(t)
    dzien = max(0.0, math.sin((czas.hour + czas.minute / 60 - 6) / 12 * math.pi))
    return 0.004 + 0.017 * dzien


def symuluj(koniec: float, ustawienia: dict, ziarno: int = 1) -> tuple[list, list]:
    """Zwraca (pomiary, podlania) jako krotki gotowe do INSERT."""
    los = random.Random(ziarno)
    przerwa_s = ustawienia["przerwa_h"] * 3600
    t = koniec - TYDZIEN_S - przerwa_s  # automat „wystartował” wcześniej, przerwa już minęła
    automat = Automat(przerwa_s, ustawienia["limit_tygodniowy"], lambda: t)
    t += przerwa_s
    wilgotnosc = 0.5  # ostatnie podlanie przed początkiem danych: pierwsze wypada po ~1 dniu
    pomiary, podlania = [], []

    while t < koniec:
        # Blisko progu sonda przeskakuje SUCHO/MOKRO (jak prawdziwa HW-103).
        sucho = wilgotnosc + los.uniform(-0.01, 0.01) < PROG_SUCHO
        pomiary.append((t, int(sucho)))
        decyzja = automat.decyduj(sucho) if ustawienia["automat_wlaczony"] else None
        if decyzja is Decyzja.PODLANO:
            s = ustawienia["czas_podlewania_s"]
            podlania.append((t + 0.1, "automat", s, float(s)))
            wilgotnosc = min(1.0, wilgotnosc + s * PRZYROST_NA_S)
        wilgotnosc = max(0.0, wilgotnosc - wysychanie_na_h(t) * ODSTEP_S / 3600)
        t += ODSTEP_S + los.uniform(-0.3, 0.3)
    return pomiary, podlania


def zapisz(sciezka: str, koniec: float) -> tuple[int, int]:
    baza = Baza(sciezka)  # tworzy schemat, jeśli bazy jeszcze nie ma
    pomiary, podlania = symuluj(koniec, baza.ustawienia())
    od = koniec - TYDZIEN_S
    db = sqlite3.connect(sciezka)
    with db:  # jedna transakcja: wszystko albo nic
        db.execute("DELETE FROM pomiary WHERE czas >= ?", (od,))
        db.execute("DELETE FROM podlania WHERE czas >= ?", (od,))
        db.executemany("INSERT INTO pomiary (czas, sucho) VALUES (?, ?)", pomiary)
        db.executemany(
            "INSERT INTO podlania (czas, zrodlo, sekundy, czas_pracy_s) VALUES (?, ?, ?, ?)",
            podlania,
        )
    db.close()
    return len(pomiary), len(podlania)


def main() -> None:
    sciezka = sys.argv[1] if len(sys.argv) > 1 else DOMYSLNA_BAZA
    kopia = Path(sciezka + ".kopia")
    if kopia.exists():
        # Kopia z pierwszego uruchomienia ma prawdziwe dane, więc jej nie nadpisujemy.
        print(f"Kopia bazy już jest, zostawiam ją: {kopia}")
    elif Path(sciezka).exists():
        db = sqlite3.connect(sciezka)
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")  # kopia ma zawierać wszystkie zapisy
        db.close()
        shutil.copy2(sciezka, kopia)
        print(f"Kopia bazy: {kopia}")
    n_pom, n_pod = zapisz(sciezka, time.time())
    print(f"Zapisano {n_pom} pomiarów i {n_pod} podlań z ostatnich 7 dni do {sciezka}")


if __name__ == "__main__":
    main()

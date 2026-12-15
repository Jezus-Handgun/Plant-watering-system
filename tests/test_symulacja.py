import itertools
import sqlite3

from app.controller import TYDZIEN_S
from app.db import DOMYSLNE_USTAWIENIA, Baza
from scripts.symulacja import symuluj, zapisz

KONIEC = 1_765_000_000.0
# Model gleby w symulacji jest dobrany do 3 s pompki i podlewania co ok. 2 dni (nie do domyślnych).
USTAWIENIA = DOMYSLNE_USTAWIENIA | {"czas_podlewania_s": 3, "przerwa_h": 4, "limit_tygodniowy": 3}


def test_symulacja_przestrzega_zasad_automatu():
    pomiary, podlania = symuluj(KONIEC, USTAWIENIA)

    assert KONIEC - TYDZIEN_S <= pomiary[0][0] and pomiary[-1][0] < KONIEC
    assert 10_000 < len(pomiary) < 10_200  # co minutę przez 7 dni
    assert {s for _, s in pomiary} == {0, 1}
    automat = [p[0] for p in podlania if p[1] == "automat"]
    assert len(automat) == len(podlania) == USTAWIENIA["limit_tygodniowy"]
    # Ziemia wysycha po ok. 2 dniach, więc podlania są mniej więcej co 2 dni.
    assert all(36 * 3600 < b - a < 72 * 3600 for a, b in itertools.pairwise(automat))


def test_zapis_zastepuje_tylko_ostatnie_7_dni(tmp_path):
    sciezka = str(tmp_path / "test.db")
    Baza(sciezka)
    with sqlite3.connect(sciezka) as db:
        db.executemany(
            "INSERT INTO pomiary (czas, sucho) VALUES (?, ?)",
            [(KONIEC - TYDZIEN_S - 3600, 1), (KONIEC - 60, 0)],  # stary zostaje, nowy znika
        )

    n_pom, n_pod = zapisz(sciezka, KONIEC)

    with sqlite3.connect(sciezka) as db:
        assert db.execute("SELECT COUNT(*) FROM pomiary").fetchone()[0] == n_pom + 1
        assert db.execute("SELECT COUNT(*) FROM podlania").fetchone()[0] == n_pod
        assert (
            db.execute("SELECT MIN(czas) FROM pomiary").fetchone()[0] == KONIEC - TYDZIEN_S - 3600
        )

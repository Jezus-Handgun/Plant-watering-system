import itertools
import sqlite3

from app.controller import TYDZIEN_S
from app.db import DOMYSLNE_USTAWIENIA, Baza
from scripts.symulacja import symuluj, zapisz

KONIEC = 1_765_000_000.0


def test_symulacja_przestrzega_zasad_automatu():
    pomiary, podlania = symuluj(KONIEC, DOMYSLNE_USTAWIENIA)

    assert KONIEC - TYDZIEN_S <= pomiary[0][0] and pomiary[-1][0] < KONIEC
    assert 10_000 < len(pomiary) < 10_200  # co minutę przez 7 dni
    assert {s for _, s in pomiary} == {0, 1}
    automat = [p[0] for p in podlania if p[1] == "automat"]
    assert 1 <= len(automat) <= DOMYSLNE_USTAWIENIA["limit_tygodniowy"]
    przerwa_s = DOMYSLNE_USTAWIENIA["przerwa_h"] * 3600
    czasy = sorted(p[0] for p in podlania)
    assert all(b - a >= przerwa_s for a, b in itertools.pairwise(czasy))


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

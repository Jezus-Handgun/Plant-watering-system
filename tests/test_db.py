import sqlite3

import pytest

from app.db import DOMYSLNE_USTAWIENIA, SCHEMAT_V1, WERSJA_SCHEMATU, Baza


@pytest.fixture
def sciezka(tmp_path):
    return str(tmp_path / "test.db")


def test_migracja_tworzy_schemat_i_jest_powtarzalna(sciezka):
    Baza(sciezka)
    Baza(sciezka)  # drugi start nie może próbować tworzyć tabel ponownie
    with sqlite3.connect(sciezka) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == WERSJA_SCHEMATU


def test_migracja_v2_usuwa_stare_ustawienia(sciezka):
    """Baza jak na Pi przed 2026-12-05: stare klucze znikają, pozostałe ustawienia zostają."""
    with sqlite3.connect(sciezka) as db:
        db.executescript(f"{SCHEMAT_V1} PRAGMA user_version = 1;")
        db.executemany(
            "INSERT INTO ustawienia VALUES (?, ?)",
            [("limit_dobowy", "5"), ("przerwa_min", "15"), ("czas_podlewania_s", "5")],
        )
    baza = Baza(sciezka)
    with sqlite3.connect(sciezka) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 2
        klucze = {w[0] for w in db.execute("SELECT klucz FROM ustawienia")}
    assert klucze == {"czas_podlewania_s"}
    assert baza.ustawienia()["czas_podlewania_s"] == 5


def test_start_zamyka_podlanie_przerwane_zanikiem_zasilania(sciezka):
    baza = Baza(sciezka)
    baza.zakoncz_podlanie(baza.zacznij_podlanie("automat", 3), 3.0, None)
    baza.zacznij_podlanie("reczne", 5)  # prąd zniknął w trakcie: czas_pracy_s = NULL
    elementy = Baza(sciezka).historia("podlania", 10)["elementy"]  # restart aplikacji
    assert [(p["czas_pracy_s"], p["blad"]) for p in elementy] == [
        (0, "przerwane (restart)"),
        (3.0, None),  # zakończone podlanie bez zmian
    ]


def test_baza_z_nowszej_wersji_odrzucona(sciezka):
    with sqlite3.connect(sciezka) as db:
        db.execute(f"PRAGMA user_version = {WERSJA_SCHEMATU + 1}")
    with pytest.raises(RuntimeError):
        Baza(sciezka)


def test_ustawienia_domyslne_i_zapis(sciezka):
    baza = Baza(sciezka)
    assert baza.ustawienia() == DOMYSLNE_USTAWIENIA
    baza.zapisz_ustawienia({"limit_tygodniowy": 3})
    baza.zapisz_ustawienia({"limit_tygodniowy": 4, "automat_wlaczony": False})
    assert baza.ustawienia() == DOMYSLNE_USTAWIENIA | {
        "limit_tygodniowy": 4,
        "automat_wlaczony": False,
    }


def test_historia_stronicowana_od_najnowszych(sciezka):
    baza = Baza(sciezka)
    for i in range(5):
        baza.zapisz_pomiar(i % 2 == 0)
    strona1 = baza.historia("pomiary", limit=2)
    assert [w["id"] for w in strona1["elementy"]] == [5, 4]
    strona2 = baza.historia("pomiary", limit=2, przed_id=strona1["nastepna_strona_przed_id"])
    assert [w["id"] for w in strona2["elementy"]] == [3, 2]
    strona3 = baza.historia("pomiary", limit=2, przed_id=strona2["nastepna_strona_przed_id"])
    assert [w["id"] for w in strona3["elementy"]] == [1]
    assert strona3["nastepna_strona_przed_id"] is None


def test_historia_odrzuca_nieznana_tabele(sciezka):
    with pytest.raises(ValueError):
        Baza(sciezka).historia("ustawienia; DROP TABLE pomiary", 10)

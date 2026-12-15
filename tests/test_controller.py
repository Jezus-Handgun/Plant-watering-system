"""Automat: czysta logika z fałszywym zegarem. Sterownik: atrapa pinów + baza tymczasowa."""

import pytest

from app.controller import TYDZIEN_S, Automat, Decyzja, Sterownik
from app.db import Baza
from hardware.fake import ustaw_sonde
from hardware.pump import Pompka
from hardware.sensor import Sonda

PRZERWA = 4 * 3600  # przerwa w testach samego Automatu
PRZERWA_STEROWNIKA = 24 * 3600  # domyślna przerwa Sterownika (przerwa_h = 24)


class Zegar:
    def __init__(self, t=0.0):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def zegar():
    return Zegar()


@pytest.fixture
def automat(zegar):
    return Automat(przerwa_s=PRZERWA, limit_tygodniowy=2, zegar=zegar)


# --- Automat ---


def test_mokro_nie_podlewa(automat, zegar):
    zegar.t = PRZERWA
    assert automat.decyduj(sucho=False) is Decyzja.MOKRO


def test_po_starcie_najpierw_przerwa(automat, zegar):
    zegar.t = PRZERWA - 1
    assert automat.decyduj(sucho=True) is Decyzja.PRZERWA
    zegar.t = PRZERWA
    assert automat.decyduj(sucho=True) is Decyzja.PODLANO


def test_przerwa_miedzy_podlaniami(automat, zegar):
    zegar.t = PRZERWA
    automat.decyduj(sucho=True)
    zegar.t += PRZERWA - 1
    assert automat.decyduj(sucho=True) is Decyzja.PRZERWA
    zegar.t += 1
    assert automat.decyduj(sucho=True) is Decyzja.PODLANO


def test_limit_tygodniowy_i_odnowienie_po_tygodniu(automat, zegar):
    for _ in range(2):
        zegar.t += PRZERWA
        assert automat.decyduj(sucho=True) is Decyzja.PODLANO
    zegar.t += PRZERWA
    assert automat.decyduj(sucho=True) is Decyzja.LIMIT
    zegar.t = PRZERWA + 6 * 24 * 3600  # po 6 dniach limit nadal obowiązuje (okno to tydzień)
    assert automat.decyduj(sucho=True) is Decyzja.LIMIT
    zegar.t = PRZERWA + TYDZIEN_S  # pierwsze podlanie wypada z okna 7 dni
    assert automat.decyduj(sucho=True) is Decyzja.PODLANO


def test_ile_zostalo_przerwy(automat, zegar):
    zegar.t = 100
    assert automat.przerwa_pozostalo_s() == PRZERWA - 100
    zegar.t = PRZERWA + 5
    assert automat.przerwa_pozostalo_s() == 0


def test_kiedy_odnowi_sie_limit(automat, zegar):
    assert automat.limit_odnowi_sie_za_s() is None
    for _ in range(2):  # podlania w chwilach PRZERWA i 2·PRZERWA, limit = 2
        zegar.t += PRZERWA
        automat.decyduj(sucho=True)
    assert automat.limit_odnowi_sie_za_s() == PRZERWA + TYDZIEN_S - zegar.t
    automat.limit_tygodniowy = 1  # obniżony w ustawieniach: muszą wypaść oba podlania
    assert automat.limit_odnowi_sie_za_s() == 2 * PRZERWA + TYDZIEN_S - zegar.t
    zegar.t = PRZERWA + TYDZIEN_S  # pierwsze wypada z okna 7 dni
    automat.limit_tygodniowy = 2
    assert automat.limit_odnowi_sie_za_s() is None


def test_podlanie_reczne_wymusza_przerwe_ale_nie_zuzywa_limitu(automat, zegar):
    zegar.t = 10 * PRZERWA
    automat.po_podlaniu_recznym()
    assert automat.decyduj(sucho=True) is Decyzja.PRZERWA
    zegar.t += PRZERWA
    assert automat.decyduj(sucho=True) is Decyzja.PODLANO
    assert automat.podlania_w_tygodniu() == 1


def test_podlania_z_poprzedniego_uruchomienia_licza_sie_do_limitu(zegar):
    zegar.t = TYDZIEN_S
    automat = Automat(
        PRZERWA, limit_tygodniowy=2, zegar=zegar, podlania=[TYDZIEN_S - 100, TYDZIEN_S - 50]
    )
    zegar.t += PRZERWA
    assert automat.decyduj(sucho=True) is Decyzja.LIMIT


# --- Sterownik ---


@pytest.fixture
def baza(tmp_path):
    return Baza(str(tmp_path / "test.db"))


@pytest.fixture
def sterownik(baza, zegar):
    s = Sterownik(Sonda(liczba_odczytow=1), Pompka(), baza, zegar=zegar)
    yield s
    s.zamknij()


@pytest.fixture
def bez_czekania(sterownik, monkeypatch):
    """Pompka „pracuje” bez czekania; lista zadanych czasów."""
    czasy = []
    monkeypatch.setattr(sterownik.pompka._przerwij, "wait", czasy.append)
    return czasy


def test_krok_zapisuje_pomiar(sterownik, baza):
    ustaw_sonde(sucho=False)
    assert sterownik.krok() is Decyzja.MOKRO
    assert baza.historia("pomiary", 10)["elementy"][0]["sucho"] == 0


def test_krok_podlewa_i_zapisuje_podlanie(sterownik, baza, zegar, bez_czekania):
    ustaw_sonde(sucho=True)
    zegar.t = PRZERWA_STEROWNIKA - 1  # przerwa_h = 24 h (pilnuje przeliczenia h → s)
    assert sterownik.krok() is Decyzja.PRZERWA
    zegar.t = PRZERWA_STEROWNIKA
    assert sterownik.krok() is Decyzja.PODLANO
    assert bez_czekania == [1]
    podlanie = baza.ostatnie_podlanie()
    assert podlanie["zrodlo"] == "automat" and podlanie["blad"] is None
    assert not sterownik.pompka.pracuje


def test_stop_w_trakcie_zapisu_do_bazy_nie_wlacza_pompki(
    sterownik, baza, zegar, bez_czekania, monkeypatch
):
    zacznij = baza.zacznij_podlanie

    def zacznij_i_stop(*args):
        sterownik.zatrzymaj_pompke()  # „Zatrzymaj”, zanim przekaźnik zdążył się włączyć
        return zacznij(*args)

    monkeypatch.setattr(baza, "zacznij_podlanie", zacznij_i_stop)
    ustaw_sonde(sucho=True)
    zegar.t = PRZERWA_STEROWNIKA
    assert sterownik.krok() is Decyzja.PODLANO
    assert bez_czekania == []  # pompka się nie włączyła
    assert baza.ostatnie_podlanie()["czas_pracy_s"] < 1


def test_stary_stop_nie_blokuje_kolejnego_podlewania(sterownik, zegar, bez_czekania):
    sterownik.zatrzymaj_pompke()  # „Zatrzymaj” kliknięte, gdy pompka stała
    ustaw_sonde(sucho=True)
    zegar.t = PRZERWA_STEROWNIKA
    assert sterownik.krok() is Decyzja.PODLANO
    assert bez_czekania == [1]


def test_wylaczanie_aplikacji_nie_zaczyna_podlewania(sterownik, zegar, bez_czekania):
    """SIGTERM, gdy automat już zdecydował „podlej”, ale jeszcze nie zajął pompki."""
    sterownik._koniec.set()  # pierwsze kroki zamknij()
    sterownik.zatrzymaj_pompke()
    ustaw_sonde(sucho=True)
    zegar.t = PRZERWA_STEROWNIKA
    assert sterownik.krok() is Decyzja.PODLANO
    assert bez_czekania == []


def test_automat_wylaczony_nie_podlewa(sterownik, zegar, bez_czekania):
    sterownik.zmien_ustawienia({"automat_wlaczony": False})
    ustaw_sonde(sucho=True)
    zegar.t = PRZERWA_STEROWNIKA
    assert sterownik.krok() is Decyzja.WYLACZONY
    assert bez_czekania == []


def test_awaria_pompki_zapisana_i_bez_ponawiania(sterownik, baza, zegar, monkeypatch):
    def awaria(_s):
        raise RuntimeError("awaria")

    monkeypatch.setattr(sterownik.pompka._przerwij, "wait", awaria)
    ustaw_sonde(sucho=True)
    zegar.t = PRZERWA_STEROWNIKA
    sterownik.krok()
    assert "awaria" in baza.ostatnie_podlanie()["blad"]
    assert not sterownik.pompka.pracuje
    assert sterownik.krok() is Decyzja.PRZERWA


def test_restart_nie_zeruje_limitu(baza, zegar):
    """Podlania zapisane przez poprzedni Sterownik liczą się do limitu nowego."""
    baza.zapisz_ustawienia({"limit_tygodniowy": 1})
    baza.zakoncz_podlanie(baza.zacznij_podlanie("automat", 3), 3, None)
    nowy = Sterownik(Sonda(liczba_odczytow=1), Pompka(), baza, zegar=zegar)
    try:
        ustaw_sonde(sucho=True)
        zegar.t = PRZERWA_STEROWNIKA
        assert nowy.krok() is Decyzja.LIMIT
    finally:
        nowy.zamknij()

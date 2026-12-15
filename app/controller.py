"""Logika podlewania.

- Automat  — czysta logika decyzji (sucho? przerwa? limit?), bez sprzętu i bazy.
- Sterownik — jedyny właściciel sprzętu w procesie: wątek automatu, ręczne podlewanie z API,
              blokada pompki i zapis do bazy.
"""

import logging
import threading
import time
from collections import deque
from enum import StrEnum

log = logging.getLogger("automat")

TYDZIEN_S = 7 * 24 * 60 * 60


class Decyzja(StrEnum):
    WYLACZONY = "automat wyłączony"
    MOKRO = "mokro"
    PRZERWA = "przerwa"  # sucho, ale nie minął minimalny odstęp (ochrona przed zalaniem)
    LIMIT = "limit"  # sucho, ale wyczerpany limit podlań automatu na tydzień
    PODLANO = "podlano"


class Automat:
    def __init__(self, przerwa_s: float, limit_tygodniowy: int, zegar=time.monotonic, podlania=()):
        self.przerwa_s = przerwa_s
        self.limit_tygodniowy = limit_tygodniowy
        # Zegar monotoniczny: Pi nie ma zegara RTC, czas systemowy skacze po synchronizacji NTP.
        self._zegar = zegar
        # Start liczy się jak podlanie — po restarcie (np. pętla awarii usługi) najpierw przerwa.
        self._ostatnie_podlanie = zegar()
        self._podlania = deque(sorted(podlania))  # czasy podlań automatu z ostatnich 7 dni
        # Kolejkę czyta i czyści wątek automatu oraz wątki żądań HTTP (/api/status).
        # Bez blokady dwa wątki mogłyby naraz usunąć „najstarsze” — czyli o jedno podlanie
        # za dużo, a limit tygodniowy przepuściłby dodatkowe podlanie. RLock: decyduj() woła
        # podlania_w_tygodniu() z już wziętą blokadą.
        self._blokada = threading.RLock()

    def podlania_w_tygodniu(self) -> int:
        with self._blokada:
            teraz = self._zegar()
            while self._podlania and teraz - self._podlania[0] >= TYDZIEN_S:
                self._podlania.popleft()
            return len(self._podlania)

    def decyduj(self, sucho: bool) -> Decyzja:
        """Decyzja PODLANO od razu się zapisuje (przed włączeniem pompki): nieudana próba
        też liczy się do przerwy i limitu, więc awaria nie powoduje ponawiania co krok."""
        if not sucho:
            return Decyzja.MOKRO
        with self._blokada:
            teraz = self._zegar()
            if teraz - self._ostatnie_podlanie < self.przerwa_s:
                return Decyzja.PRZERWA
            if self.podlania_w_tygodniu() >= self.limit_tygodniowy:
                return Decyzja.LIMIT
            self._ostatnie_podlanie = teraz
            self._podlania.append(teraz)
            return Decyzja.PODLANO

    def przerwa_pozostalo_s(self) -> float:
        """Ile sekund zostało do końca minimalnego odstępu między podlaniami (0 = minął)."""
        return max(0.0, self._ostatnie_podlanie + self.przerwa_s - self._zegar())

    def limit_odnowi_sie_za_s(self) -> float | None:
        """Za ile sekund limit tygodniowy pozwoli znów podlać; None = limit nie jest wyczerpany."""
        with self._blokada:
            if self.podlania_w_tygodniu() < self.limit_tygodniowy:
                return None
            # Z okna 7 dni musi wypaść tyle najstarszych podlań, żeby zostało limit − 1.
            return self._podlania[-self.limit_tygodniowy] + TYDZIEN_S - self._zegar()

    def po_podlaniu_recznym(self) -> None:
        # Ręczne podlanie nie wlicza się do limitu automatu, ale liczy się do minimalnego odstępu.
        self._ostatnie_podlanie = self._zegar()


class Sterownik:
    def __init__(self, sonda, pompka, baza, zegar=time.monotonic, zegar_scienny=time.time):
        self.sonda = sonda
        self.pompka = pompka
        self.baza = baza
        self.ustawienia = baza.ustawienia()
        self._blokada_pompki = threading.Lock()  # jedno podlewanie naraz (automat albo ręczne)
        self._koniec = threading.Event()
        self._watek = None
        self.nastepny_cykl = None  # czas ścienny następnego kroku (None = wątek nie działa)

        # Podlania automatu z ostatnich 7 dni (z bazy, więc restart nie zeruje limitu).
        # Baza ma czas ścienny, automat monotoniczny — przeliczamy przez „wiek” podlania.
        # Gdy zegar Pi po starcie jest cofnięty, wiek wychodzi zaniżony → automat ostrożniejszy.
        teraz_m, teraz_s = zegar(), zegar_scienny()
        podlania = [
            teraz_m - max(0.0, teraz_s - t)
            for t in baza.czasy_podlan_automatu(od=teraz_s - TYDZIEN_S)
        ]
        self.automat = Automat(
            self.ustawienia["przerwa_h"] * 3600,
            self.ustawienia["limit_tygodniowy"],
            zegar,
            podlania,
        )

    # --- automat ---

    def krok(self) -> Decyzja:
        """Jeden cykl: pomiar → zapis → decyzja → ewentualne podlanie."""
        sucho = self.sonda.jest_sucho()
        self.baza.zapisz_pomiar(sucho)
        if not self.ustawienia["automat_wlaczony"]:
            decyzja = Decyzja.WYLACZONY
        else:
            decyzja = self.automat.decyduj(sucho)
        log.info("Pomiar: %s, decyzja: %s", "sucho" if sucho else "mokro", decyzja)
        if decyzja is Decyzja.PODLANO:
            # Ręczne podlewanie właśnie trwa → pomijamy (i tak ustawiło przerwę automatu).
            if self._zajmij_pompke():
                self._podlewanie("automat", self.ustawienia["czas_podlewania_s"])
        return decyzja

    def start(self, odstep_s: float = 60) -> None:
        self._watek = threading.Thread(
            target=self._petla, args=(odstep_s,), name="automat", daemon=True
        )
        self._watek.start()

    def _petla(self, odstep_s: float) -> None:
        while not self._koniec.is_set():
            try:
                self.krok()
            except Exception:
                # Pompka jest już wyłączona przez finally w Pompka.podlej().
                log.exception("Błąd w kroku automatu")
            self.nastepny_cykl = time.time() + odstep_s
            self._koniec.wait(odstep_s)

    # --- podlewanie ---

    def podlej_recznie(self, sekundy: float) -> bool:
        """Startuje podlewanie w tle. False, gdy pompka już pracuje."""
        if not self._zajmij_pompke():
            return False
        self.automat.po_podlaniu_recznym()
        threading.Thread(
            target=self._podlewanie, args=("reczne", sekundy), name="podlewanie", daemon=True
        ).start()
        return True

    def _zajmij_pompke(self) -> bool:
        """Blokada pompki dla nowego podlewania. Od tej chwili „stop” przerywa to podlewanie,
        także zanim przekaźnik się włączy. False: pompka zajęta albo aplikacja się zamyka."""
        if not self._blokada_pompki.acquire(blocking=False):
            return False
        self.pompka.kasuj_stop()
        # Po kasuj_stop(): zamknij() ustawia _koniec przed zatrzymaj(), więc „stop” wysłany
        # przed kasuj_stop() jest tu widoczny jako _koniec — bez podlewania przy wyłączaniu.
        if self._koniec.is_set():
            self._blokada_pompki.release()
            return False
        return True

    def _podlewanie(self, zrodlo: str, sekundy: float) -> None:
        """Wywoływać z zajętą blokadą pompki — zwalnia ją na końcu."""
        try:
            id_ = self.baza.zacznij_podlanie(zrodlo, sekundy)
            czas_pracy, blad = 0.0, None
            try:
                czas_pracy = self.pompka.podlej(sekundy)
            except Exception as e:
                blad = repr(e)
                log.exception("Błąd podlewania (%s)", zrodlo)
            finally:
                self.baza.zakoncz_podlanie(id_, czas_pracy, blad)
            log.info("Podlanie (%s): %.2f s z %s s", zrodlo, czas_pracy, sekundy)
        finally:
            self._blokada_pompki.release()

    def zatrzymaj_pompke(self) -> None:
        self.pompka.zatrzymaj()

    # --- ustawienia i stan ---

    def zmien_ustawienia(self, zmiany: dict) -> dict:
        """`zmiany` muszą być już sprawdzone (api.py)."""
        self.baza.zapisz_ustawienia(zmiany)
        self.ustawienia = self.ustawienia | zmiany
        self.automat.przerwa_s = self.ustawienia["przerwa_h"] * 3600
        self.automat.limit_tygodniowy = self.ustawienia["limit_tygodniowy"]
        return self.ustawienia

    def status(self) -> dict:
        return {
            # Zegar Pi: bez internetu (hotspot na obronie) może być cofnięty — panel liczy
            # okno wykresu i godziny z planu automatu względem niego, a nie zegara laptopa.
            "czas_serwera": time.time(),
            # Odczyt sondy na żywo przy każdym zapytaniu (panel pyta co 2 s). Do bazy i na wykres
            # trafia tylko pomiar automatu raz na minutę (krok()) — bez ~43 tys. wierszy na dobę.
            "pomiar": {"sucho": self.sonda.jest_sucho(), "czas": time.time()},
            "pompka_pracuje": self.pompka.pracuje,
            "automat_wlaczony": self.ustawienia["automat_wlaczony"],
            "nastepny_cykl": self.nastepny_cykl,
            # Czasy względne (s): panel dodaje je do zegara Pi, więc nie zależą od zegara laptopa.
            "przerwa_pozostalo_s": self.automat.przerwa_pozostalo_s(),
            "limit_odnowi_sie_za_s": self.automat.limit_odnowi_sie_za_s(),
            "ostatnie_podlanie": self.baza.ostatnie_podlanie(),
            "podlania_automatu_7d": self.automat.podlania_w_tygodniu(),
            "limit_tygodniowy": self.ustawienia["limit_tygodniowy"],
            "czas_podlewania_s": self.ustawienia["czas_podlewania_s"],
            "przerwa_h": self.ustawienia["przerwa_h"],
        }

    def zamknij(self) -> None:
        self._koniec.set()
        self.pompka.zatrzymaj()
        if self._watek is not None:
            self._watek.join(timeout=15)
        self._blokada_pompki.acquire(timeout=15)  # poczekaj na koniec ręcznego podlewania
        self.pompka.close()
        self.sonda.close()

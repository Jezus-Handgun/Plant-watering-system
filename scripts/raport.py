"""Raport z testów długoterminowych: podsumowanie każdego dnia i lista podlań z bazy SQLite.

Drukuje dwie tabele Markdown do wklejenia w docs/testy.md. Baza otwierana tylko do odczytu,
więc raport można robić przy działającej usłudze. Uruchomienie na Pi (z katalogu projektu):
    ~/.local/bin/uv run python -m scripts.raport
"""

import sqlite3
import sys

DOMYSLNA_BAZA = "instance/podlewanie.db"
LUKA_S = 5 * 60  # dłuższy odstęp między pomiarami = aplikacja nie działała

ZAPYTANIE_POMIARY = """
WITH p AS (
    SELECT date(czas, 'unixepoch', 'localtime') AS dzien, sucho,
           czas - LAG(czas) OVER (ORDER BY czas) AS odstep
    FROM pomiary
)
SELECT dzien, COUNT(*) AS pomiary, SUM(sucho) AS suche, SUM(odstep > ?) AS przerwy
FROM p GROUP BY dzien
"""

ZAPYTANIE_PODLANIA = """
SELECT date(czas, 'unixepoch', 'localtime') AS dzien,
       SUM(zrodlo = 'automat') AS automat, SUM(zrodlo = 'reczne') AS reczne,
       SUM(COALESCE(czas_pracy_s, 0)) AS czas_pompy, SUM(blad IS NOT NULL) AS bledy
FROM podlania GROUP BY dzien
"""

# Odstęp od poprzedniego podlania (czy ≥ przerwa) i po ilu minutach sonda pokazała MOKRO
# (pierwszy pomiar „mokro” po podlaniu) — tego nie widać w podsumowaniu dziennym.
ZAPYTANIE_LISTA_PODLAN = """
SELECT datetime(p.czas, 'unixepoch', 'localtime') AS czas, p.zrodlo,
       COALESCE(p.czas_pracy_s, 0) AS czas_pompy,
       round((p.czas - LAG(p.czas) OVER (ORDER BY p.czas)) / 3600.0, 1) AS odstep_h,
       round(((SELECT MIN(m.czas) FROM pomiary m WHERE m.czas > p.czas AND m.sucho = 0)
             - p.czas) / 60) AS do_mokro_min,
       COALESCE(p.blad, '') AS blad
FROM podlania p ORDER BY p.czas
"""

KOLUMNY = [
    ("dzien", "Dzień"),
    ("pomiary", "Pomiary"),
    ("sucho_proc", "Sucho [%]"),
    ("przerwy", "Przerwy w pracy"),
    ("automat", "Podlania automatu"),
    ("reczne", "Podlania ręczne"),
    ("czas_pompy", "Praca pompy [s]"),
    ("bledy", "Błędy"),
]

KOLUMNY_PODLAN = [
    ("czas", "Czas"),
    ("zrodlo", "Źródło"),
    ("czas_pompy", "Praca pompy [s]"),
    ("odstep_h", "Od poprzedniego [h]"),
    ("do_mokro_min", "Do MOKRO [min]"),
    ("blad", "Błąd"),
]


def raport(sciezka: str) -> list[dict]:
    db = sqlite3.connect(f"file:{sciezka}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        dni: dict[str, dict] = {}
        for w in db.execute(ZAPYTANIE_POMIARY, (LUKA_S,)):
            dni[w["dzien"]] = {
                "pomiary": w["pomiary"],
                # 1 miejsce po przecinku: kilka minut suchości na dobę to ok. 0,3%
                "sucho_proc": round(100 * w["suche"] / w["pomiary"], 1),
                "przerwy": w["przerwy"] or 0,
            }
        for w in db.execute(ZAPYTANIE_PODLANIA):
            dni.setdefault(w["dzien"], {}).update(
                automat=w["automat"],
                reczne=w["reczne"],
                czas_pompy=round(w["czas_pompy"], 1),
                bledy=w["bledy"],
            )
    finally:
        db.close()
    puste = {k: 0 for k, _ in KOLUMNY[1:]}
    return [{"dzien": d} | puste | dni[d] for d in sorted(dni)]


def lista_podlan(sciezka: str) -> list[dict]:
    db = sqlite3.connect(f"file:{sciezka}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        wiersze = [dict(w) for w in db.execute(ZAPYTANIE_LISTA_PODLAN)]
    finally:
        db.close()
    for w in wiersze:  # brak wartości (pierwsze podlanie, sonda jeszcze sucha) jako „—”
        w["odstep_h"] = "—" if w["odstep_h"] is None else w["odstep_h"]
        w["do_mokro_min"] = "—" if w["do_mokro_min"] is None else int(w["do_mokro_min"])
    return wiersze


def jako_markdown(wiersze: list[dict], kolumny: list[tuple[str, str]] = KOLUMNY) -> str:
    linie = [
        "| " + " | ".join(n for _, n in kolumny) + " |",
        "|" + "---|" * len(kolumny),
    ]
    linie += ["| " + " | ".join(str(w[k]) for k, _ in kolumny) + " |" for w in wiersze]
    return "\n".join(linie)


def main() -> None:
    sciezka = sys.argv[1] if len(sys.argv) > 1 else DOMYSLNA_BAZA
    wiersze = raport(sciezka)
    if not wiersze:
        print("Baza nie zawiera jeszcze danych.")
        return
    print(jako_markdown(wiersze))
    podlania = lista_podlan(sciezka)
    if podlania:
        print("\nPodlania:\n")
        print(jako_markdown(podlania, KOLUMNY_PODLAN))


if __name__ == "__main__":
    main()

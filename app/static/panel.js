"use strict";
// Panel podlewania: odpytuje API Flaska (/api/...).
// Dane z serwera trafiają do strony tylko przez textContent (nigdy innerHTML) — brak ryzyka XSS.

const $ = (id) => document.getElementById(id);
const TYDZIEN_S = 7 * 24 * 3600;
const MAKS_LUKA_S = 5 * 60; // dłuższa przerwa między pomiarami = aplikacja nie działała
const SVG = "http://www.w3.org/2000/svg";

const ZRODLO = { automat: "automat", reczne: "ręczne" };

// --- komunikacja z API ---

async function api(sciezka, opcje = {}) {
  let odp;
  try {
    odp = await fetch(sciezka, { headers: { "Content-Type": "application/json" }, ...opcje });
  } catch {
    ustawPolaczenie(false);
    throw new Error("Brak połączenia z Raspberry Pi");
  }
  ustawPolaczenie(true);
  const dane = await odp.json().catch(() => ({}));
  if (!odp.ok) throw new Error(dane.blad || `Błąd serwera (${odp.status})`);
  return dane;
}

function ustawPolaczenie(ok) {
  const el = $("polaczenie");
  el.textContent = ok ? "Połączono z Pi" : "Brak połączenia z Pi";
  el.className = "status-pill " + (ok ? "ok" : "blad");
}

function nota(id, tekst, blad = false) {
  const el = $(id);
  el.textContent = tekst;
  el.classList.toggle("blad", blad);
}

// --- formatowanie czasu ---

// Różnica zegarów laptop − Pi (z /api/status). Pi bez internetu ma czas z chwili
// ostatniego wyłączenia, więc „teraz” liczymy według zegara Pi.
let przesuniecie = 0;
const teraz = () => Date.now() / 1000 - przesuniecie;

const DATA = { day: "2-digit", month: "2-digit" }; // 01.12, nie 1.12
const czas = (t) =>
  new Date(t * 1000).toLocaleString("pl-PL", {
    ...DATA, year: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit",
  });
const godzina = (t) =>
  new Date(t * 1000).toLocaleTimeString("pl-PL", { hour: "2-digit", minute: "2-digit" });
// „niedz. 29.11” — skrót dnia i datę formatujemy osobno: razem pl-PL wstawia przecinek („niedz., 29.11”)
const dzien = (t) => {
  const d = new Date(t * 1000);
  return `${d.toLocaleDateString("pl-PL", { weekday: "short" })} ${d.toLocaleDateString("pl-PL", DATA)}`;
};

// --- stan ---

let pompkaPracowala = false;
let ostatniePodlanieId; // undefined ≠ null → pierwszy status zawsze wczytuje historię

async function odswiezStatus() {
  const s = await api("/api/status");
  przesuniecie = Date.now() / 1000 - s.czas_serwera;

  // Odczyt sondy na żywo (co 2 s); automat mierzy osobno, raz na minutę (karta „Automat”).
  const gleba = $("gleba");
  gleba.textContent = s.pomiar.sucho ? "SUCHO" : "MOKRO";
  gleba.dataset.stan = s.pomiar.sucho ? "sucho" : "mokro";
  $("czasPomiaru").textContent = `Odczyt na żywo, ${godzina(s.pomiar.czas)}`;

  const pompka = $("pompka");
  pompka.dataset.pracuje = s.pompka_pracuje;
  pompka.textContent = s.pompka_pracuje ? "Pompka: pracuje" : "Pompka: stoi";
  $("przyciskPodlej").disabled = s.pompka_pracuje;

  $("automat").className = "status-pill" + (s.automat_wlaczony ? " ok" : "");
  $("automatZnak").textContent = s.automat_wlaczony ? "●" : "○"; // ukryty przed czytnikiem ekranu
  $("automatStan").textContent = s.automat_wlaczony ? "Włączony" : "Wyłączony";
  $("plan").textContent = planAutomatu(s);
  $("limit").textContent =
    `Podlania automatu w ciągu 7 dni: ${s.podlania_automatu_7d} z ${s.limit_tygodniowy}`;

  const p = s.ostatnie_podlanie;
  $("ostatniePodlanie").textContent = p
    ? `Ostatnie podlanie: ${czas(p.czas)} (${ZRODLO[p.zrodlo]})`
    : "Jeszcze nie podlewano.";
  $("czasPodlewania").textContent = `Czas podlewania: ${s.czas_podlewania_s} s`;
  $("przerwa").textContent = `Minimalny odstęp między podlaniami: ${s.przerwa_h} h`;
  $("limitTygodniowy").textContent = `Limit podlań na tydzień: ${s.limit_tygodniowy}`;

  // Nowe podlanie albo koniec pracy pompki → odśwież historię i tabelę.
  const noweId = p ? p.id : null;
  if ((pompkaPracowala && !s.pompka_pracuje) || noweId !== ostatniePodlanieId) {
    ostatniePodlanieId = noweId;
    odswiezHistorie().catch(pokazBladHistorii);
  }
  pompkaPracowala = s.pompka_pracuje;
}

// Co automat zrobi i kiedy — w tej samej kolejności, w jakiej Automat.decyduj() sprawdza warunki.
function planAutomatu(s) {
  if (!s.automat_wlaczony) return "Tylko pomiary — automat nie podlewa";
  if (s.przerwa_pozostalo_s > 0) {
    const koniec = godzina(teraz() + s.przerwa_pozostalo_s);
    const min = Math.ceil(s.przerwa_pozostalo_s / 60);
    const zostalo =
      min >= 60 ? `${Math.floor(min / 60)} h` + (min % 60 ? ` ${min % 60} min` : "") : `${min} min`;
    return `Następne podlanie możliwe od ${koniec} (jeszcze ${zostalo})`;
  }
  if (s.limit_odnowi_sie_za_s !== null) {
    const t = teraz() + s.limit_odnowi_sie_za_s; // do 7 dni naprzód — z datą, nie tylko godziną
    return `Limit ${s.podlania_automatu_7d}/${s.limit_tygodniowy} wyczerpany — odnowi się ${dzien(t)} o ${godzina(t)}`;
  }
  const kiedy = s.nastepny_cykl ? ` o ${godzina(s.nastepny_cykl)}` : "";
  return `Następny pomiar${kiedy} — podleje, jeśli będzie sucho`;
}

// --- podlewanie ręczne ---

$("formPodlej").addEventListener("submit", async (e) => {
  e.preventDefault();
  const sekundy = Number($("sekundy").value);
  // Bez komunikatów w panelu: stan pokazuje „Pompka: …”, błędy trafiają do konsoli przeglądarki.
  await api("/api/water", { method: "POST", body: JSON.stringify({ sekundy }) });
  await odswiezStatus();
});

$("przyciskStop").addEventListener("click", async () => {
  await api("/api/stop", { method: "POST" });
  await odswiezStatus();
});

// --- ustawienia ---

const formUst = $("formUstawienia");

async function zaladujUstawienia() {
  const u = await api("/api/settings");
  formUst.elements.automat_wlaczony.checked = u.automat_wlaczony;
  for (const klucz of ["czas_podlewania_s", "przerwa_h", "limit_tygodniowy"]) {
    formUst.elements[klucz].value = u[klucz];
  }
  $("sekundy").value = u.czas_podlewania_s;
}

formUst.addEventListener("submit", async (e) => {
  e.preventDefault();
  const dane = {
    automat_wlaczony: formUst.elements.automat_wlaczony.checked,
    czas_podlewania_s: Number(formUst.elements.czas_podlewania_s.value),
    przerwa_h: Number(formUst.elements.przerwa_h.value),
    limit_tygodniowy: Number(formUst.elements.limit_tygodniowy.value),
  };
  try {
    await api("/api/settings", { method: "PUT", body: JSON.stringify(dane) });
    nota("notaUstawienia", "Zapisano.");
    await odswiezStatus();
  } catch (err) {
    nota("notaUstawienia", err.message, true);
  }
});

// --- historia: wykres 7 dni ---

async function pobierzTydzien(rodzaj) {
  // API zwraca od najnowszych, max 500 na stronę; 7 dni pomiarów co minutę = ok. 10 080 (21 stron).
  const od = teraz() - TYDZIEN_S;
  const wynik = [];
  let przed = null;
  for (let i = 0; i < 25; i++) {
    const q = przed ? `&przed_id=${przed}` : "";
    const strona = await api(`/api/history/${rodzaj}?limit=500${q}`);
    wynik.push(...strona.elementy);
    przed = strona.nastepna_strona_przed_id;
    if (!przed || strona.elementy.at(-1).czas < od) break;
  }
  return wynik.filter((e) => e.czas >= od).reverse(); // rosnąco w czasie
}

function el(nazwa, atrybuty, tekst) {
  const e = document.createElementNS(SVG, nazwa);
  for (const [k, v] of Object.entries(atrybuty)) e.setAttribute(k, v);
  if (tekst !== undefined) e.textContent = tekst;
  return e;
}

function rysujWykres(pomiary, podlania) {
  const svg = $("wykres");
  svg.replaceChildren();
  const X0 = 70, X1 = 890;
  const koniec = teraz(), poczatek = koniec - TYDZIEN_S;
  const x = (t) => X0 + ((t - poczatek) / TYDZIEN_S) * (X1 - X0);
  const WIERSZE = { sucho: 20, mokro: 66 }; // y wierszy pomiarów (wysokość 36)

  // siatka: linia o północy, nazwa dnia pod środkiem widocznej części dnia
  const d = new Date(poczatek * 1000);
  d.setHours(0, 0, 0, 0);
  while (d.getTime() / 1000 < koniec) {
    const t0 = d.getTime() / 1000;
    d.setDate(d.getDate() + 1); // nie +24 h: doba przy zmianie czasu ma 23 lub 25 h
    const a = Math.max(t0, poczatek), b = Math.min(d.getTime() / 1000, koniec);
    if (t0 >= poczatek) svg.append(el("line", { x1: x(t0), x2: x(t0), y1: 12, y2: 160, class: "siatka" }));
    // skrawek dnia < 12 h na brzegu: bez podpisu, nachodziłby na sąsiedni
    if (b - a >= 12 * 3600) svg.append(el("text", { x: x((a + b) / 2), y: 185, "text-anchor": "middle" }, dzien(t0)));
  }
  svg.append(el("text", { x: 8, y: 43 }, "sucho"));
  svg.append(el("text", { x: 8, y: 89 }, "mokro"));
  svg.append(el("text", { x: 8, y: 145 }, "podlania"));

  // odcinki stanu: kolejne pomiary o tym samym stanie łączone; luka > 5 min = brak danych
  let i = 0;
  while (i < pomiary.length) {
    const stan = pomiary[i].sucho ? "sucho" : "mokro";
    let j = i;
    while (
      j + 1 < pomiary.length &&
      pomiary[j + 1].sucho === pomiary[i].sucho &&
      pomiary[j + 1].czas - pomiary[j].czas <= MAKS_LUKA_S
    ) j++;
    const nast = pomiary[j + 1];
    const t1 = nast && nast.czas - pomiary[j].czas <= MAKS_LUKA_S ? nast.czas : pomiary[j].czas + 60;
    const xa = x(pomiary[i].czas);
    svg.append(el("rect", {
      x: xa, y: WIERSZE[stan], height: 36, width: Math.max(1, x(Math.min(t1, koniec)) - xa),
      class: stan,
    }));
    i = j + 1;
  }

  for (const p of podlania) {
    const linia = el("line", {
      x1: x(p.czas), x2: x(p.czas), y1: 124, y2: 160, "stroke-width": 3, class: p.zrodlo === "automat" ? "auto" : "reczne",
    });
    linia.append(el("title", {}, `${dzien(p.czas)} ${godzina(p.czas)} — ${ZRODLO[p.zrodlo]}, ${p.sekundy} s`));
    svg.append(linia);
  }

  svg.parentElement.scrollLeft = svg.parentElement.scrollWidth; // telefon: najnowsze dni widoczne

  const auto = podlania.filter((p) => p.zrodlo === "automat").length;
  $("podsumowanie").textContent = pomiary.length
    ? `Podlania: ${podlania.length}, automatyczne: ${auto}, ręczne: ${podlania.length - auto}`
    : "Brak pomiarów w ostatnich 7 dniach.";
}

// --- historia: tabela podlań ---

let tabelaPrzedId = null;

async function zaladujTabele(dalej = false) {
  const q = dalej && tabelaPrzedId ? `&przed_id=${tabelaPrzedId}` : "";
  const strona = await api(`/api/history/podlania?limit=10${q}`);
  const tbody = $("tabelaPodlan");
  if (!dalej) tbody.replaceChildren();
  for (const p of strona.elementy) {
    const tr = document.createElement("tr");
    const faktyczny = p.czas_pracy_s === null ? "w trakcie" : `${p.czas_pracy_s.toFixed(1)} s`;
    for (const tekst of [czas(p.czas), ZRODLO[p.zrodlo], `${p.sekundy} s`, faktyczny]) {
      const td = document.createElement("td");
      td.textContent = tekst;
      tr.append(td);
    }
    tbody.append(tr);
  }
  if (!dalej && strona.elementy.length === 0) {
    const tr = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = 4;
    td.textContent = "Brak podlań.";
    tr.append(td);
    tbody.append(tr);
  }
  tabelaPrzedId = strona.nastepna_strona_przed_id;
  $("starsze").hidden = !tabelaPrzedId;
}

$("starsze").addEventListener("click", () => zaladujTabele(true).catch(pokazBladHistorii));

async function odswiezHistorie() {
  const [pomiary, podlania] = await Promise.all([pobierzTydzien("pomiary"), pobierzTydzien("podlania")]);
  rysujWykres(pomiary, podlania);
  await zaladujTabele();
}

function pokazBladHistorii(err) {
  $("podsumowanie").textContent = `Nie udało się pobrać historii: ${err.message}`;
}

// --- start i cykliczne odświeżanie ---

const cicho = (err) => console.warn(err.message); // brak połączenia pokazuje już plakietka

zaladujUstawienia().catch((err) => nota("notaUstawienia", err.message, true));
odswiezStatus().catch(cicho);
setInterval(() => odswiezStatus().catch(cicho), 2000);
// Co 5 min: tydzień to ~21 stron z API, a minuta na skali 7 dni to ułamek piksela.
// Nowe podlanie i tak odświeża historię od razu (odswiezStatus).
setInterval(() => odswiezHistorie().catch(pokazBladHistorii), 5 * 60000);

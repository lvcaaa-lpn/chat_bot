"""
Completa e verifica le sostituzioni (codici precedenti) di carraro.db,
dopo uno scaricamento completo con scarica_tutto.py.

  1. anagrafica: rilegge TUTTE le pagine della ricerca '*' e confronta col
     DB, codice per codice:
       - aggiunge i codici che mancano (e le loro sostituzioni);
       - aggiunge le sostituzioni che mancano;
       - toglie le sostituzioni "spazzatura" salvate dal parser vecchio
         (vecchio = '-', '1', '3': separatori o numeri sparsi del sito),
         solo se il sito non le riporta piu' col parser attuale;
       - conta i codici che il sito elenca piu' volte (spiega perche'
         l'anagrafica ha meno codici del totale dichiarato dal sito).
  0. fornibile: segna "non ordinabili" le righe con codici segnaposto
     (00000001, 00000002) e OLD-..., che il parser vecchio dava per
     ordinabili (solo DB, niente rete).
  2. schede: per i codici che compaiono nelle tavole ma non nell'anagrafica,
     apre la scheda del codice sul portale e ne salva i codici precedenti
     (tabella codici_verificati: chi e' gia' verificato non si richiede,
     quindi si puo' interrompere e rilanciare).

Il resoconto dettagliato finisce in dati/log/carraro_sostituzioni.json.

Uso (dalla radice del progetto):
  ./venv/Scripts/python.exe -m fornitori.carraro.completa_sostituzioni
  ./venv/Scripts/python.exe -m fornitori.carraro.completa_sostituzioni --solo-anagrafica
  ./venv/Scripts/python.exe -m fornitori.carraro.completa_sostituzioni --solo-schede
"""

import argparse
import json
import logging
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

import requests
from tqdm import tqdm

import config
from . import parser
from .client import CarraroClient
from .db import Db

log = logging.getLogger("carraro.completa_sostituzioni")


def _leggi_pagine(client, pagine, paralleli):
    """{numero pagina: risultati}; le pagine fallite si ritentano una volta."""
    letti, barra = {}, tqdm(total=len(pagine), desc="anagrafica", unit="pagine",
                            dynamic_ncols=True)

    def una(n):
        try:
            return n, parser.parse_ricerca_codici(client.ricerca("codice", "*", n))["risultati"]
        except requests.RequestException as e:
            log.warning("anagrafica pagina %d: %r", n, e)
            return n, None

    da_fare = list(pagine)
    for giro in range(2):
        with ThreadPoolExecutor(max_workers=paralleli) as ex:
            for n, ris in ex.map(una, da_fare):
                if ris:
                    letti[n] = ris
                    barra.update(1)
        da_fare = [n for n in da_fare if n not in letti]
        if not da_fare:
            break
    barra.close()
    return letti, da_fare


def verifica_anagrafica(db, client, paralleli):
    prima = parser.parse_ricerca_codici(client.ricerca("codice", "*", 0))
    n_pagine = prima["pagine"]
    letti, fallite = _leggi_pagine(client, range(n_pagine), paralleli)

    sito = [r for n in sorted(letti) for r in letti[n] if r["codice"]]
    volte = Counter(r["codice"] for r in sito)
    prec_sito = defaultdict(set)
    descr = {}
    for r in sito:
        descr.setdefault(r["codice"], r["descrizione"])
        prec_sito[r["codice"]].update(v for v in r["codici_precedenti"] if v != r["codice"])

    in_db = {r["codice"] for r in db.query("SELECT codice FROM anagrafica")}
    coppie_db = {(r["vecchio"], r["nuovo"]) for r in db.query(
        "SELECT vecchio, nuovo FROM codici_precedenti")}
    coppie_sito = {(v, n) for n, vv in prec_sito.items() for v in vv}

    codici_nuovi = sorted(set(descr) - in_db)
    coppie_nuove = sorted(coppie_sito - coppie_db)
    # spazzatura: coppie nel DB che il parser attuale non accetta piu'
    spazzatura = sorted((v, n) for v, n in coppie_db
                        if not parser._sembra_codice(v) and (v, n) not in coppie_sito)
    # coppie nel DB (non spazzatura) che il sito non riporta in anagrafica:
    # possono venire dalle schede codice, NON si toccano, si segnalano
    solo_db = sorted((v, n) for v, n in coppie_db - coppie_sito
                     if parser._sembra_codice(v) and n in descr)

    if fallite:
        # con pagine mancanti non si puo' dire cosa manca davvero: si
        # aggiunge quello che si e' letto, ma non si toglie nulla
        tqdm.write(f"! {len(fallite)} pagine non lette: non tolgo nulla dal DB")
        spazzatura = []
    ora = db.query("SELECT datetime('now') AS t")[0]["t"]
    db._write([
        ("INSERT OR IGNORE INTO anagrafica VALUES (?,?,?)",
         [(c, descr[c], ora) for c in codici_nuovi], True),
        ("INSERT OR IGNORE INTO codici_precedenti VALUES (?,?)", coppie_nuove, True),
        ("DELETE FROM codici_precedenti WHERE vecchio=? AND nuovo=?", spazzatura, True),
    ])

    doppi = {c: k for c, k in volte.items() if k > 1}
    print(f"\nanagrafica: {n_pagine} pagine, {len(sito)} righe sul sito, "
          f"{len(descr)} codici distinti")
    print(f"  codici elencati piu' volte dal sito: {len(doppi)} "
          f"({sum(doppi.values()) - len(doppi)} righe in piu')")
    print(f"  codici aggiunti al DB: {len(codici_nuovi)}  {codici_nuovi[:20]}")
    print(f"  sostituzioni aggiunte: {len(coppie_nuove)}  {coppie_nuove[:20]}")
    print(f"  sostituzioni spazzatura tolte: {len(spazzatura)}  {spazzatura}")
    print(f"  sostituzioni nel DB non riportate dall'anagrafica (lasciate): {len(solo_db)}")
    if fallite:
        print(f"  pagine non lette: {fallite}")
    return {"pagine": n_pagine, "righe_sito": len(sito), "codici_sito": len(descr),
            "pagine_fallite": fallite, "codici_doppi": doppi,
            "codici_aggiunti": codici_nuovi, "sostituzioni_aggiunte": coppie_nuove,
            "sostituzioni_tolte": spazzatura, "sostituzioni_solo_db": solo_db}


def correggi_fornibile(db):
    """Righe salvate col parser vecchio: solo 00000000 era 'non fornibile'.
    Ora lo sono anche 00000001/00000002 e i codici OLD- (parser.ordinabile).
    Niente rete."""
    codici = [r["codice"] for r in db.query(
        "SELECT DISTINCT codice FROM righe WHERE fornibile = 1")
        if not parser.ordinabile(r["codice"])]
    n = db.one(f"""SELECT COUNT(*) AS n FROM righe WHERE fornibile = 1
                   AND codice IN ({','.join('?' * len(codici))})""", codici)["n"] if codici else 0
    if codici:
        db._write([("UPDATE righe SET fornibile = 0 WHERE codice = ?",
                    [(c,) for c in codici], True)])
    print(f"fornibile: {n} righe segnate non ordinabili ({len(codici)} codici: "
          f"segnaposto 0000000x e OLD-...)")
    return {"righe": n, "codici": len(codici)}


def verifica_schede(db, client, paralleli):
    codici = [r["codice"] for r in db.query("""
        SELECT DISTINCT r.codice FROM righe r
        WHERE NOT EXISTS (SELECT 1 FROM anagrafica a WHERE a.codice = r.codice)
          AND NOT EXISTS (SELECT 1 FROM codici_verificati v WHERE v.codice = r.codice)
        ORDER BY r.codice""")]
    esiti = {}
    barra = tqdm(total=len(codici), desc="schede codice", unit="codici", dynamic_ncols=True)

    def una(cod):
        try:
            sch = parser.parse_scheda_codice(client.pagina_codice(cod))
        except requests.HTTPError as e:
            # 404: non e' un codice ricambio (riferimento a tavola/gruppo)
            stato = e.response.status_code if e.response is not None else None
            if stato == 404:
                db.salva_codici_precedenti(cod, [])
                return cod, {"esito": "404"}
            log.warning("scheda %s: %r", cod, e)
            return cod, {"esito": f"errore HTTP {stato}"}
        except requests.RequestException as e:
            log.warning("scheda %s: %r", cod, e)
            return cod, {"esito": f"errore {type(e).__name__}"}
        prec = [v for v in sch.get("codici_precedenti") or [] if v != cod]
        db.salva_codici_precedenti(cod, prec)
        return cod, {"esito": "scheda" if sch.get("codice") else "pagina senza codice",
                     "descrizione": sch.get("descrizione"), "precedenti": prec}

    with ThreadPoolExecutor(max_workers=paralleli) as ex:
        for cod, esito in ex.map(una, codici):
            esiti[cod] = esito
            barra.update(1)
    barra.close()

    conta = Counter(e["esito"] for e in esiti.values())
    con_prec = {c: e["precedenti"] for c, e in esiti.items() if e.get("precedenti")}
    print(f"\nschede: {len(codici)} codici fuori anagrafica da verificare")
    print("  esiti: " + ", ".join(f"{k} x{v}" for k, v in conta.most_common()))
    print(f"  con codici precedenti (salvati): {len(con_prec)}  "
          f"{list(con_prec.items())[:10]}")
    return {"codici": len(codici), "esiti": esiti}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--paralleli", type=int, default=6)
    ap.add_argument("--ritardo", type=float, default=0.3,
                    help="secondi minimi tra due richieste al portale (default 0.3)")
    ap.add_argument("--solo-anagrafica", action="store_true")
    ap.add_argument("--solo-schede", action="store_true")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    cartella = config.DATI / "log"
    cartella.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=cartella / "carraro_sostituzioni.log", encoding="utf-8",
                        level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    db = Db()
    resoconto = {"fornibile": correggi_fornibile(db)}
    client = CarraroClient(delay=a.ritardo, connessioni=a.paralleli + 2)
    if not a.solo_schede:
        resoconto["anagrafica"] = verifica_anagrafica(db, client, a.paralleli)
    if not a.solo_anagrafica:
        resoconto["schede"] = verifica_schede(db, client, a.paralleli)

    uscita = cartella / "carraro_sostituzioni.json"
    uscita.write_text(json.dumps(resoconto, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nresoconto: {uscita}")


if __name__ == "__main__":
    main()

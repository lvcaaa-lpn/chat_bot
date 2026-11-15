"""
Tavole Maschio "bloccanti" -> di nuovo in coda, con il nuovo download dai
file SVG statici (vedi fornitori/maschio/client.py, svg_statico).

Senza opzioni:
  1. annota le tavole oggi segnate come bloccanti in
     dati/maschio_tavole_ex_bloccanti.csv (BOM UTF-8, separatore ';': si
     apre in Excel). Se il file c'e' gia', aggiunge solo quelle nuove;
  2. toglie il flag (bloccata_il/motivo_blocco), cosi' il prossimo
     scarica_tutto le riscarica;
  3. aggiorna url_disegno di TUTTE le tavole al nuovo URL statico pubblico
     (prima era l'URL di act=load, che richiede login).

--verifica: per le tavole annotate nel CSV, mostra cosa c'e' ora nel DB
(scaricata?, posizioni, posizioni senza codice, codici) e l'URL del
disegno da aprire nel browser per confrontare a occhio.

Uso (dalla radice del progetto, NON mentre gira scarica_tutto):
  ./venv/Scripts/python.exe debug/maschio_ex_bloccanti.py
  ./venv/Scripts/python.exe debug/maschio_ex_bloccanti.py --verifica
  ./venv/Scripts/python.exe debug/maschio_ex_bloccanti.py --db percorso/maschio.db
"""

import argparse
import csv
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config  # noqa: E402
from fornitori.maschio.client import url_svg_statico  # noqa: E402
from fornitori.maschio.db import DEFAULT_PATH  # noqa: E402

CSV = config.DATI / "maschio_tavole_ex_bloccanti.csv"
COLONNE = ["tavola", "release", "cartella", "numero", "titolo", "bloccata_il",
           "motivo_blocco", "url_disegno"]


def leggi_csv():
    if not CSV.exists():
        return []
    with open(CSV, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter=";"))


def sblocca(con):
    bloccate = con.execute("""
        SELECT t.id, t.release, r.cartella, t.numero, t.titolo, t.bloccata_il,
               t.motivo_blocco
        FROM tavole t JOIN release r ON r.id = t.release
        WHERE t.bloccata_il IS NOT NULL ORDER BY t.id""").fetchall()

    gia = {r["tavola"] for r in leggi_csv()}
    nuove = [b for b in bloccate if str(b[0]) not in gia]
    if nuove:
        CSV.parent.mkdir(parents=True, exist_ok=True)
        scrivi_intestazione = not CSV.exists()
        with open(CSV, "a", encoding="utf-8-sig" if scrivi_intestazione else "utf-8",
                  newline="") as f:
            w = csv.writer(f, delimiter=";")
            if scrivi_intestazione:
                w.writerow(COLONNE)
            for b in nuove:
                w.writerow(list(b) + [url_svg_statico(b[2], b[3])])
    print(f"tavole bloccanti nel DB: {len(bloccate)} "
          f"(annotate ora in {CSV}: {len(nuove)})")
    for b in bloccate:
        print(f"   {b[0]}  release {b[1]}  {b[2]} {b[3]} {b[4]}")

    con.execute("UPDATE tavole SET bloccata_il = NULL, motivo_blocco = NULL "
                "WHERE bloccata_il IS NOT NULL")

    righe = con.execute("""SELECT t.id, r.cartella, t.numero FROM tavole t
                           JOIN release r ON r.id = t.release
                           WHERE r.cartella IS NOT NULL""").fetchall()
    con.executemany("UPDATE tavole SET url_disegno = ? WHERE id = ?",
                    [(url_svg_statico(c, n), i) for i, c, n in righe])
    con.commit()
    print(f"flag tolto; url_disegno aggiornato su {len(righe)} tavole")


def verifica(con):
    annotate = leggi_csv()
    if not annotate:
        print(f"nessuna tavola annotata in {CSV}")
        return
    for a in annotate:
        t = con.execute("""SELECT scaricata_il, n_posizioni, bloccata_il
                           FROM tavole WHERE id = ?""", (a["tavola"],)).fetchone()
        print(f"\n== tavola {a['tavola']}  release {a['release']}  "
              f"{a['cartella']} {a['numero']} {a['titolo']}")
        print(f"   disegno: {a['url_disegno']}")
        if t is None:
            print("   NON PIU' NEL DB")
            continue
        if t[2]:
            print(f"   ANCORA BLOCCANTE (dal {t[2]})")
        if not t[0]:
            print("   non ancora scaricata")
            continue
        pos = con.execute("""SELECT riga, etichetta, codice FROM posizioni
                             WHERE tavola = ? ORDER BY riga""",
                          (a["tavola"],)).fetchall()
        senza = sum(1 for p in pos if not p[2])
        print(f"   scaricata il {t[0]}: {len(pos)} posizioni, {senza} senza codice")
        for riga, etichetta, codice in pos:
            print(f"     riga {riga:>3}  pos. {etichetta:>5}  {codice or '-'}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--db", default=DEFAULT_PATH)
    ap.add_argument("--verifica", action="store_true")
    a = ap.parse_args()
    con = sqlite3.connect(a.db, timeout=60)
    try:
        verifica(con) if a.verifica else sblocca(con)
    finally:
        con.close()


if __name__ == "__main__":
    main()

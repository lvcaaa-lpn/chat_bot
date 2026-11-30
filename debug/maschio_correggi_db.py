"""
Correzioni una tantum di fornitori/maschio/maschio.db (verifica col sito
del 2026-11-16). Tutto in una transazione: o tutto o niente.

  1. Sostituti segnaposto: la colonna "rimpiazzato da" del portale contiene
     a volte $NONER, $PHASED OUTR, $MORER, $SEE NOTESR, $SERIALR, *MORER,
     MORER... (con la 'R' dei codici attaccata). Finivano in sostituito_da
     come se fossero codici: ora vanno in nota_sostituzione (NONE, PHASED
     OUT, ...) e sostituito_da diventa NULL. Ai dismessi si mette la nota
     DISMISSED (il valore originale non era stato salvato).
  2. Codici delle posizioni in minuscolo (b0C000497R) -> maiuscolo, come in
     anagrafica.
  3. Tavole salvate con 0 posizioni il 2026-11-13 ~12 UTC (portale in
     difficolta'): sul sito ne hanno (602 su 604). Rimesse in coda: le
     riscarica il prossimo lancio di scarica_tutto.

Uso (dalla radice del progetto), PRIMA fare un backup del DB:
  ./venv/Scripts/python.exe -m debug.maschio_correggi_db           # mostra cosa farebbe
  ./venv/Scripts/python.exe -m debug.maschio_correggi_db --applica
"""

import argparse
import os
import sys

from fornitori.maschio.db import DEFAULT_PATH, Db
from fornitori.maschio.parser import nota_sostituzione

FINESTRA_TAVOLE_VUOTE = "2026-11-13T12%"


def controlla_wal(path):
    """Un -wal piu' vecchio del .db e' di un altro database (es. il .db e'
    stato sostituito a mano): aprirlo lo applicherebbe al file nuovo,
    rovinandolo (successo il 2026-11-16). In quel caso non si apre nulla."""
    wal = path + "-wal"
    if os.path.exists(wal) and os.path.getmtime(wal) < os.path.getmtime(path) - 1:
        sys.exit(f"STOP: {wal} e' piu' vecchio di {path}: probabilmente non e' "
                 "suo. Non apro il DB: sposta/cancella -wal e -shm a mano.")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--applica", action="store_true",
                    help="scrive davvero (senza: mostra solo i conteggi)")
    a = ap.parse_args()

    controlla_wal(DEFAULT_PATH)
    db = Db()          # aggiunge la colonna nota_sostituzione se manca
    con = db.con
    q = lambda sql, args=(): con.execute(sql, args).fetchall()

    # 1. segnaposto
    candidati = q("""SELECT codice, sostituito_da FROM ricambi
                     WHERE sostituito_da GLOB '[$*]*' OR sostituito_da = 'MORER'""")
    segnaposto = [(nota_sostituzione(s), c) for c, s in candidati]
    assert all(n for n, _ in segnaposto), "valore non riconosciuto come segnaposto"
    from collections import Counter
    print(f"1. sostituti segnaposto: {len(segnaposto)}",
          dict(Counter(n for n, _ in segnaposto)))
    dismessi = q("SELECT COUNT(*) FROM ricambi WHERE dismesso=1 AND nota_sostituzione IS NULL")[0][0]
    print(f"   dismessi senza nota: {dismessi}")

    # 2. minuscole
    minuscole = q("SELECT COUNT(*) FROM posizioni WHERE codice <> UPPER(codice)")[0][0]
    print(f"2. posizioni con codice in minuscolo: {minuscole}")

    # 3. tavole vuote da riscaricare
    vuote = q("""SELECT COUNT(*) FROM tavole
                 WHERE n_posizioni = 0 AND scaricata_il LIKE ?""", (FINESTRA_TAVOLE_VUOTE,))[0][0]
    print(f"3. tavole a 0 posizioni del 2026-11-13 ~12 UTC da rimettere in coda: {vuote}")

    if not a.applica:
        print("\nNiente scritto. Rilancia con --applica.")
        db.close()
        return

    with db._lk:
        try:
            con.executemany("""UPDATE ricambi SET nota_sostituzione=?, sostituito_da=NULL
                               WHERE codice=?""", segnaposto)
            con.execute("""UPDATE ricambi SET nota_sostituzione='DISMISSED'
                           WHERE dismesso=1 AND nota_sostituzione IS NULL""")
            con.execute("UPDATE posizioni SET codice=UPPER(codice) WHERE codice <> UPPER(codice)")
            con.execute("""UPDATE tavole SET scaricata_il=NULL, n_posizioni=NULL
                           WHERE n_posizioni = 0 AND scaricata_il LIKE ?""",
                        (FINESTRA_TAVOLE_VUOTE,))
            con.commit()
        except Exception:
            con.rollback()
            raise
    # checkpoint: il .db resta autosufficiente, senza -wal in giro
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    print("\nFatto. Controllo:")
    print("  sostituti segnaposto rimasti:",
          q("""SELECT COUNT(*) FROM ricambi
               WHERE sostituito_da GLOB '[$*]*' OR sostituito_da='MORER'""")[0][0])
    print("  posizioni in minuscolo rimaste:",
          q("SELECT COUNT(*) FROM posizioni WHERE codice <> UPPER(codice)")[0][0])
    print("  tavole da scaricare:",
          q("SELECT COUNT(*) FROM tavole WHERE scaricata_il IS NULL")[0][0])
    db.close()


if __name__ == "__main__":
    main()

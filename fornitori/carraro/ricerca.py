"""
Ricerca ricambi Antonio Carraro: solo la parte specifica di Carraro (come
leggere il catalogo di un modello da carraro.db). Motore e vocabolario
sono comuni: vedi fornitori/ricerca.py e fornitori/arricchimento.py,
piu' le regole di fornitori/carraro/arricchimento.py.

Prova da riga di comando:
  ./venv/Scripts/python.exe -m fornitori.carraro.ricerca /catalogo/serie/35/35-5400 "manicotto radiatore"
  ./venv/Scripts/python.exe -m fornitori.carraro.ricerca --senza-regola
"""
import sys

from .. import ricerca as motore
from . import arricchimento

VOCABOLARIO = motore.Vocabolario(regole=arricchimento.REGOLE,
                                 contesti=arricchimento.CONTESTI)

# Catalogo di un modello nel formato standard del motore. In Carraro le
# righe stanno sul legame modello-tavola (la stessa tavola mostra righe
# diverse a seconda del modello: vedi carraro/db.py), quindi si filtra su
# r.prodotto. Le altre colonne (matricole, nota, info, fornibile) le usa
# solo FornitoreCarraro._articolo; pt_da/pt_a sono la validita' della
# tavola PER QUESTO modello.
SQL_MODELLO = """
    SELECT r.codice, r.descrizione, r.posizione, r.quantita,
           r.tavola AS tavola, pt.gruppo AS gruppo, NULL AS sottogruppo,
           t.titolo AS nome_tavola, NULL AS nota_tavola,
           pt.matricola_da AS pt_da, pt.matricola_a AS pt_a,
           r.matricola_da, r.matricola_a, r.nota, r.info, r.fornibile,
           r.ordine
    FROM righe r
    JOIN prodotto_tavola pt ON pt.prodotto = r.prodotto AND pt.tavola = r.tavola
    JOIN tavole t           ON t.codice = r.tavola
    WHERE r.prodotto = ?
    ORDER BY pt.ordine, r.ordine
"""


def intervallo(da, a):
    """'00207', '00593' -> 'matricole 00207 -> 00593' ('' se aperto)."""
    if da and a:
        return f"matricole {da} -> {a}"
    if da:
        return f"da matricola {da}"
    if a:
        return f"fino a matricola {a}"
    return ""


def righe_modello(db, url_prodotto):
    out = []
    for r in db.query(SQL_MODELLO, (url_prodotto,)):
        r = dict(r)
        r["validita"] = intervallo(r["pt_da"], r["pt_a"])
        out.append(r)
    return out


def cerca(db, url_prodotto, testo, limit=60):
    """Righe del modello ordinate per pertinenza (formato standard del
    motore, + 'rilevanza', 'pertinenza_tavola', 'trovato_come'). Il
    catalogo Carraro e' scaricato per intero, quindi la cache del
    catalogo preparato e' sicura."""
    preparate = motore.CATALOGHI.prepara(
        ("carraro", url_prodotto),
        lambda: righe_modello(db, url_prodotto),
        VOCABOLARIO)
    return motore.cerca(preparate, testo, VOCABOLARIO, limit=limit)


def tipi_senza_regola(db):
    return VOCABOLARIO.tipi_senza_regola(
        d for (d,) in db.query("SELECT descrizione FROM righe"))


if __name__ == "__main__":
    from .adapter import apri_db

    sys.stdout.reconfigure(encoding="utf-8")
    db = apri_db()
    if sys.argv[1:2] == ["--senza-regola"]:
        for t, n in tipi_senza_regola(db)[:200]:
            print(f"{n:5d}  {t}")
    else:
        url, testo = sys.argv[1], " ".join(sys.argv[2:])
        for r in cerca(db, url, testo, limit=15):
            print(f"{r['rilevanza']:5.1f}  {r['codice']:12} {r['descrizione'][:40]:40} "
                  f"{(r['trovato_come'] or '')[:25]:25} | {r['gruppo']} / {r['nome_tavola']}")

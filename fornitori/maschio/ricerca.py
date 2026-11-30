"""
Ricerca ricambi Maschio Gaspardo: solo la parte specifica di Maschio (come
leggere il catalogo di una macchina da maschio.db). Motore e vocabolario
sono comuni: vedi fornitori/ricerca.py e fornitori/arricchimento.py, piu'
fornitori/maschio/arricchimento.py (abbreviazioni e concetti propri).

Differenza da SDF/Carraro: una macchina Maschio ha piu' EDIZIONI del
catalogo ricambi (release: "SP.MANUAL ENTRY 120" 2011-02, 2015-05, ...
2026-05), quasi uguali tra loro. Cercare su una sola edizione rischia di
perdere i pezzi delle macchine piu' vecchie; cercare su tutte ripeterebbe
la stessa tavola dieci volte. Quindi le righe di tutte le edizioni si
UNISCONO per tavola logica (stesso numero e titolo) e per posizione e
codice: ogni riga ricorda in quali edizioni compare, e l'articolo lo dice
solo se il codice non vale per tutte ("dall'edizione 2019-04").

Prova da riga di comando:
  ./venv/Scripts/python.exe -m fornitori.maschio.ricerca 1711 "cuscinetto"
  ./venv/Scripts/python.exe -m fornitori.maschio.ricerca --senza-regola
"""
import sys
import threading
from collections import OrderedDict

from .. import ricerca as motore
from . import arricchimento

VOCABOLARIO = motore.Vocabolario(regole=arricchimento.REGOLE,
                                 contesti=arricchimento.CONTESTI,
                                 concetti=arricchimento.CONCETTI)

# Posizioni di un gruppo di release (le edizioni di una macchina), dalla
# piu' recente: a parita' di riga vince quella dell'edizione piu' nuova.
# Il portale non da' quantita' per posizione.
SQL_RELEASE = """
    SELECT p.codice, p.etichetta AS posizione, p.riga,
           t.numero, t.titolo, t.ordine AS ordine_tavola,
           r.data AS edizione,
           ri.descrizione AS descrizione_catalogo, ri.sostituito_da,
           ri.nota_sostituzione, ri.dismesso
    FROM posizioni p
    JOIN tavole t   ON t.id = p.tavola
    JOIN release r  ON r.id = t.release
    LEFT JOIN ricambi ri ON ri.codice = p.codice
    WHERE t.release IN ({}) AND p.codice IS NOT NULL
    ORDER BY r.data DESC, t.ordine, p.riga
"""


def _edizioni_testo(presenti, tutte):
    """Edizioni in cui compare una riga, rispetto a quelle della sua
    tavola. '' se compare in tutte."""
    if len(presenti) == len(tutte):
        return ""
    if tutte[-len(presenti):] == presenti:
        return f"dall'edizione {presenti[0]}"
    if tutte[:len(presenti)] == presenti:
        return f"fino all'edizione {presenti[-1]}"
    elenco = ", ".join(presenti[:6]) + (" ..." if len(presenti) > 6 else "")
    return f"edizioni {elenco}"


def righe_macchina(db, release_ids):
    """Righe unite di tutte le edizioni, nel formato standard del motore."""
    ids = list(release_ids)
    grezze = db.query(SQL_RELEASE.format(",".join("?" * len(ids))), ids)

    unite = OrderedDict()           # (tavola, posizione, codice) -> riga
    edizioni_tavola = {}            # tavola -> edizioni in cui esiste
    for g in grezze:
        tavola = f"{g['numero'] or ''} - {g['titolo'] or ''}".strip(" -")
        edizioni_tavola.setdefault(tavola, set()).add(g["edizione"])
        chiave = (tavola, g["posizione"], g["codice"])
        r = unite.get(chiave)
        if r is None:
            r = dict(g)
            r.update({
                "tavola": tavola, "nome_tavola": tavola,
                "gruppo": None, "sottogruppo": None, "nota_tavola": None,
                "validita": None, "quantita": None,
                "descrizione": arricchimento.espandi(g["descrizione_catalogo"]),
                "edizioni": set(),
            })
            unite[chiave] = r
        r["edizioni"].add(g["edizione"])

    out = []
    for r in unite.values():
        tutte = sorted(edizioni_tavola[r["tavola"]])
        r["edizioni"] = _edizioni_testo(sorted(r["edizioni"]), tutte)
        out.append(r)
    return out


class _CacheRighe:
    """Righe unite delle ultime macchine consultate: servono sia per la
    ricerca sia per i pezzi vicini di una tavola (pezzi_tavola)."""

    def __init__(self, massimo=20):
        self.massimo = massimo
        self._dati = OrderedDict()
        self._lk = threading.Lock()

    def get(self, db, chiave, release_ids):
        with self._lk:
            if chiave in self._dati:
                self._dati.move_to_end(chiave)
                return self._dati[chiave]
        righe = righe_macchina(db, release_ids)
        per_tavola = {}
        for r in righe:
            per_tavola.setdefault(r["tavola"], []).append(r)
        with self._lk:
            self._dati[chiave] = (righe, per_tavola)
            while len(self._dati) > self.massimo:
                self._dati.popitem(last=False)
        return righe, per_tavola


RIGHE = _CacheRighe()


def cerca(db, chiave, release_ids, testo, limit=60):
    """chiave: identificativo stabile della macchina (lo sceglie l'adapter)."""
    preparate = motore.CATALOGHI.prepara(
        ("maschio", chiave),
        lambda: RIGHE.get(db, chiave, release_ids)[0],
        VOCABOLARIO)
    return motore.cerca(preparate, testo, VOCABOLARIO, limit=limit)


def pezzi_tavola(db, chiave, release_ids, tavola):
    return RIGHE.get(db, chiave, release_ids)[1].get(tavola, [])


def tipi_senza_regola(db):
    return VOCABOLARIO.tipi_senza_regola(
        arricchimento.espandi(d) for (d,) in db.query(
            """SELECT ri.descrizione FROM posizioni p
               JOIN ricambi ri ON ri.codice = p.codice"""))


if __name__ == "__main__":
    from .adapter import apri_db, macchine

    sys.stdout.reconfigure(encoding="utf-8")
    db = apri_db()
    if sys.argv[1:2] == ["--senza-regola"]:
        for t, n in tipi_senza_regola(db)[:200]:
            print(f"{n:6d}  {t}")
    else:
        indice = macchine(db)
        m = indice["per_id"][sys.argv[1]]
        testo = " ".join(sys.argv[2:])
        print(m["nome"], m["edizioni"])
        for r in cerca(db, m["id"], m["release"], testo, limit=15):
            print(f"{r['rilevanza']:5.1f}  {r['codice']:12} {r['descrizione'][:40]:40} "
                  f"{(r['trovato_come'] or '')[:25]:25} | {r['nome_tavola']} {r['edizioni']}")

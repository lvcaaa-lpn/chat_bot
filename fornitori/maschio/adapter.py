"""Adatta il catalogo Maschio Gaspardo (maschio.db) all'interfaccia comune
dei fornitori. Costruito sul modello di fornitori/sdf/adapter.py; come per
Carraro il catalogo e' scaricato per intero in anticipo
(fornitori/maschio/scarica_tutto.py): niente portale, niente download in
tempo reale, DB aperto in sola lettura e condiviso tra le sessioni.

COS'E' UNA "MACCHINA" MASCHIO

Il portale organizza i cataloghi per linea > categoria > modello >
release, ma il "modello" del portale e' spesso un contenitore ("ENTRY",
"Applications") e la release e' un'EDIZIONE di un catalogo ("SP.MANUAL
ENTRY 120" 2023-08, "Cat. ricambi ENTRY 120" 2011-02...). Per il cliente
la macchina e' "Entry 120": quindi qui una macchina e' l'insieme delle
release con lo stesso nome una volta tolti il prefisso del documento
("SPARE PARTS", "LIBRETTO RICAMBI", "SP.MANUAL"...) e la data
(nome_macchina). La ricerca ricambi lavora su tutte le edizioni insieme
(vedi ricerca.py). L'id della macchina e' l'id della sua release piu'
vecchia: stabile finche' il portale non la rimuove.

Il portale non lega le edizioni alle matricole: la matricola del cliente
qui non filtra nulla (l'articolo dice in quali edizioni compare il pezzo).
"""

import logging
import re
import sqlite3
import threading
from pathlib import Path

from ..base import Fornitore
from .. import ricerca as motore_ricerca
from ..macchine import cerca_per_nome, parole_nome
from ..testo import piu_simili
from .db import DEFAULT_PATH, Db
from . import ricerca

log = logging.getLogger("maschio")

MAX_CANDIDATE = 12
MAX_SOSTITUZIONI = 10        # anelli di una catena di sostituti, contro i cicli

_PAROLE_MARCA = {"maschio", "gaspardo", "mg"}

# Segnaposto del portale al posto del codice sostitutivo (ricambi.nota_sostituzione)
NOTE_SOSTITUZIONE = {
    "NONE": "nessun sostituto indicato",
    "PHASED OUT": "in esaurimento",
    "PHASE OUT": "in esaurimento",
    "MORE": "piu' codici sostitutivi possibili: da verificare col magazzino",
    "SEE NOTES": "vedere le note del catalogo",
    "SERIAL": "il sostituto dipende dalla matricola della macchina",
    "DISMISSED": "codice dismesso",
}


# --------------------------------------------------- nome della macchina
_PREFISSO = re.compile(r"""^[\s">]*(?:
    SPA?RE?\s*PAR?T?S?\s*(?:CATALOG(?:UE)?|LIST|BOOK)?:?
  | SP\.?\s*(?:PARTS?|PAR|MANUAL|CAT)\.?
  | S\.\s*P\.?
  | CAT(?:ALOG(?:O)?)?\.?\s*RIC(?:AMBI)?\.?
  | LIBR(?:ETTO)?\.?\s*(?:RICAM(?:BI)?|RIC|PARTI)\.?
  | MANUALE\s*RICAMBI
  | CARTE\s*PIESE\s*(?:DE\s*)?SCHIMB
  | LIBR(?:ETTO)?\.?\s*ISTR(?:UZ(?:IONI)?)?\.?(?:\s*E\s*RIC(?:AMBI)?\.?|\s*/\s*RICAMBI|\s*RIC\.?)?
  | LIBRETTO\s*(?:USO|MONT)\.?
  | OP(?:ERAT)?\.?\s*MAN(?:UAL)?\.?
  | RICAMBI
)[\s.:/-]*""", re.X)
_CODA = re.compile(r"""[\s>´"']+$|\s+(?:19|20)\d\d(?:-\d\d)?$|\s+\((?:19|20)\d\d\)$""")


def nome_macchina(descrizione):
    """'SP.MANUAL ENTRY 120 2019' -> 'ENTRY 120',
    'SPARE PARTS  PUMA 2   >' -> 'PUMA 2'."""
    t = re.sub(r"\s+", " ", (descrizione or "").upper()).strip()
    t = _PREFISSO.sub("", t)
    prima = None
    while prima != t:
        prima, t = t, _CODA.sub("", t).strip()
    return t or (descrizione or "").strip()


# ------------------------------------------------------------ DB e indice
class DbLettura(Db):
    """Come Db, ma in sola lettura e senza SCHEMA/ALTER: il bot non deve
    mai scrivere nel catalogo (vedi carraro/adapter.py)."""

    def __init__(self, path=DEFAULT_PATH):
        self.path = path
        self._lk = threading.RLock()
        uri = Path(path).resolve().as_uri() + "?mode=ro"
        self.con = sqlite3.connect(uri, uri=True, check_same_thread=False,
                                   timeout=60)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA busy_timeout=60000")


_DB = {}
_INDICE = {}
_LK = threading.Lock()


def apri_db(path=DEFAULT_PATH):
    with _LK:
        if path not in _DB:
            _DB[path] = DbLettura(path)
        return _DB[path]


def macchine(db):
    """Indice delle macchine (una volta per processo: e' anagrafica, cambia
    solo con un nuovo download). {'elenco': [...], 'per_id': {id: m}}."""
    with _LK:
        if db.path in _INDICE:
            return _INDICE[db.path]

    release = db.query("""
        SELECT r.id, r.descrizione, r.data
        FROM release r
        WHERE EXISTS (SELECT 1 FROM tavole t JOIN posizioni p ON p.tavola = t.id
                      WHERE t.release = r.id)
        ORDER BY r.id""")
    legami = {}
    for l in db.query("""
            SELECT rm.release, m.nome AS modello, c.nome AS categoria, li.nome AS linea
            FROM release_modello rm
            LEFT JOIN modelli m   ON m.linea = rm.linea AND m.categoria = rm.categoria
                                 AND m.id = rm.modello
            LEFT JOIN categorie c ON c.linea = rm.linea AND c.id = rm.categoria
            LEFT JOIN linee li    ON li.id = rm.linea"""):
        legami.setdefault(l["release"], []).append(l)

    gruppi = {}
    for r in release:
        nome = nome_macchina(r["descrizione"])
        chiave = " ".join(parole_nome(nome)) or nome
        g = gruppi.setdefault(chiave, {"id": str(r["id"]), "nome": nome,
                                       "release": [], "edizioni": set(),
                                       "modelli": set(), "categorie": set()})
        g["release"].append(r["id"])
        if r["data"]:
            g["edizioni"].add(r["data"])
        for l in legami.get(r["id"], []):
            if l["modello"]:
                g["modelli"].add(l["modello"])
            if l["categoria"]:
                g["categorie"].add(l["categoria"])

    elenco = []
    for g in gruppi.values():
        g["edizioni"] = sorted(g["edizioni"])
        g["modelli"] = sorted(g["modelli"])
        g["categorie"] = sorted(g["categorie"])
        g["esteso"] = " ".join([g["nome"], *g["modelli"]])
        elenco.append(g)
    indice = {"elenco": elenco, "per_id": {g["id"]: g for g in elenco}}
    with _LK:
        _INDICE[db.path] = indice
    return indice


def _etichetta(m):
    """'Maschio Gaspardo ENTRY 120 (Precisione)'."""
    cat = f" ({', '.join(m['categorie'][:2])})" if m["categorie"] else ""
    return f"Maschio Gaspardo {m['nome']}{cat}"


def _edizioni(m):
    e = m["edizioni"]
    if not e:
        return ""
    return e[0] if len(e) == 1 else f"{e[0]} -> {e[-1]} ({len(e)} edizioni)"


# ------------------------------------------------------------- fornitore
class FornitoreMaschio(Fornitore):
    marca = "maschio"
    etichetta = "Maschio Gaspardo"
    alias = ("maschio", "gaspardo", "maschio gaspardo", "maschio-gaspardo",
             "maschiogaspardo")

    def __init__(self, db_path=None):
        self.db_path = db_path or DEFAULT_PATH
        self.macchina = None        # voce dell'indice
        self.nome_macchina = None

    @property
    def db(self):
        return apri_db(self.db_path)

    def disponibile(self):
        try:
            return bool(macchine(self.db)["elenco"])
        except Exception:
            log.exception("Maschio: catalogo non disponibile")
            return False

    def _reset(self):
        self.macchina = self.nome_macchina = None

    # ------------------------------------------------- ricerca macchina
    def trova_macchina(self, marca=None, modello=None, matricola=None,
                       marca_certa=False, **kwargs):
        self._reset()
        if not modello:
            return {"marca": self.marca, "trovato": False,
                    "messaggio": "Per Maschio Gaspardo serve il nome della "
                                 "macchina (es. 'Entry 120', 'Pinta', "
                                 "'Corazza 250')."}
        try:
            elenco = macchine(self.db)["elenco"]
        except Exception:
            log.exception("Maschio: catalogo non leggibile")
            return {"marca": self.marca, "trovato": False,
                    "errore": "catalogo_non_disponibile",
                    "messaggio": "Il catalogo Maschio Gaspardo non e' consultabile "
                                 "in questo momento: dillo al cliente, NON dire "
                                 "che la macchina non esiste."}

        candidate = cerca_per_nome(modello, elenco, nome=lambda m: m["nome"],
                                   testo_esteso=lambda m: m["esteso"],
                                   ignora=_PAROLE_MARCA)
        if not candidate:
            simili = []
            if marca_certa:     # vedi carraro/adapter.py: niente "forse intendevi"
                simili = piu_simili(modello, elenco, soglia=0.6,   # su marche non dette
                                    massimo=MAX_CANDIDATE, chiave=lambda m: m["nome"])
            if not simili:
                return {"marca": self.marca, "trovato": False,
                        "messaggio": f"Nessuna macchina Maschio Gaspardo per '{modello}'."}
            return {"marca": self.marca, "trovato": True,
                    "richiede_conferma": True,
                    "interpretazione": (
                        f"Nessuna macchina Maschio Gaspardo corrisponde esattamente "
                        f"a '{modello}': le candidate proposte sono le piu' simili "
                        f"per nome (possibile refuso di battitura). Dillo al "
                        f"cliente e chiedi conferma prima di proseguire."),
                    "candidate": [self._candidata(m) for m in simili],
                    "totale_candidate": len(simili)}

        if len(candidate) == 1 and (marca_certa or marca):
            self._apri(candidate[0])
            return {"marca": self.marca, "trovato": True,
                    "selezionata": self.nome_macchina,
                    "richiede_conferma": False,
                    "edizioni_catalogo": _edizioni(candidate[0])}

        return {"marca": self.marca, "trovato": True, "richiede_conferma": True,
                "candidate": [self._candidata(m) for m in candidate[:MAX_CANDIDATE]],
                "totale_candidate": len(candidate)}

    def _candidata(self, m):
        return {"id": m["id"], "nome": _etichetta(m),
                "edizioni_catalogo": _edizioni(m)}

    def scegli(self, id_macchina):
        m = macchine(self.db)["per_id"].get(str(id_macchina).strip())
        if m is None:
            return {"errore": f"id macchina non valido: {id_macchina}"}
        self._apri(m)
        return {"marca": self.marca, "selezionata": self.nome_macchina}

    def _apri(self, m):
        self.macchina = m
        self.nome_macchina = _etichetta(m)

    # ------------------------------------------------- ricerca ricambio
    def cerca_ricambio(self, testo, modello=None, matricola=None, **kwargs):
        if not self.macchina:
            return {"errore": "Prima individua la macchina con trova_macchina."}
        m = self.macchina
        righe = ricerca.cerca(self.db, m["id"], m["release"], testo)
        if not righe:
            return {"marca": self.marca, "macchina": self.nome_macchina,
                    "blocchi": [],
                    "messaggio": f"Nessun ricambio Maschio Gaspardo per '{testo}' "
                                 f"su {self.nome_macchina}."}
        esito = motore_ricerca.componi_blocchi(
            righe,
            lambda tavola: ricerca.pezzi_tavola(self.db, m["id"], m["release"], tavola),
            self._articolo)
        out = {"marca": self.marca, "macchina": self.nome_macchina,
               "ambiguo": False, **esito}
        if len(m["edizioni"]) > 1:
            out["nota_edizioni"] = (
                f"Risultati da {len(m['edizioni'])} edizioni del catalogo "
                f"({m['edizioni'][0]} -> {m['edizioni'][-1]}). Se un articolo ha "
                f"'edizioni', vale solo per le macchine di quelle edizioni: chiedi "
                f"al cliente l'anno della macchina se ci sono piu' alternative.")
        return out

    def _articolo(self, r):
        art = {
            "posizione": r["posizione"] or "",
            "codice": r["codice"],
            "descrizione": r["descrizione"] or "",
            "prezzo": None,
            "quantita": None,
            "applicabile_a": [],
        }
        # la descrizione abbreviata del portale, se l'espansione l'ha cambiata
        originale = " ".join((r["descrizione_catalogo"] or "").rstrip(" >").split())
        if originale and originale.upper() != art["descrizione"]:
            art["descrizione_catalogo"] = originale
        if r.get("trovato_come"):
            art["trovato_come"] = r["trovato_come"]
        if r["edizioni"]:
            art["edizioni"] = r["edizioni"]
        if r["dismesso"]:
            art["stato"] = "dismesso"
        nuovi = self._sostituti(r["codice"], r["sostituito_da"])
        if nuovi:
            art["sostituito_da"] = nuovi
        nota = (r["nota_sostituzione"] or "").strip().upper()
        if nota and nota != "DISMISSED":
            art["nota_sostituzione"] = NOTE_SOSTITUZIONE.get(nota, nota.lower())
        return art

    def _sostituti(self, codice, sostituito_da):
        """Segue la catena dei sostituti fino all'ultimo codice (A -> B -> C
        restituisce C, con la sua descrizione). Il portale indica un solo
        sostituto per codice."""
        visti, attuale = {codice}, sostituito_da
        ultimo = None
        for _ in range(MAX_SOSTITUZIONI):
            if not attuale or attuale in visti:
                break
            visti.add(attuale)
            riga = self.db.one(
                "SELECT descrizione, sostituito_da FROM ricambi WHERE codice = ?",
                (attuale,))
            ultimo = {"codice": attuale,
                      "descrizione": ricerca.arricchimento.espandi(
                          riga["descrizione"]) if riga else ""}
            attuale = riga["sostituito_da"] if riga else None
        return [ultimo] if ultimo else []

"""Adatta il catalogo Antonio Carraro (carraro.db) all'interfaccia comune
dei fornitori. Costruito sul modello di fornitori/sdf/adapter.py, con una
differenza di fondo: il catalogo Carraro e' scaricato PER INTERO in
anticipo (fornitori/carraro/scarica_tutto.py), quindi qui non c'e' nessun
download in tempo reale, nessun portale da interrogare e nessuno stato di
"preparazione":

  1. trova_macchina  -> ricerca del modello nell'elenco locale (prodotti)
  2. scegli          -> fissa la macchina
  3. cerca_ricambio  -> motore di ricerca comune sulle righe del modello

Il DB si apre in SOLA LETTURA e una volta sola per processo (_DB): le
istanze FornitoreCarraro sono una per sessione (tengono la macchina
scelta, vedi CLAUDE.md) ma condividono la connessione, come SDF condivide
crawl e cache. La sola lettura garantisce anche che il bot non tocchi mai
il DB mentre scarica_tutto.py lo aggiorna.
"""

import logging
import sqlite3
import threading
from pathlib import Path

from ..base import Fornitore
from .. import ricerca as motore_ricerca
from ..macchine import cerca_per_nome
from ..testo import piu_simili
from .db import DEFAULT_PATH, Db, dentro_intervallo
from . import ricerca

log = logging.getLogger("carraro")

MAX_CANDIDATE = 12
SITO = "https://ricambinet.antoniocarraro.it"

# parole che il modello LLM a volte ripete dentro 'modello' ("Carraro
# Tigre 3100"): non distinguono un modello dall'altro
_PAROLE_MARCA = {"antonio", "carraro", "ac"}


class DbLettura(Db):
    """Come Db (stesse letture: sostituzione, descrizione_codice...), ma
    aperto in sola lettura e senza eseguire lo SCHEMA: il bot non deve
    mai scrivere nel catalogo."""

    def __init__(self, path=DEFAULT_PATH):
        self.path = path
        self._lk = threading.RLock()
        uri = Path(path).resolve().as_uri() + "?mode=ro"
        self.con = sqlite3.connect(uri, uri=True, check_same_thread=False,
                                   timeout=30)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA busy_timeout=30000")


_DB = {}
_DB_LK = threading.Lock()
_PRODOTTI = {}          # path -> elenco prodotti (anagrafica: cambia solo col download)


def apri_db(path=DEFAULT_PATH):
    with _DB_LK:
        if path not in _DB:
            _DB[path] = DbLettura(path)
        return _DB[path]


def _prodotti(db):
    """Prodotti consultabili: con tavole scaricate o con un PDF allegato."""
    with _DB_LK:
        if db.path in _PRODOTTI:
            return _PRODOTTI[db.path]
    righe = [dict(r) for r in db.query("""
        SELECT p.url, p.sezione, p.categoria, p.nome, p.nome_completo, p.tipo,
               p.matricola_da, p.matricola_a
        FROM prodotti p
        WHERE EXISTS (SELECT 1 FROM prodotto_tavola pt
                      WHERE pt.prodotto = p.url AND pt.scaricata_il IS NOT NULL)
           OR EXISTS (SELECT 1 FROM allegati a WHERE a.prodotto = p.url)
        ORDER BY p.sezione, p.categoria, p.nome""")]
    with _DB_LK:
        _PRODOTTI[db.path] = righe
    return righe


def _nome(p):
    return p["nome_completo"] or p["nome"]


def _etichetta(p):
    """'Antonio Carraro TIGRE (17) (3100-3400) - Tigre 3100'."""
    cat = p["categoria"] or ""
    nome = _nome(p)
    if cat and cat.lower() not in nome.lower():
        return f"Antonio Carraro {cat} - {nome}"
    return f"Antonio Carraro {nome}"


class FornitoreCarraro(Fornitore):
    marca = "carraro"
    etichetta = "Antonio Carraro"
    # solo 'carraro' per scelta dell'utente: "Carraro" e' anche la marca
    # degli assali montati su trattori di altre marche, decisione rimandata
    # all'azienda (vedi memoria del progetto)
    alias = ("carraro",)

    def __init__(self, db_path=None):
        self.db_path = db_path or DEFAULT_PATH
        self.prodotto = None
        self.nome_macchina = None

    @property
    def db(self):
        return apri_db(self.db_path)

    # ------------------------------------------------------------- stato
    def disponibile(self):
        try:
            return bool(_prodotti(self.db))
        except Exception:
            log.exception("Carraro: catalogo non disponibile")
            return False

    def _reset(self):
        self.prodotto = self.nome_macchina = None

    # ------------------------------------------------- ricerca macchina
    def trova_macchina(self, marca=None, modello=None, matricola=None,
                       marca_certa=False, **kwargs):
        self._reset()
        if not modello:
            return {"marca": self.marca, "trovato": False,
                    "messaggio": "Per Antonio Carraro serve il nome del modello "
                                 "(es. 'Tigre 3100', 'TGF 10900 R'): la sola "
                                 "matricola non basta a identificarlo."}
        try:
            prodotti = _prodotti(self.db)
        except Exception:
            log.exception("Carraro: catalogo non leggibile")
            return {"marca": self.marca, "trovato": False,
                    "errore": "catalogo_non_disponibile",
                    "messaggio": "Il catalogo Antonio Carraro non e' consultabile "
                                 "in questo momento: dillo al cliente, NON dire "
                                 "che il modello non esiste."}

        # prima i trattori/motori veri, poi kit e attrezzi (che hanno spesso
        # lo stesso nome della serie, "Serie Tony (06-07)")
        candidate = []
        for gruppo in ([p for p in prodotti if p["tipo"] == "modello"],
                       [p for p in prodotti if p["tipo"] != "modello"]):
            candidate = cerca_per_nome(
                modello, gruppo, nome=_nome,
                testo_esteso=lambda p: f"{p['categoria'] or ''} {_nome(p)}",
                ignora=_PAROLE_MARCA)
            if candidate:
                break

        if not candidate:
            # refuso di battitura: solo se il cliente ha detto la marca,
            # altrimenti a ogni modello di un'altra marca risponderebbe
            # "forse intendevi..." anche Carraro
            simili = []
            if marca_certa:
                simili = piu_simili(modello, prodotti, soglia=0.6,
                                    massimo=MAX_CANDIDATE, chiave=_nome)
            if not simili:
                return {"marca": self.marca, "trovato": False,
                        "messaggio": f"Nessun modello Antonio Carraro per '{modello}'."}
            return {"marca": self.marca, "trovato": True,
                    "richiede_conferma": True,
                    "interpretazione": (
                        f"Nessun modello Antonio Carraro corrisponde esattamente "
                        f"a '{modello}': le candidate proposte sono le piu' simili "
                        f"per nome (possibile refuso di battitura). Dillo al "
                        f"cliente e chiedi conferma prima di proseguire."),
                    "candidate": [self._candidata(p) for p in simili],
                    "totale_candidate": len(simili)}

        nota_matricola = None
        if matricola and len(candidate) > 1:
            con_intervallo = [p for p in candidate
                              if p["matricola_da"] or p["matricola_a"]]
            dentro = [p for p in con_intervallo
                      if dentro_intervallo(matricola, p["matricola_da"], p["matricola_a"])]
            if con_intervallo and dentro:
                candidate = dentro
            elif con_intervallo:
                nota_matricola = (f"La matricola {matricola} non cade negli "
                                  f"intervalli dei modelli trovati: verificala "
                                  f"con il cliente.")

        if len(candidate) == 1 and (marca_certa or marca):
            self._apri(candidate[0])
            return {"marca": self.marca, "trovato": True,
                    "selezionata": self.nome_macchina,
                    "richiede_conferma": False}

        out = {"marca": self.marca, "trovato": True, "richiede_conferma": True,
               "candidate": [self._candidata(p) for p in candidate[:MAX_CANDIDATE]],
               "totale_candidate": len(candidate)}
        if nota_matricola:
            out["nota_matricola"] = nota_matricola
        return out

    def _candidata(self, p):
        return {"id": p["url"], "nome": _etichetta(p),
                "matricola_da": p["matricola_da"] or "",
                "matricola_a": p["matricola_a"] or ""}

    def scegli(self, id_macchina):
        p = next((p for p in _prodotti(self.db) if p["url"] == id_macchina), None)
        if p is None:
            return {"errore": f"id macchina non valido: {id_macchina}"}
        self._apri(p)
        return {"marca": self.marca, "selezionata": self.nome_macchina}

    def _apri(self, p):
        self.prodotto = p["url"]
        self.nome_macchina = _etichetta(p)

    # ------------------------------------------------- ricerca ricambio
    def cerca_ricambio(self, testo, modello=None, matricola=None, **kwargs):
        if not self.prodotto:
            return {"errore": "Prima individua la macchina con trova_macchina."}

        if self.db.solo_pdf(self.prodotto):
            return self._solo_pdf()

        righe = ricerca.cerca(self.db, self.prodotto, testo, limit=200)
        if matricola:
            righe = [r for r in righe
                     if dentro_intervallo(matricola, r["pt_da"], r["pt_a"])
                     and dentro_intervallo(matricola, r["matricola_da"], r["matricola_a"])]
        righe = righe[:60]
        if not righe:
            return {"marca": self.marca, "macchina": self.nome_macchina,
                    "blocchi": [],
                    "messaggio": f"Nessun ricambio Antonio Carraro per '{testo}' "
                                 f"su {self.nome_macchina}."}

        esito = motore_ricerca.componi_blocchi(righe, self._pezzi_tavola,
                                               self._articolo)
        return {"marca": self.marca, "macchina": self.nome_macchina,
                "ambiguo": False, **esito}

    def _solo_pdf(self):
        documenti = [{"nome": a["nome"], "url": SITO + a["url"],
                      "dimensione": a["dimensione"], "nota": a["nota"] or ""}
                     for a in self.db.allegati(self.prodotto)]
        return {"marca": self.marca, "macchina": self.nome_macchina,
                "blocchi": [], "solo_pdf": True, "documenti": documenti,
                "messaggio": ("Per questo prodotto il catalogo Antonio Carraro "
                              "non ha tavole consultabili, solo il catalogo PDF "
                              "indicato in 'documenti': non posso cercarci dentro. "
                              "Dillo al cliente e riporta l'eventuale nota per "
                              "ordinare (es. prefisso da aggiungere al codice).")}

    def _pezzi_tavola(self, tavola):
        return self.db.query(
            """SELECT codice, descrizione, posizione, quantita
               FROM righe WHERE prodotto = ? AND tavola = ? ORDER BY ordine""",
            (self.prodotto, tavola))

    def _articolo(self, r):
        art = {
            "posizione": r["posizione"] or "",
            "codice": r["codice"],
            "descrizione": r["descrizione"] or "",
            "prezzo": None,
            "quantita": r["quantita"],
            "applicabile_a": [],
        }
        if r.get("trovato_come"):
            art["trovato_come"] = r["trovato_come"]
        matricole = ricerca.intervallo(r["matricola_da"], r["matricola_a"])
        if matricole:
            art["matricole"] = matricole
        note = " - ".join(x for x in (r["nota"], r["info"]) if x)
        if note:
            art["nota"] = note
        if not r["fornibile"]:
            art["stato"] = "non fornibile"

        sost = self.db.sostituzione(r["codice"])
        if sost["sostituito"]:
            nuovi = [{"codice": c, "descrizione": self.db.descrizione_codice(c) or ""}
                     for c in sost["attuali"] if c != r["codice"]]
            if nuovi:
                art["sostituito_da"] = nuovi
            if sost["segnaposto"]:
                # 00000000 "Non fornibile", 00000002 "Vedere tavola", OLD-...:
                # non sono codici da ordinare
                art["nota_sostituzione"] = "; ".join(
                    d or c for c, d in sost["segnaposto"])
                if not sost["attuali"]:
                    art["stato"] = "non fornibile"
        return art

"""
Riconoscimento del nome macchina su un elenco LOCALE di modelli, comune
alle marche il cui catalogo sta tutto in un DB scaricato (Carraro,
Maschio, in futuro Goldoni).

SDF non lo usa: li' la ricerca del modello la fa il portale
(cric/models/search). Qui invece l'elenco dei modelli e' nel DB, e serve
un criterio che si comporti allo stesso modo:

  1. ogni parola scritta dal cliente deve comparire nel nome del modello
     ("tigre 3100" -> "Tigre 3100", "TIGRE 3100 (MY 07) (2400 rpm)", non
     "Tigre 3400"); i NUMERI devono essere uguali (3100 non e' 31000), le
     parole di almeno 3 lettere possono essere l'inizio di una parola del
     nome ("ergi" -> "ergit", "super" -> "supertigre": vedi _corrisponde);
  2. prima i modelli in cui le parole stanno nel NOME, poi quelli in cui
     stanno nel nome piu' la serie/categoria (testo_esteso);
  3. tra i risultati, prima i nomi con meno parole in piu' (il piu'
     vicino a quanto scritto);
  4. se non corrisponde nulla, il chiamante puo' ripiegare su
     testo.piu_simili (refusi), chiedendo sempre conferma.

Cifre e lettere attaccate si separano ("10900sr" -> "10900 sr"), come fa
SDF per la ricerca sul portale.
"""
import re

from .testo import senza_accenti

_SEPARA_NUM_LETT = re.compile(r"(?<=[0-9])(?=[a-z])|(?<=[a-z])(?=[0-9])")


def parole_nome(testo, ignora=()):
    """'Tony 10900SR (06)' -> ['tony', '10900', 'sr', '06']."""
    t = senza_accenti(testo or "").lower()
    t = _SEPARA_NUM_LETT.sub(" ", t)
    return [w for w in re.findall(r"[a-z0-9]+", t) if w not in ignora]


def _corrisponde(w, parole, prefisso):
    if w in parole:
        return True
    if not prefisso or w.isdigit() or len(w) < 3:
        return False
    return any(p.startswith(w) and not p.isdigit() for p in parole)


def cerca_per_nome(richiesta, voci, nome, testo_esteso=None, ignora=()):
    """Voci (dict qualsiasi) che corrispondono alla richiesta del cliente.

    nome(voce)          -> testo del nome del modello
    testo_esteso(voce)  -> nome + serie/categoria (facoltativo)
    ignora              parole da non considerare (es. il nome della
                        marca, che il modello LLM a volte ripete dentro
                        'modello': "Carraro Tigre 3100")

    Restituisce la lista ordinata (puo' essere vuota)."""
    cercate = parole_nome(richiesta, ignora)
    if not cercate:
        return []

    # livelli, dal piu' stretto: parole intere nel nome, prefissi nel nome,
    # parole intere nel testo esteso, prefissi nel testo esteso. Vince il
    # primo livello non vuoto: "tigre 3100" deve dare i Tigre 3100, non
    # anche i Tigrecar 3100 (che sarebbero solo un prefisso).
    livelli = [[], [], [], []]
    for v in voci:
        pn = set(parole_nome(nome(v)))
        pe = set(parole_nome(testo_esteso(v))) if testo_esteso else set()
        for i, (parole, prefisso) in enumerate(
                ((pn, False), (pn, True), (pe, False), (pe, True))):
            if parole and all(_corrisponde(w, parole, prefisso) for w in cercate):
                livelli[i].append((len(parole), v))
                break

    scelte = next((l for l in livelli if l), [])
    scelte.sort(key=lambda x: x[0])
    return [v for _, v in scelte]

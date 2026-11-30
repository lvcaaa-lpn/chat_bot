"""
Arricchimento proprio del catalogo Maschio Gaspardo, in aggiunta al
vocabolario comune (fornitori/arricchimento.py). Scritto a mano.

Il problema principale di Maschio non sono i sinonimi ma le ABBREVIAZIONI:
l'anagrafica del portale ha descrizioni troncate a ~30 caratteri
("ROS.G 10,5X19X3 FLZNNC", "CUSC.D50 D90 T24,75 32210", "ANELLO T.AS
40X90X7", "ING.M8 H1S DIN71412"). Senza espanderle la ricerca comune non
riconosce il tipo del pezzo (~40% delle righe senza regola, contro il 20%
di Carraro). Quindi:

  1. espandi(descrizione): riscrive le abbreviazioni per esteso
     ("ROSETTA G 10,5X19X3 FLZNNC"). La usa ricerca.py su ogni riga
     prima di preparare il catalogo; la descrizione originale resta
     nell'articolo come 'descrizione_catalogo'.
  2. REGOLE / CONCETTI: come per le altre marche, provati prima di quelli
     comuni. I concetti nuovi sono pezzi di attrezzature (zappe, coltelli,
     denti, raschiatori...) che sui trattori SDF non c'erano.

Il significato delle abbreviazioni e' ricavato leggendo campioni di
descrizioni reali di maschio.db (novembre 2026). Quelle ambigue sono
espanse solo in testa alla descrizione (TESTA) o con una regola di
contesto (PREFISSI), oppure lasciate come sono: meglio una parola non
espansa che una espansa male.

Per vedere cosa resta scoperto:
  ./venv/Scripts/python.exe -m fornitori.maschio.ricerca --senza-regola
"""
import re

# --- 1. abbreviazioni -------------------------------------------------

# (regex sulla descrizione in maiuscolo, sostituzione): solo in testa,
# provate in ordine, dove il significato dipende da cio' che segue
PREFISSI = [
    (r"^ANEL(?:LO)?\.?\s*E\.\s*", "ANELLO ELASTICO "),
    (r"^ANEL(?:LO)?\.?\s*T(?:EN)?(?:\.|\s)(?:\s*AS?\b\.?)?\s*", "ANELLO TENUTA "),
    (r"^ANEL(?:LO)?\.?\s*OR\b", "ANELLO OR"),
    (r"^ANEL(?:LO)?\.?\s*D'?\s?ARR\.?", "ANELLO ARRESTO"),
    (r"^ANEL(?:LO)?\.?\s*SPALL?(?:AMENTO)?\.?", "ANELLO SPALLAMENTO "),
    # "ING.M8 H1S DIN71412" e' un ingrassatore, "ING Z=16/26 ISO12B-1" un
    # ingranaggio (pignone per catena)
    (r"^ING\.?\s*(?=M\s?\d)", "INGRASSATORE "),
    (r"^ING\b\.?", "INGRANAGGIO "),
    # tubi idraulici flessibili: "TG 3/8 2SC FL12", "TR 2SN 1/4 FD1/4"
    (r"^T[GR]\b\.?", "TUBO FLESSIBILE "),
    (r"^ET\b\.?", "ETICHETTA "),
    (r"^SUP\b\.?", "SUPPORTO "),
    (r"^CAV\b\.?", "CAVALLOTTO "),
    (r"^DIST\b\.?", "DISTANZIALE "),
    (r"^LAM\b\.?", "LAMIERA "),
    (r"^RID\b\.?", "RIDUZIONE "),
    # in mezzo alla descrizione "CIL" e' spesso "cilindrico" (NIPPLO CIL.CIL.)
    (r"^CIL\b\.?", "CILINDRO "),
    (r"^MOL\.?\s*T(?:\.|\s)", "MOLLA A TAZZA "),
    (r"^MOL\b\.?", "MOLLA "),
    (r"^SOST\.?\s*(?!DA\b)", "SOSTEGNO "),
]

# "ASS.TUBO DISCESA SEME": il pezzo e' il tubo, "assieme" dice solo che e'
# un gruppo montato. La parola va in fondo, tra parentesi, cosi' il tipo
# del pezzo (ricerca.tipo_di) resta "tubo" ma "assieme" si trova ancora.
GRUPPI = [
    (r"^ASS(?:IEME)?\b\.?\s*", "ASSIEME"),
    (r"^MONT\b\.?\s*", "MONTATO"),
    (r"^COMP\b\.?\s*", "COMPLETO"),
]

# parola abbreviata -> per esteso, in qualunque punto della descrizione
PAROLE = {
    "ROS": "ROSETTA", "ROND": "RONDELLA", "DAD": "DADO",
    "CUSC": "CUSCINETTO", "CUSCINET": "CUSCINETTO",
    "INGR": "INGRANAGGIO", "INGRAN": "INGRANAGGIO", "PIGN": "PIGNONE",
    "SPES": "SPESSORE", "DISTANZ": "DISTANZIALE",
    "ANEL": "ANELLO", "GUARN": "GUARNIZIONE",
    "RACC": "RACCORDO", "TUB": "TUBO", "MANIC": "MANICOTTO",
    "SUPP": "SUPPORTO", "BOC": "BOCCOLA", "BOCC": "BOCCOLA", "PERN": "PERNO",
    "FLANG": "FLANGIA", "GHIER": "GHIERA", "MOZ": "MOZZO",
    "ALB": "ALBERO", "CARD": "CARDANICO", "SEMIAS": "SEMIASSE",
    "PIST": "PISTONE", "VALV": "VALVOLA", "FILTR": "FILTRO",
    "MOT": "MOTORE", "IDR": "IDRAULICO", "SERBAT": "SERBATOIO",
    "LEV": "LEVA", "ATT": "ATTACCO", "PROT": "PROTEZIONE",
    "ZAP": "ZAPPA", "COLT": "COLTELLO", "COLTEL": "COLTELLO",
    "RASCH": "RASCHIATORE",
    "DECAL": "DECALCOMANIA", "ETICH": "ETICHETTA", "TARGH": "TARGHETTA",
    "CATARIFR": "CATARIFRANGENTE", "CAPPUC": "CAPPUCCIO",
    "CABL": "CABLAGGIO", "CONN": "CONNETTORE", "ELETTR": "ELETTRICO",
    "POST": "POSTERIORE", "ANT": "ANTERIORE", "ANTE": "ANTERIORE",
    "INF": "INFERIORE", "LAT": "LATERALE", "INT": "INTERNO", "EST": "ESTERNO",
    "CENTR": "CENTRALE", "COMPL": "COMPLETO", "OSCILL": "OSCILLANTE",
    "TRASM": "TRASMISSIONE", "TEL": "TELAIO", "RUL": "RULLO", "RUOT": "RUOTA",
    "DISTR": "DISTRIBUTORE", "SEGNAF": "SEGNAFILE", "SALD": "SALDATO",
    "REG": "REGOLAZIONE",
}

_PREFISSI = [(re.compile(r), s) for r, s in PREFISSI]
_GRUPPI = [(re.compile(r), s) for r, s in GRUPPI]
_PAROLA = re.compile(r"(?<![A-Z0-9])([A-Z]+)\.?")


def _parola(m):
    p = PAROLE.get(m.group(1))
    return f"{p} " if p else m.group(0)


def espandi(descrizione):
    """'ROS.G 10,5X19X3 ZN  >' -> 'ROSETTA G 10,5X19X3 ZN'.
    Il '>' finale e' un segno del portale (descrizione troncata)."""
    t = re.sub(r"\s+", " ", (descrizione or "").upper()).strip().rstrip(">").strip()
    if not t:
        return ""
    gruppo = None
    for rx, nome in _GRUPPI:
        if rx.search(t):
            t, gruppo = rx.sub("", t, count=1), nome
            break
    for rx, sost in _PREFISSI:
        if rx.search(t):
            t = rx.sub(sost, t, count=1)
            break
    t = _PAROLA.sub(_parola, t)
    t = re.sub(r"\s+", " ", t).strip()
    if gruppo:
        t = f"{t} ({gruppo})"
    return t


# --- 2. concetti e regole ---------------------------------------------

# pezzi di attrezzature che il vocabolario comune (nato sui trattori) non ha
CONCETTI = {
    "zappa": ("zappa (coltello della zappatrice)",
              "zappe; zappetta; coltello zappatrice; coltelli zappatrice; lama zappatrice; "
              "coltelli fresa; lame fresa; zappa fresa", "", "zappatrice fresa"),
    "coltello": ("coltello", "coltelli; lama; lame; coltello trincia; lama trincia; "
                 "coltello falciatrice", "", ""),
    "dente": ("dente", "denti; dente erpice; denti erpice; punta; dente del rotore", "", "erpice"),
    "raschiatore": ("raschiatore", "raschietto; raschietti; raschiaterra; pulitore; "
                    "pulitore del rullo; raschiatore rullo", "", "rullo"),
    "tendicatena": ("tendicatena", "tenditore catena; tendi catena; pattino tendicatena",
                    "", "catena"),
    "vomere": ("vomere", "vomeri; versoio; punta dell'aratro", "", "aratro"),
    "coclea": ("coclea", "vite senza fine; elica; coclea di carico", "", ""),
}

REGOLE = [
    (r"^zapp", "zappa"),
    (r"^coltell", "coltello"),
    (r"^dent[ei]\b", "dente"),
    (r"^raschiat|^raschiaterra|^raschietto", "raschiatore"),
    (r"^tendicatena", "tendicatena"),
    (r"^vomere", "vomere"),
    (r"^coclea", "coclea"),
    (r"^anello or\b|^o ?ring", "anello_tenuta"),
    (r"^anello arresto", "anello_elastico"),
    (r"^anello spallamento", "anello_spallamento"),
    (r"^kit guarniz", "serie_guarnizioni"),
    (r"^nipplo", "raccordo"),
    (r"^cardano|^albero cardanico", "albero_trasmissione"),
    (r"^cablaggio", "cablaggio"),
    (r"^cappuccio", "tappo"),
    (r"^catarifrangente", "catadiottro"),
    (r"^decalcomania|^etichetta", "targhetta"),
    (r"^falsa maglia|^giunzione catena", "catena"),
]

CONTESTI = []

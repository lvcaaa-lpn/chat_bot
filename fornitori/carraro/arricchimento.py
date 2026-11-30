"""
Regole di arricchimento proprie del catalogo Antonio Carraro, in aggiunta
al vocabolario comune (fornitori/arricchimento.py): vengono provate PRIMA
di quelle comuni (vedi ricerca.Vocabolario).

Scritte a mano a partire dai tipi piu' frequenti che il vocabolario
comune non copriva (VOCABOLARIO.tipi_senza_regola sulle descrizioni di
carraro.db, novembre 2026: ~20% delle righe senza regola). Si limitano a
ricondurre il lessico Carraro a concetti che esistono gia': nessun
concetto nuovo, nessun sinonimo nuovo.

Per vedere cosa resta scoperto:
  ./venv/Scripts/python.exe -m fornitori.carraro.ricerca --senza-regola
"""

REGOLE = [
    # tenute: "Anello OR 4087", "O-ring", "Anello di tenuta AS"
    (r"^anello or\b|^o ?ring", "anello_tenuta"),
    (r"^anello di tenuta", "anello_tenuta"),
    # "Anello arresto J/AS/RS/SB" = anello elastico (seeger)
    (r"^anello (di )?arresto", "anello_elastico"),
    (r"^kit guarnizioni", "serie_guarnizioni"),
    (r"^kit spessori", "rasamento"),
    # raccorderia idraulica: "Nipplo GAS", "Prolunga GAS"
    (r"^nipplo|^prolunga", "raccordo"),
    (r"^presa idraulica", "innesto_rapido"),
    (r"^pomello", "pomolo"),
    (r"^cartuccia", "filtro"),
    (r"^lampada", "lampadina"),
    (r"^antivibrante|^silent ?block", "silentblock"),
    (r"^decalcomania|^coppia adesivi", "targhetta"),
    (r"^passacavo", "passacavo"),
    (r"^clips?\b", "molletta"),
    (r"^solenoide", "bobina"),
    (r"^cardano|^albero cardanico", "albero_trasmissione"),
    (r"^cablaggio", "cablaggio"),
]

CONTESTI = []

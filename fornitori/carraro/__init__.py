"""Fornitore Antonio Carraro: catalogo scaricato per intero in carraro.db."""

from .adapter import FornitoreCarraro


def crea():
    try:
        return FornitoreCarraro()
    except Exception:
        return None

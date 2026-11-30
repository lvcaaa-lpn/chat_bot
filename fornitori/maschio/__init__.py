"""Fornitore Maschio Gaspardo: catalogo scaricato per intero in maschio.db."""

from .adapter import FornitoreMaschio


def crea():
    try:
        return FornitoreMaschio()
    except Exception:
        return None

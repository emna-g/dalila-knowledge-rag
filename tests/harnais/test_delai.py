"""Délai de réponse : prévue pour la cible (35 s, BNF2), coupée seulement à la limite dure (40 s).

python -m tests.harnais.test_delai      (graphe construit et base ; sans modèle de langue)
"""
import time
from dalila.harnais import agent as A


class _Modele:
    """Remplace le modèle : garde le délai et la borne d'écriture reçus, puis échoue (le harnais donne le repli)."""
    def __init__(self, attente=0.0):
        self.appels, self.attente = [], attente

    def __call__(self, messages, *a, **k):
        self.appels.append({"delai_s": k["delai_s"], "jetons_max": k["jetons_max"]})
        raise A.ErreurMoteur("modèle remplacé (essai)")


def _appel(agent, message="lots disponibles à Sfax"):
    m, garde = _Modele(), A.discuter
    A.discuter = m
    try:
        agent.repondre(message, lang="fr")
    finally:
        A.discuter = garde
    return m.appels[0]


def _prechauffer():
    """Graphe, modèle de recherche, base : chargés au premier message (au démarrage du service, par prechauffer)."""
    _appel(A.Agent())


def test_valeurs():
    assert (A.DELAI_CIBLE_S, A.DELAI_MAX_S) == (35.0, 40.0)
    a = A.Agent()
    assert (a.delai_s, a.delai_max_s) == (35.0, 40.0)
    assert A.Agent(delai_s=90).delai_max_s == 90   # banc d'essai (mesure) : la limite n'est jamais avant la cible


def test_appel_coupe_a_la_limite_dure():
    """L'appel au modèle n'est coupé qu'à 40 s ; l'écriture reste prévue pour 35 s."""
    c = _appel(A.Agent())
    assert 38 < c["delai_s"] <= 40, c
    assert c["jetons_max"] == A._jetons(35, 0) or c["jetons_max"] <= A.JETONS_ETAPE, c


def test_cible_depassee():
    """Cible déjà passée (longue lecture) : de quoi écrire jusqu'à la limite dure, au lieu du repli immédiat."""
    c = _appel(A.Agent(delai_s=0.01, delai_max_s=30))
    assert c["delai_s"] > 25 and c["jetons_max"] > A.JETONS_MIN, c


def test_limite_depassee():
    """Limite dure passée : repli, sans appeler le modèle."""
    m, garde = _Modele(), A.discuter
    A.discuter = m
    try:
        r = A.Agent(delai_s=0.001, delai_max_s=0.001).repondre("lots disponibles à Sfax", lang="fr")
    finally:
        A.discuter = garde
    assert r["source"] == "repli" and r["erreur"] == "délai dépassé" and not m.appels, r


if __name__ == "__main__":
    _prechauffer()
    for f in (test_valeurs, test_appel_coupe_a_la_limite_dure, test_cible_depassee, test_limite_depassee):
        t = time.time()
        f()
        print("ok", f.__name__, f"{time.time() - t:.1f} s")

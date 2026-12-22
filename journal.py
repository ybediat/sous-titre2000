"""Journal des erreurs : l'exe n'a pas de console, une erreur y passait inaperçue.

« journal_erreurs.txt », à côté de l'application. Il reste sur le PC, rien n'est envoyé."""

import sys
import threading
import traceback
from datetime import datetime

from commun import Interrompu, dossier_application

FICHIER_JOURNAL = dossier_application() / "journal_erreurs.txt"
TAILLE_MAX = 300_000        # octets : au-delà, on repart d'un fichier neuf (le précédent est gardé une fois)

_verrou = threading.Lock()  # plusieurs fils peuvent échouer en même temps
CONSOLE = True              # aussi dans la console, quand il y en a une (lancé en script)
_derniere = None            # dernière erreur écrite : la même, répétée en boucle, n'est notée qu'une fois


def noter(quoi, detail):
    """Ajoute une erreur au journal. quoi : ce que faisait l'application ; detail : une exception
    ou un texte. Ne lève jamais rien : le journal ne doit pas créer une deuxième erreur."""
    global _derniere
    if isinstance(detail, Interrompu):
        return      # « Arrêter » n'est pas une erreur
    try:
        if isinstance(detail, BaseException):
            detail = "".join(traceback.format_exception(type(detail), detail, detail.__traceback__))
        detail = str(detail).strip()
        if CONSOLE and sys.stderr is not None:
            print(f"{quoi}\n{detail}", file=sys.stderr)
        with _verrou:
            if (quoi, detail) == _derniere:
                return
            _derniere = (quoi, detail)
            if FICHIER_JOURNAL.exists() and FICHIER_JOURNAL.stat().st_size > TAILLE_MAX:
                FICHIER_JOURNAL.replace(FICHIER_JOURNAL.with_name(FICHIER_JOURNAL.stem + "_ancien.txt"))
            with open(FICHIER_JOURNAL, "a", encoding="utf-8") as f:
                f.write(f"=== {datetime.now():%d/%m/%Y %H:%M:%S} · {quoi}\n{detail}\n\n")
    except Exception:
        pass        # dossier protégé, disque plein…


def surveiller(root, prevenir):
    """Note aussi les erreurs que personne n'attrape : boutons (Tk), fils de travail, démarrage.
    prevenir(texte) : dit à l'utilisateur qu'il s'est passé quelque chose (appelé sur le fil de Tk)."""
    def bouton(genre, erreur, trace):
        noter("Erreur interne (interface)", erreur)
        try:
            prevenir(f"Erreur interne, notée dans {FICHIER_JOURNAL.name}.")
        except Exception:
            pass    # fenêtre en cours de fermeture

    def fil(infos):
        if infos.exc_value is not None:
            noter("Erreur interne (fil de travail)", infos.exc_value)

    root.report_callback_exception = bouton
    threading.excepthook = fil
    sys.excepthook = lambda genre, erreur, trace: noter("Erreur interne", erreur)

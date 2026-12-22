"""Tests automatiques : lancer_tests.bat (Windows) ou ./lancer_tests.sh (Linux).
Rien n'est téléchargé, et tout se passe dans des dossiers temporaires."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))     # les modules de l'application


import journal              # noqa: E402 (après sys.path)
import telechargement       # noqa: E402

# Les tests n'écrivent ni dans le vrai journal ni dans les vrais réglages
_ailleurs = tempfile.TemporaryDirectory(prefix="st2000_test_", ignore_cleanup_errors=True)
journal.FICHIER_JOURNAL = Path(_ailleurs.name) / "journal_erreurs.txt"
journal.CONSOLE = False     # les erreurs provoquées exprès par les tests ne s'affichent pas
telechargement.FICHIER_REGLAGES = Path(_ailleurs.name) / "reglages.json"


class AvecDossier(unittest.TestCase):
    """Chaque test reçoit son propre dossier temporaire : self.dossier."""

    def setUp(self):
        temporaire = tempfile.TemporaryDirectory(prefix="st2000_test_", ignore_cleanup_errors=True)
        self.addCleanup(temporaire.cleanup)
        self.dossier = Path(temporaire.name)

    def creer(self, *noms, contenu=""):
        for nom in noms:
            (self.dossier / nom).write_text(contenu, encoding="utf-8")
        return self.dossier / noms[0]


def texte_srt(repliques):
    """Contenu d'un SRT : [(début, fin, texte)], en secondes."""
    def heure(s):
        ms = round(s * 1000)
        return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"
    return "".join(f"{i}\n{heure(d)} --> {heure(f)}\n{t}\n\n" for i, (d, f, t) in enumerate(repliques, 1))

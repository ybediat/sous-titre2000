"""Journal des erreurs et recherche quotidienne d'une mise à jour de yt-dlp."""

import threading
from unittest import mock

from tests import AvecDossier
import journal
import telechargement
from commun import Interrompu
from telechargement import MiseAJourYtdlp, ecrire_reglages, lire_reglages


class Journal(AvecDossier):
    def setUp(self):
        super().setUp()
        self.fichier = self.dossier / "journal_erreurs.txt"
        for cible, valeur in (("FICHIER_JOURNAL", self.fichier), ("_derniere", None)):
            p = mock.patch.object(journal, cible, valeur)
            p.start()
            self.addCleanup(p.stop)

    def lire(self):
        return self.fichier.read_text(encoding="utf-8") if self.fichier.exists() else ""

    def test_erreur_notee_une_fois(self):
        for _ in range(3):      # la même en boucle
            try:
                {}["clé absente"]
            except KeyError as e:
                journal.noter("Essai", e)
        texte = self.lire()
        self.assertEqual(texte.count("=== "), 1)
        self.assertRegex(texte, r"=== \d\d/\d\d/\d{4} \d\d:\d\d:\d\d · Essai")
        self.assertIn("test_erreur_notee_une_fois", texte)      # l'endroit du programme

    def test_arret_non_note(self):
        journal.noter("Essai", Interrompu())
        self.assertEqual(self.lire(), "")

    def test_taille_limitee(self):
        self.fichier.write_text("x" * (journal.TAILLE_MAX + 1))
        journal.noter("Essai", "nouveau")
        self.assertLess(self.fichier.stat().st_size, 200)
        self.assertTrue((self.dossier / "journal_erreurs_ancien.txt").exists())

    def test_dossier_protege(self):     # ne lève rien
        with mock.patch.object(journal, "FICHIER_JOURNAL", self.dossier / "absent" / "j.txt"):
            journal.noter("Essai", "texte")


class MiseAJour(AvecDossier):
    def setUp(self):
        super().setUp()
        p = mock.patch.object(telechargement, "FICHIER_REGLAGES", self.dossier / "reglages.json")
        p.start()
        self.addCleanup(p.stop)

    def chercher(self, maj, code=0):
        with mock.patch.object(telechargement, "executer_ytdlp", return_value=(code, [])):
            maj.chercher("yt-dlp", threading.Event())

    def test_une_fois_par_jour(self):
        ecrire_reglages(connexion="Firefox")
        maj = MiseAJourYtdlp()
        self.assertTrue(maj.a_faire())
        self.chercher(maj)
        self.assertFalse(maj.a_faire())
        self.assertFalse(MiseAJourYtdlp().a_faire())            # application relancée le même jour
        self.assertEqual(lire_reglages()["connexion"], "Firefox")
        ecrire_reglages(ytdlp_verifie="01/01/2020")             # le lendemain
        self.assertTrue(MiseAJourYtdlp().a_faire())

    def test_hors_ligne(self):      # on réessaiera au prochain lancement, pas à chaque vidéo
        maj = MiseAJourYtdlp()
        self.chercher(maj, code=1)
        self.assertFalse(maj.a_faire())
        self.assertTrue(MiseAJourYtdlp().a_faire())

    def test_une_seule_recherche_apres_echec(self):
        maj = MiseAJourYtdlp()
        self.chercher(maj)
        maj.noter_echec()
        self.assertTrue(maj.a_faire())
        self.chercher(maj)
        maj.noter_echec()
        self.assertFalse(maj.a_faire())

"""Nouvelle interface (Qt), sans écran ni vidéo. Sautés si PySide6 n'est pas installé."""

import os
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    raise unittest.SkipTest("PySide6 absent")

import bibliotheque
import onde
from commun import Interrompu
from interface import outils_ui, vignettes
from interface.accueil import FormulairePlaylist, FormulaireVideo, reconnaitre
from interface.etabli import lire_heure
from interface.fenetre import Fenetre
from interface.lecteur import en_ass
from interface.theme import Theme
from interface.travaux import Travail
from moteur import GoogleRefuse
from telechargement import entrees_playlist
from tests import AvecDossier, texte_srt

app = QApplication.instance() or QApplication([])
outils_ui.preparer_relais()
theme = Theme(app)


def attendre(condition, delai=5):
    fin = time.monotonic() + delai
    while not condition() and time.monotonic() < fin:
        app.processEvents()
        time.sleep(0.005)
    return condition()


class Textes(unittest.TestCase):
    def test_heure(self):
        for saisie, attendu in {"0:12:41,5": 761.5, "1H20M5S": 4805, "\u00a083:12 ": 4992, "bof": None, "": None}.items():
            self.assertEqual(lire_heure(saisie), attendu)

    def test_ass(self):
        self.assertEqual(en_ass("<i>Bonjour</i>\nvous"), r"{\i1}Bonjour{\i0}\Nvous")
        self.assertEqual(en_ass(r'{\an8}<font color="red">Haut</font>'), "Haut")
        self.assertNotIn("{", en_ass("a { b"))


class Ecrans(AvecDossier):
    def setUp(self):
        super().setUp()
        for cible, nom, valeur in ((bibliotheque, "FICHIER_FILMS", self.dossier / "films.json"),
                                   (onde, "DOSSIER_CACHE", self.dossier / "cache"),
                                   (vignettes, "DOSSIER_CACHE", self.dossier / "cache")):
            p = mock.patch.object(cible, nom, valeur)
            p.start()
            self.addCleanup(p.stop)
        self.f = Fenetre(theme)
        self.f.show()
        self.addCleanup(self._fermer)

    def _fermer(self):
        for s in self.f.etabli.sessions.values():
            s.recommencer()
        self.f.travaux.liste.clear()
        self.f.close()

    def srt(self, nom="Film.srt"):
        return self.creer(nom, contenu=texte_srt([(60 + k * 10, 62 + k * 10, f"Nora, réplique numéro {k}") for k in range(200)]))

    def test_reconnaitre(self):
        srt = self.srt("Le film.srt")
        self.assertEqual(reconnaitre(f'"{srt}"'), ("srt", str(srt)))
        self.assertEqual(reconnaitre("\u00a0HTTPS://exemple.org/Abc ")[1], "HTTPS://exemple.org/Abc")
        self.assertEqual(reconnaitre("www.exemple.org/v")[1], "https://www.exemple.org/v")
        self.assertEqual(reconnaitre("absent.mkv")[0], "absent")
        self.assertEqual(reconnaitre("n'importe quoi")[0], "inconnu")
        self.assertEqual(reconnaitre("  ")[0], None)

    def test_recaler_sans_video(self):
        self.f.ajouter_fichiers([self.srt()])
        e = self.f.etabli
        self.assertIs(self.f.ecrans.currentWidget(), self.f.traduction)     # un SRT ouvert : la traduction d'abord
        self.assertTrue(self.f.b_traduire.isHidden())
        self.f.traduction.recaler()
        self.assertFalse(self.f.b_traduire.isHidden())
        self.assertIs(self.f.ecrans.currentWidget(), e)
        s, i = e.session(), e.cible
        e.poser_saisie("n'importe quoi")
        self.assertEqual(s.reperes, {})
        e.poser_saisie(str(int(s.debuts[i]) + 4))
        self.assertEqual(s.reperes, {i: int(s.debuts[i]) + 4})
        self.assertNotEqual(e.cible, i)                 # passe à la réplique suivante
        e.changer_langue("fr")
        self.assertEqual(len(e.session().reperes), 1)   # dire la langue ne perd pas les repères
        e.verifier()
        e.enregistrer()
        self.assertTrue((self.dossier / "Film.recale.srt").exists())
        self.assertEqual((e.piste().code, e.piste().etat), ("fr", bibliotheque.RECALE))
        self.f._agir()                                  # « Annuler »
        self.assertEqual(e.piste().fichier.name, "Film.srt")

    def test_ouvrir_vtt(self):
        vtt = self.creer("Film.en.vtt", contenu="WEBVTT\n\n00:10.000 --> 00:10.400\nHello there, my old friend\n\n"
                                                "00:20.000 --> 00:22.000\nBye\n")
        self.assertEqual(reconnaitre(str(vtt)), ("srt", str(vtt)))
        self.f.ajouter_fichiers([vtt])
        srt = self.dossier / "Film.en.srt"
        self.assertTrue(srt.exists())
        self.assertIn("Converti en SRT : Film.en.srt", self.f.message.text())
        self.assertEqual(self.f.traduction.sources[self.f.biblio.films[0].id], str(srt))
        self.f.ajouter_fichiers([vtt])          # rouvert : la même conversion, pas une deuxième
        self.assertEqual(len(list(self.dossier.glob("*.srt"))), 1)
        self.f.aller_accueil()
        self.f.ajouter_fichiers([self.creer("Vide.ass")])
        self.assertIn("Conversion impossible", self.f.message.text())

    def test_corriger_la_lisibilite(self):
        srt = self.creer("Film.fr.srt", contenu=texte_srt([(60 + k * 10, 60.4 + k * 10, f"Une réplique trop rapide {k}")
                                                           for k in range(20)]))
        film = self.f.biblio.ajouter_srt(srt)
        self.f.ouvrir(film)
        e = self.f.etabli
        e.rendre_lisible()
        self.assertEqual((e.piste().fichier.name, e.piste().etat), ("Film.fr.lisible.srt", bibliotheque.JAMAIS))
        self.assertEqual(e.session().lisibilite().corrections, 0)
        self.f._agir()                          # « Annuler »
        self.assertEqual(e.piste().fichier.name, "Film.fr.srt")

    def test_file_de_travaux(self):
        t, ordre = self.f.travaux, []

        def faire(n, erreur=None):
            def travail(suivi, arret):
                ordre.append(n)
                if erreur:
                    raise erreur
                while n == 0 and not arret.is_set():
                    time.sleep(0.01)
                if arret.is_set():
                    raise Interrompu
            return travail
        jobs = [t.ajouter(Travail("trad", str(n), "", faire(n, e))) for n, e in
                enumerate((None, GoogleRefuse("non"), None))]
        autre = t.ajouter(Travail("mkv", "vidéo", "", faire(9)))
        self.assertTrue(attendre(lambda: autre.etat == "fini"))     # une autre sorte n'attend pas
        t.arreter(jobs[0])
        self.assertTrue(attendre(lambda: not t.actifs()))
        self.assertEqual([j.etat for j in jobs], ["arrêté", "raté", "raté"])    # Google refuse : la suite est annulée
        t.reessayer(jobs[2])
        self.assertTrue(attendre(lambda: jobs[2].etat == "fini"))
        self.assertNotIn(2, ordre[:-1])

    def test_formulaire_video(self):
        info = {"title": "Film", "duration": 100, "formats": [
            {"format_id": "v", "vcodec": "avc1", "acodec": "none", "height": 1080, "width": 1920},
            {"format_id": "a", "vcodec": "none", "acodec": "aac", "language": "en"}],
            "subtitles": {"fr": [{"url": "https://x/fr.vtt"}]}, "automatic_captions": {"de": [{"url": "https://x/t?lang=de"}]}}
        f = FormulaireVideo(self.f.accueil, "https://x", info)
        self.assertEqual(f.choix_st.choisis(), ["fr"])      # jamais une piste automatique d'office
        f.dossier = self.dossier
        demandes = []
        with mock.patch.object(self.f, "accord_outils", return_value=True), \
                mock.patch.object(self.f.moteur, "telecharger", side_effect=lambda t, s, a: demandes.append(t) or 1 / 0):
            f.lancer()
            self.assertTrue(attendre(lambda: demandes and not self.f.travaux.actifs()))
        self.assertEqual((demandes[0]["codes"], demandes[0]["hauteur"], demandes[0]["audio_seul"]), (["fr"], None, False))
        self.assertEqual([a.format_id for a in demandes[0]["audios"]], ["a"])

    def test_formulaire_playlist(self):
        info = {"_type": "playlist", "title": "Série", "id": "P", "extractor_key": "YoutubeTab", "entries": [
            {"url": f"https://x/{k}", "id": str(k), "title": f"Épisode {k}", "ie_key": "Youtube"} for k in range(3)]}
        (self.dossier / "Série").mkdir()
        (self.dossier / "Série" / "_deja_telecharges.txt").write_text("youtube 1\n", encoding="utf-8")
        f = FormulairePlaylist(self.f.accueil, "https://x", info, entrees_playlist(info))
        f.dossier = self.dossier
        f._maj()
        self.assertEqual(f._cochees(), [0, 2])
        f._toutes(True)
        self.assertEqual(len(f._cochees()), 3)
        f._nouvelles()
        self.assertEqual(f._cochees(), [0, 2])

    def test_traduire(self):
        film = self.f.biblio.ajouter_srt(self.srt("Film.en.srt"))
        self.f.traduire([film])
        t = self.f.traduction
        self.assertTrue(attendre(lambda: any(n.nom == "Nora" for n in t.noms) or t.subs))
        self.assertEqual((t.cibles, len(t._taches())), ({"fr"}, 1))
        with mock.patch("traduction.traduire_google", side_effect=lambda texte, s, c: texte), \
                mock.patch("traduction.INTERVALLE_REQUETES", 0):
            t.lancer()
            self.assertTrue(attendre(lambda: not self.f.travaux.actifs(), 20))
        self.assertTrue((self.dossier / "Film.fr.srt").exists(), [x.etape for x in self.f.travaux.liste])
        self.assertEqual(film.piste("fr").etat, bibliotheque.JAMAIS)    # l'original n'était pas vérifié non plus


if __name__ == "__main__":
    unittest.main()

"""La fenêtre elle-même, gardée cachée (ignorés s'il n'y a pas d'écran)."""

import tkinter as tk
import unittest
from unittest import mock

from tests import AvecDossier, texte_srt
import soustitre20003
from recalage import lire_srt


class Interface(AvecDossier):
    @classmethod
    def setUpClass(cls):        # une seule fenêtre pour tous : theme.py garde ses icônes d'un test à l'autre
        try:
            cls.racine = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest("pas d'écran")
        cls.racine.withdraw()
        cls.addClassCleanup(cls.racine.destroy)
        cls.app = soustitre20003.SubtitleToolApp(cls.racine)

    def setUp(self):
        super().setUp()
        boites = mock.patch.multiple(     # aucune boîte ne doit attendre un clic, quel que soit l'onglet
            "tkinter.messagebox", showerror=mock.DEFAULT, showwarning=mock.DEFAULT, showinfo=mock.DEFAULT,
            askyesno=mock.DEFAULT)
        boites.start()
        self.addCleanup(boites.stop)
        contenu = texte_srt([(i, i + 0.9, f"Replique numero {i} ici") for i in range(1, 60)])
        self.creer("A.en.srt", "B.en.srt", contenu=contenu)

    def test_ouvrir_garde_les_fichiers_de_la_file(self):
        a, b = self.dossier / "A.en.srt", self.dossier / "B.en.srt"
        self.app.fichiers_trad = [a, b]
        self.app.ouvrir_srt(a)
        self.app.ouvrir_srt(b)
        self.assertEqual(self.app.fichiers_trad, [a, b])

    def test_renumeroter_garde_les_points(self):
        self.app.ouvrir_srt(self.dossier / "A.en.srt")
        self.app.entry_time.insert(0, "0:30")
        self.app.next_point()
        self.app.run_renumbering()
        self.assertEqual(self.app.ancres_nouvelles[0], 30)

    def test_sous_titres_avant_le_debut_retires(self):
        self.app.ouvrir_srt(self.dossier / "A.en.srt")
        subs = lire_srt(self.app.appliquer_recalage(1.0, -10.0))[0]
        self.assertFalse([s for s in subs if s.start == s.end])
        self.assertEqual([s.index for s in subs], list(range(1, len(subs) + 1)))

    # --- calage sur le son : réponses simulées ---
    def ouvrir_deux_points(self):
        self.app.ouvrir_srt(self.dossier / "A.en.srt")
        self.app.ancres_nouvelles[:2] = [20.4, 30.0]
        self.app.saisies[:2] = ["00:00:20.400", "00:00:30.000"]
        self.app._afficher_point()
        self.app.calages_en_cours = 1

    def test_calage_et_retour(self):
        self.ouvrir_deux_points()
        self.app._msg_calage(0, 20.4, 20.0)
        self.assertEqual((self.app.ancres_nouvelles[0], self.app.saisies[0]), (20.0, "00:00:20.000"))
        self.app.annuler_calage(0)
        self.assertEqual(self.app.ancres_nouvelles[0], 20.4)
        self.assertEqual(self.app.calages_en_cours, 0)

    def test_calage_refuse(self):
        for nom, args in (("même instant qu'un autre point", (0, 20.4, 30.0)), ("doute", (0, 20.4, None)),
                          ("point relevé de nouveau entre-temps", (0, 19.0, 18.5)), ("point disparu", (9, 20.4, 20.0))):
            with self.subTest(nom=nom):
                self.ouvrir_deux_points()
                self.app._msg_calage(*args)
                self.assertEqual(self.app.ancres_nouvelles[:2], [20.4, 30.0])

    def test_calage_pendant_une_saisie(self):
        self.ouvrir_deux_points()
        self.app.entry_time.insert("end", "5")
        self.app._msg_calage(0, 20.4, 20.0)
        self.assertEqual(self.app.entry_time.get(), "00:00:20.4005")

    def test_calage_seulement_apres_un_silence(self):
        f = self.creer("C.srt", contenu=texte_srt([(1, 2, "Un"), (2.1, 3, "Deux"), (5, 6, "Trois"), (9, 10, "Quatre")]))
        self.app.ouvrir_srt(f)
        self.app.sample_indices = [1, 2]
        self.assertEqual(self.app._rayon_de_calage(0), 0)
        self.assertEqual(self.app._rayon_de_calage(1), 1)

    # --- ffmpeg absent (premier lancement dans un dossier neuf) ---
    def sans_ffmpeg(self):
        self.ouvrir_deux_points()
        self.app.calages_en_cours = 0
        self.app.ffmpeg_refuse = self.app.ffmpeg_en_cours = False
        self.app.calages_a_faire = []
        self.app.lecteur = mock.Mock(piste_audio=lambda: 0, origine_du_temps=lambda: 0.0,
                                     video="film.mkv", mode="points")
        self.addCleanup(setattr, self.app, "lecteur", None)
        absent = mock.patch("onglet_recalage.dossier_ffmpeg", return_value=None)
        self.dossier_ffmpeg = absent.start()
        self.addCleanup(absent.stop)

    def vider_messages(self):
        while not self.app.messages.empty():
            genre, *args = self.app.messages.get_nowait()
            getattr(self.app, f"_msg_{genre}")(*args)

    def test_ffmpeg_refuse_est_dit(self):
        self.sans_ffmpeg()
        with mock.patch("tkinter.messagebox.askyesno", return_value=False) as question:
            self.assertFalse(self.app._demander_ffmpeg())
            self.assertFalse(self.app._demander_ffmpeg())
        question.assert_called_once()       # une seule fois par lancement
        self.app._caler_sur_le_son(0)
        self.vider_messages()
        self.assertIn("ffmpeg n'est pas installé", self.app.lbl_statut.cget("text"))
        self.assertEqual((self.app.ancres_nouvelles[0], self.app.calages_en_cours), (20.4, 0))

    def test_ffmpeg_installe_pendant_le_releve(self):
        self.sans_ffmpeg()
        self.app.ffmpeg_en_cours = True
        self.app._caler_sur_le_son(0)
        self.app._caler_sur_le_son(1)
        self.vider_messages()
        self.assertEqual(self.app.ancres_nouvelles[:2], [20.4, 30.0])
        self.app.ancres_nouvelles[1] = 31.0         # changé entre-temps : ne plus y toucher
        self.dossier_ffmpeg.return_value = self.dossier
        with mock.patch("onglet_recalage.trouver_debut", return_value=20.0) as ecoute, \
                mock.patch.object(self.app, "_rayon_de_calage", return_value=1.0), \
                mock.patch.object(self.app, "_lancer_fil", side_effect=lambda cible, *args: cible(*args)), \
                mock.patch("onglet_recalage.installer_outils"):
            self.app._travail_ffmpeg()
            self.vider_messages()
        ecoute.assert_called_once()
        self.assertEqual(self.app.ancres_nouvelles[:2], [20.0, 31.0])
        self.assertEqual((self.app.calages_en_cours, self.app.ffmpeg_en_cours), (0, False))

    def test_ffmpeg_installation_ratee(self):
        self.sans_ffmpeg()
        self.app.ffmpeg_en_cours = True
        with mock.patch("onglet_recalage.installer_outils", side_effect=OSError("réseau")):
            self.app._travail_ffmpeg()
        self.vider_messages()
        self.assertIn("n'a pas pu être installé", self.app.lbl_statut.cget("text"))
        self.assertFalse(self.app.ffmpeg_en_cours)

    def test_points_contradictoires(self):
        self.app.ouvrir_srt(self.dossier / "A.en.srt")
        self.assertIsNone(self.app.appliquer_recalage(0.0, 5.26))
        self.assertFalse((self.dossier / "A.en.recale.srt").exists())

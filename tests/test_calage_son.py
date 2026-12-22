"""Calage d'un point de recalage sur le début de la voix."""

import subprocess
import unittest
from unittest import mock

from tests import AvecDossier
import calage_son
from calage_son import debuts_de_voix, trouver_debut
from telechargement import dossier_ffmpeg

FFMPEG = dossier_ffmpeg()


class Niveaux(unittest.TestCase):
    """Volumes en décibels, un par centième de seconde."""

    def test_calme_puis_voix(self):
        self.assertEqual(debuts_de_voix([-70] * 100 + [-20] * 100), [100])

    def test_rien_de_net(self):
        for nom, niveaux in (("musique", [-20] * 200), ("fond trop fort", [-30] * 100 + [-20] * 100),
                             ("claquement", [-70] * 100 + [-10] * 8 + [-70] * 92),
                             ("souffle", [-90] * 100 + [-60] * 100), ("vide", [])):
            with self.subTest(nom=nom):
                self.assertEqual(debuts_de_voix(niveaux), [])

    def heure(self, niveaux, t):
        with mock.patch.object(calage_son, "_a_une_voie_centrale", return_value=False), \
                mock.patch.object(calage_son, "_niveaux", return_value=niveaux):
            return trouver_debut(None, None, t)

    def test_deux_repliques_proches(self):      # t = 1,5 : le son lu commence à 0
        deux = [-70] * 100 + [-20] * 40 + [-70] * 45 + [-20] * 115
        self.assertIsNone(self.heure(deux, 1.45))               # impossible de choisir
        self.assertEqual(self.heure([-70] * 100 + [-20] * 200, 1.45), 1.0)


@unittest.skipUnless(FFMPEG, "ffmpeg absent")
class VraieVideo(AvecDossier):
    def test_debut_retrouve(self):
        exe = next(p for p in (FFMPEG / "ffmpeg.exe", FFMPEG / "ffmpeg") if p.exists())
        for nom, origine in (("film.mkv", 0), ("film.ts", 1.4)):    # ffmpeg fait commencer un .ts à 1,4 s
            video = self.dossier / nom
            subprocess.run([str(exe), "-v", "error", "-f", "lavfi", "-i", "testsrc=s=160x120:r=25:d=6", "-f", "lavfi",
                            "-i", "aevalsrc='if(gt(t,3),0.3*sin(2*PI*440*t),0)':s=48000:d=6", "-c:v", "mpeg4",
                            str(video)], check=True, stdin=subprocess.DEVNULL)
            for releve in (2.6, 3.3):
                with self.subTest(nom=nom, releve=releve):
                    self.assertAlmostEqual(trouver_debut(FFMPEG, video, releve, origine=origine), 3.0,
                                           delta=0.04)

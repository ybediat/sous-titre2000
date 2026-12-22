"""Vraies vidéos fabriquées par ffmpeg (ignorés si ffmpeg n'est pas installé)."""

import subprocess
import threading
import unittest
from unittest import mock

from tests import AvecDossier, texte_srt
import telechargement
from telechargement import analyser_video_locale, dossier_ffmpeg, renommer_selon_convention, traiter_video_locale

FFMPEG = dossier_ffmpeg()


@unittest.skipUnless(FFMPEG, "ffmpeg absent")
class VideoLocale(AvecDossier):
    def fabriquer(self, nom, *options):
        exe = next(p for p in (FFMPEG / "ffmpeg.exe", FFMPEG / "ffmpeg") if p.exists())
        video = self.dossier / nom
        subprocess.run([str(exe), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=320x240:r=25:d=2",
                        "-f", "lavfi", "-i", "sine=d=2", *options, str(video)], check=True, stdin=subprocess.DEVNULL)
        return video

    def integrer(self, video):
        srt = self.dossier / "st.fr.srt"
        srt.write_bytes(texte_srt([(0.2, 1, "Été")]).encode("utf-16"))      # le cas le plus délicat
        arret = threading.Event()
        infos = analyser_video_locale(FFMPEG, video, arret)
        sortie, _ = traiter_video_locale(FFMPEG, video, infos, [(srt, "fr", "Français")], arret)
        return analyser_video_locale(FFMPEG, sortie, arret)

    def test_integration(self):
        for nom, options in (("a.avi", ["-c:v", "mpeg4", "-bf", "2"]), ("b.mp4", ["-c:v", "mpeg4"]),
                             ("c.mpg", ["-c:v", "mpeg2video"])):
            with self.subTest(nom=nom):
                infos = self.integrer(self.fabriquer(nom, *options))
                self.assertEqual([p.langue for p in infos.de_genre("subtitle")], ["fr"])
                self.assertEqual(len(infos.de_genre("audio")), 1)

    def test_place_insuffisante(self):
        video = self.fabriquer("a.mkv", "-c:v", "mpeg4")
        with mock.patch.object(telechargement, "verifier_place", side_effect=RuntimeError("pas assez de place")), \
                self.assertRaisesRegex(RuntimeError, "place"):
            self.integrer(video)
        self.assertEqual(sorted(p.name for p in self.dossier.iterdir()), ["a.mkv", "st.fr.srt"])

    def test_meme_film_telecharge_deux_fois(self):      # ni la vidéo ni le sous-titre ne se perdent
        noms = []
        for _ in range(2):
            chantier = telechargement.creer_chantier(self.dossier)
            video = self.fabriquer("Film.mkv", "-c:v", "mpeg4").replace(chantier / "Film.mkv")
            srt = chantier / "Film.fr.srt"
            srt.write_text(texte_srt([(0.2, 1, "Oui")]))
            video, srts = renommer_selon_convention(FFMPEG, video, [srt], threading.Event(), self.dossier)
            telechargement.effacer_chantier(chantier)
            self.assertTrue(video.exists() and srts[0].exists())
            noms += [video.name, srts[0].name]
        self.assertEqual(len(set(noms)), 4)

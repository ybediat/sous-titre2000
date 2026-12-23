"""Vraies vidéos fabriquées par ffmpeg (ignorés si ffmpeg n'est pas installé)."""

import re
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

    def outil(self, nom, *args):
        exe = next(p for p in (FFMPEG / f"{nom}.exe", FFMPEG / nom) if p.exists())
        return subprocess.run([str(exe), "-v", "error", *map(str, args)], check=True, stdin=subprocess.DEVNULL,
                              capture_output=True).stdout

    def jointes(self, video):       # [(codec, est une miniature, nom)] des flux qui ne sont ni son ni texte
        texte = self.outil("ffprobe", "-show_entries", "stream=codec_type,codec_name:stream_tags=filename:"
                           "stream_disposition=attached_pic", "-of", "compact=nk=0", video).decode()
        return [(re.search("codec_name=(\\w+)", l)[1], "attached_pic=1" in l,
                 (re.search("filename=([^|\\r\\n]+)", l) or ["", ""])[1])
                for l in texte.splitlines() if "codec_type=video" in l or "codec_type=attachment" in l]

    def test_miniature_gardee(self):        # perdue dans le nouveau MKV, avec ou sans compression
        image, police = self.dossier / "vignette.jpg", self.dossier / "police.ttf"
        self.outil("ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=s=160x90", "-frames:v", "1", image)
        police.write_bytes(b"fausse police")
        mkv = self.fabriquer("a.mkv", "-c:v", "mpeg4", "-attach", str(police), "-metadata:s:t:0",
                             "mimetype=application/x-truetype-font", "-attach", str(image), "-metadata:s:t:1",
                             "mimetype=image/jpeg", "-metadata:s:t:1", "filename=cover.jpg")
        nue, mp4 = self.fabriquer("nue.mp4", "-c:v", "mpeg4"), self.dossier / "b.mp4"
        self.outil("ffmpeg", "-y", "-i", nue, "-i", image, "-map", "0", "-map", "1", "-c", "copy",
                   "-disposition:v:1", "attached_pic", mp4)
        srt = self.dossier / "st.fr.srt"
        srt.write_text(texte_srt([(0.2, 1, "Oui")]))
        arret = threading.Event()
        for video, polices in ((mkv, 1), (mp4, 0)):
            infos = analyser_video_locale(FFMPEG, video, arret)
            # Le plus petit réglage possible : le gain doit suffire pour que la compression soit gardée
            for encodage in (None, ["-c:v", "mpeg4", "-q:v", "31"]):
                with self.subTest(video=video.name, compression=bool(encodage)), \
                        mock.patch.object(telechargement, "GAIN_MINIMAL", 2):
                    sortie, compressee = traiter_video_locale(FFMPEG, video, infos, [(srt, "fr", "Français")],
                                                              arret, encodage)
                    self.assertEqual(compressee, bool(encodage))
                    flux = self.jointes(sortie)
                    self.assertEqual([f for f in flux if f[1]], [("mjpeg", True, "cover.jpg")])
                    self.assertEqual(len(flux), 2 + polices)        # la vidéo, la miniature, la police
                    copie = self.outil("ffmpeg", "-i", sortie, "-map", "0:v:1", "-c", "copy", "-f", "image2pipe", "-")
                    self.assertEqual(copie, image.read_bytes())     # la même image, pas réencodée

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

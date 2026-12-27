"""Un seul code pour Windows et Linux : chaque système est simulé, quel que soit celui du PC."""

import importlib.util
import io
import signal
import subprocess
import sys
import tarfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import commun
import telechargement

from tests import AvecDossier


def charger(systeme):
    """(commun, telechargement) tels qu'ils seraient sur ce système (« win32 » ou « linux »).
    Ce sont des copies à part : les vrais modules, déjà chargés, ne bougent pas."""
    modules = []
    with mock.patch.object(sys, "platform", systeme), mock.patch.dict(sys.modules):
        for origine in (commun, telechargement):
            nom = origine.__name__
            spec = importlib.util.spec_from_file_location(nom, origine.__file__)
            module = importlib.util.module_from_spec(spec)
            sys.modules[nom] = module       # telechargement importe ainsi la copie de commun
            spec.loader.exec_module(module)
            modules.append(module)
    return modules


class Systeme(AvecDossier):
    def setUp(self):
        super().setUp()
        self.com_win, self.dl_win = charger("win32")
        self.com_lin, self.dl_lin = charger("linux")

    def test_noms_et_polices(self):
        self.assertEqual(self.com_win.nom_outil("ffmpeg"), "ffmpeg.exe")
        self.assertEqual(self.com_lin.nom_outil("ffmpeg"), "ffmpeg")
        self.assertEqual(self.com_win.police(10), ("Segoe UI", 10))
        self.assertEqual(self.com_win.police(10, demi_gras=True), ("Segoe UI Semibold", 10))
        self.assertEqual(self.com_win.police_mono(15), ("Consolas", 15))
        self.assertEqual(self.com_win.EVENEMENTS_MOLETTE, ("<MouseWheel>",))
        self.assertIn("<Button-4>", self.com_lin.EVENEMENTS_MOLETTE)

    def test_affichage(self):
        for module, attendu in ((self.com_win, {"WAYLAND_DISPLAY": "wayland-0"}),
                                (self.com_lin, {"WAYLAND_DISPLAY": "", "QT_QPA_PLATFORM": "xcb"})):
            with mock.patch.dict("os.environ", {"WAYLAND_DISPLAY": "wayland-0"}, clear=True):
                module.preparer_affichage()
                self.assertEqual(dict(module.os.environ), attendu)
        self.assertIsNone(self.com_win.SORTIES_VIDEO)
        self.assertNotIn("sdl", self.com_lin.SORTIES_VIDEO)

    def test_options_de_lancement(self):
        self.assertEqual(self.com_win.options_processus(),
                         {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)})
        self.assertEqual(self.com_lin.options_processus(), {"start_new_session": True})

    def test_arret_windows(self):
        proc = mock.Mock(pid=1234)
        with mock.patch.object(subprocess, "run") as lancer:
            self.dl_win.arreter_processus(proc)
        self.assertEqual(lancer.call_args.args[0], ["taskkill", "/T", "/F", "/PID", "1234"])
        proc.kill.assert_called_once()

    def test_arret_windows_sans_taskkill(self):
        proc = mock.Mock(pid=1234)
        with mock.patch.object(subprocess, "run", side_effect=FileNotFoundError):
            self.dl_win.arreter_processus(proc)
        proc.kill.assert_called_once()      # le processus est coupé quand même

    def test_arret_linux(self):
        proc = mock.Mock(pid=1234)
        # create=True : killpg et SIGKILL n'existent pas sous Windows
        with mock.patch.object(self.com_lin.os, "killpg", create=True) as couper, \
                mock.patch.object(signal, "SIGKILL", 9, create=True):
            self.dl_lin.arreter_processus(proc)
        couper.assert_called_once_with(1234, 9)

    def test_montrer_fichier(self):
        video = self.creer("film.mkv")
        with mock.patch.object(subprocess, "Popen") as lancer:
            self.com_win.montrer_fichier(video)
            self.assertEqual(lancer.call_args.args[0], ["explorer", "/select,", str(video)])
            self.com_lin.montrer_fichier(video)
            self.assertEqual(lancer.call_args.args[0], ["xdg-open", str(video.parent)])

    def test_veille_windows(self):
        noyau = mock.Mock()
        with mock.patch.dict(sys.modules, ctypes=mock.Mock(windll=mock.Mock(kernel32=noyau))):
            self.assertEqual(self.com_win.sans_veille(lambda x: x + 1)(1), 2)
        # Veille bloquée pendant le travail, puis rendue
        self.assertEqual([a.args[0] for a in noyau.SetThreadExecutionState.call_args_list],
                         [0x80000001, 0x80000000])

    def installer(self, module, contenu_archive):
        """Fait tourner installer_outils sans réseau ; renvoie les adresses demandées et les fichiers installés."""
        module.DOSSIER_OUTILS = self.dossier / "outils"
        adresses = []

        deno = module.nom_outil("deno")
        archive_deno = io.BytesIO()
        with zipfile.ZipFile(archive_deno, "w") as z:
            z.writestr(deno, b"deno")

        def faux_telechargement(url, dest, *_):
            adresses.append(url)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(contenu_archive if "ffmpeg" in dest.name else
                             archive_deno.getvalue() if "deno" in dest.name else b"yt-dlp")

        with mock.patch.object(module, "telecharger_fichier", faux_telechargement), \
                mock.patch.object(module.shutil, "which", return_value=None):
            self.assertEqual(len(module.outils_manquants()), 3)
            ytdlp, ffmpeg = module.installer_outils(lambda *_: None, threading.Event())
            self.assertEqual(module.outils_manquants(), [])
        self.assertEqual(sorted(p.name for p in module.DOSSIER_OUTILS.iterdir()), sorted(["ffmpeg", ytdlp.name, deno]))
        self.assertEqual((module.DOSSIER_OUTILS / deno).read_bytes(), b"deno")
        return adresses, ytdlp.name, sorted(p.name for p in Path(ffmpeg).iterdir())

    def test_outils_windows(self):
        tampon = io.BytesIO()
        with zipfile.ZipFile(tampon, "w") as z:
            for nom in ("bin/ffmpeg.exe", "bin/ffprobe.exe", "bin/ffplay.exe", "bin/avcodec-63.dll", "LICENSE.txt"):
                z.writestr("ffmpeg-win64/" + nom, b"x")
        adresses, ytdlp, fichiers = self.installer(self.dl_win, tampon.getvalue())
        self.assertTrue(adresses[0].endswith("/yt-dlp.exe"))
        self.assertTrue(adresses[1].endswith("deno-x86_64-pc-windows-msvc.zip"))
        self.assertTrue(adresses[2].endswith("win64-gpl-shared.zip"))
        self.assertEqual(ytdlp, "yt-dlp.exe")
        self.assertEqual(fichiers, ["avcodec-63.dll", "ffmpeg.exe", "ffprobe.exe"])

    def test_outils_linux(self):
        tampon = io.BytesIO()
        with tarfile.open(fileobj=tampon, mode="w:xz") as t:
            for nom in ("bin/ffmpeg", "bin/ffprobe", "bin/ffplay", "LICENSE.txt"):
                membre = tarfile.TarInfo("ffmpeg-linux64/" + nom)
                membre.size = 1
                t.addfile(membre, io.BytesIO(b"x"))
        adresses, ytdlp, fichiers = self.installer(self.dl_lin, tampon.getvalue())
        self.assertTrue(adresses[0].endswith("/yt-dlp_linux"))
        self.assertTrue(adresses[1].endswith("deno-x86_64-unknown-linux-gnu.zip"))
        self.assertTrue(adresses[2].endswith("linux64-gpl.tar.xz"))
        self.assertEqual(ytdlp, "yt-dlp")
        self.assertEqual(fichiers, ["ffmpeg", "ffprobe"])


if __name__ == "__main__":
    unittest.main()

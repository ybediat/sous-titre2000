"""Petites images des vidéos : affiches de l'étagère et piste « Image » du ruban. Prises par ffmpeg à la demande,
la dernière demandée d'abord, et gardées dans « cache »."""

import subprocess
import threading
import time
from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage, QPixmap

import journal
from commun import nom_outil, options_processus
from onde import DOSSIER_CACHE, cle_cache
from telechargement import PROCESSUS_EN_COURS, arreter_processus, dossier_ffmpeg

HAUTEUR = 144               # pixels : assez pour l'étagère sur un écran en 150 %
EN_MEMOIRE = 400
EN_ATTENTE = 40             # au-delà, les plus anciennes demandes sont oubliées


class Vignettes(QObject):
    prete = Signal()
    _lue = Signal(str, QImage)

    def __init__(self):
        super().__init__()
        self._images = OrderedDict()        # clé -> QPixmap, ou None si la vidéo n'en donne pas
        self._attente = OrderedDict()       # clé -> (vidéo, heure)
        self._cles = {}                     # vidéo -> (début de clé, heure de lecture de sa date)
        self._reveil = threading.Condition()
        self._ferme = False
        self._lue.connect(self._ranger)
        threading.Thread(target=self._travailler, daemon=True).start()

    def image(self, video, t):
        """QPixmap, ou None si elle n'est pas (encore) là ; elle est alors demandée."""
        debut, lu = self._cles.get(video, (None, 0))
        if time.monotonic() - lu > 60:      # vidéo remplacée depuis ? pas de question au disque à chaque dessin
            try:
                infos = Path(video).stat()
                debut = cle_cache(video, infos.st_size, infos.st_mtime_ns)
            except OSError:
                debut = None
            self._cles[video] = (debut, time.monotonic())
        if debut is None:
            return None
        cle = f"{debut}_{round(t)}"
        if cle in self._images:
            self._images.move_to_end(cle)
            return self._images[cle]
        with self._reveil:
            self._attente[cle] = (video, t)
            self._attente.move_to_end(cle)
            while len(self._attente) > EN_ATTENTE:
                self._attente.popitem(last=False)
            self._reveil.notify()
        return None

    def reessayer(self):
        """ffmpeg vient d'être installé."""
        self._images = OrderedDict((k, v) for k, v in self._images.items() if v is not None)
        self.prete.emit()

    def fermer(self):
        with self._reveil:
            self._ferme = True
            self._reveil.notify()

    def _ranger(self, cle, image):
        self._images[cle] = None if image.isNull() else QPixmap.fromImage(image)
        while len(self._images) > EN_MEMOIRE:
            self._images.popitem(last=False)
        self.prete.emit()

    def _travailler(self):
        while True:
            with self._reveil:
                while not self._attente and not self._ferme:
                    self._reveil.wait()
                if self._ferme:
                    return
                cle, (video, t) = self._attente.popitem(last=True)
            try:
                image = self._lire(cle, video, t)
            except Exception as e:
                journal.noter("Vignette", e)
                image = QImage()
            if self._ferme:
                return
            if image is not None:
                self._lue.emit(cle, image)

    def _lire(self, cle, video, t):
        fichier = DOSSIER_CACHE / f"{cle}.jpg"
        if fichier.exists():
            return QImage(str(fichier))
        ffmpeg = dossier_ffmpeg()
        if ffmpeg is None:
            return None         # redemandée après l'installation des outils
        proc = subprocess.Popen(
            [str(ffmpeg / nom_outil("ffmpeg")), "-hide_banner", "-nostdin", "-loglevel", "error", "-ss", f"{t:.2f}",
             "-i", str(video), "-frames:v", "1", "-vf", f"scale=-2:{HAUTEUR}", "-q:v", "5", "-f", "mjpeg", "-"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **options_processus())
        PROCESSUS_EN_COURS.add(proc)
        try:
            donnees = proc.communicate(timeout=20)[0]
        except subprocess.TimeoutExpired:
            arreter_processus(proc)
            return QImage()
        finally:
            PROCESSUS_EN_COURS.discard(proc)
        image = QImage.fromData(donnees)
        if not image.isNull():
            try:
                DOSSIER_CACHE.mkdir(exist_ok=True)
                fichier.write_bytes(donnees)
            except OSError:
                pass
        return image

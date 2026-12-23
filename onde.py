"""Dessin du son d'une vidéo : le volume de la voix, centième de seconde par centième (sans interface).

ffmpeg lit tout le film une fois (moins d'une minute en général) ; le résultat est gardé dans « cache »."""

import hashlib
import subprocess
import threading
import time
from array import array
from math import log10
from pathlib import Path

import journal
from calage_son import CALME_AVANT, SILENCE, TRANCHE, VOIX_APRES, debuts_de_voix
from commun import Interrompu, dossier_application, nom_outil, options_processus
from telechargement import PROCESSUS_EN_COURS, arreter_processus

DOSSIER_CACHE = dossier_application() / "cache"
FREQUENCE = 8000                    # suffit largement pour la voix
PAS = round(FREQUENCE * TRANCHE)    # échantillons par tranche
AGE_MAX = 90 * 24 * 3600            # secondes : dessins et miniatures pas relus depuis, effacés



def cle_cache(*morceaux):
    return hashlib.sha1("|".join(map(str, morceaux)).encode("utf-8", "replace")).hexdigest()[:24]


def nettoyer_cache():
    limite = time.time() - AGE_MAX
    try:
        for f in DOSSIER_CACHE.iterdir():
            if f.suffix in (".onde", ".jpg") and f.stat().st_mtime < limite:
                f.unlink(missing_ok=True)
    except OSError:
        pass


def niveau(crete):
    """Volume (0 à 90) d'une crête d'échantillon 16 bits (0 à 32768)."""
    return max(0, min(90, round(20 * log10(crete / 32768) - SILENCE))) if crete > 0 else 0


class Onde:
    """Volume d'une piste audio. `valeurs` grandit pendant la lecture : on peut déjà la dessiner."""

    def __init__(self, video, piste=0):
        self.video, self.piste = Path(video), piste
        self.valeurs = bytearray()
        self.complete = False
        self.erreur = None
        self.arret = threading.Event()
        infos = self.video.stat()
        self.fichier = DOSSIER_CACHE / (cle_cache(self.video, infos.st_size, infos.st_mtime_ns, piste) + ".onde")

    def lire(self, ffmpeg):
        """(Thread) Remplit `valeurs`, depuis le cache ou avec ffmpeg."""
        try:
            self.valeurs = bytearray(self.fichier.read_bytes())
            self.complete = True
            self.fichier.touch()
            return
        except OSError:
            pass
        try:
            self._lire_son(ffmpeg)
            self.complete = True
        except Interrompu:
            return
        except Exception as e:
            self.erreur = str(e)
            journal.noter("Dessin du son", e)
            return
        try:
            DOSSIER_CACHE.mkdir(exist_ok=True)
            self.fichier.write_bytes(self.valeurs)
        except OSError:
            pass        # dossier protégé : le dessin sera refait la prochaine fois

    def _lire_son(self, ffmpeg):
        base = [ffmpeg / nom_outil("ffmpeg"), "-hide_banner", "-nostdin", "-loglevel", "error", "-i", self.video,
                "-map", f"0:a:{self.piste}", "-vn", "-sn"]
        fin = ["-ac", "1", "-ar", str(FREQUENCE), "-f", "s16le", "-"]
        # first_pts=0 : si la piste commence plus tard que l'image, le vide est rempli au lieu d'être sauté.
        # Voie centrale d'abord (les dialogues d'un son 5.1), avec un peu des autres au cas où elle serait vide
        commun = "highpass=f=150,aresample=async=1:first_pts=0"
        for filtre in (f"pan=mono|c0=FC+0.2*FL+0.2*FR,{commun}", commun):
            erreur = self._lancer([*base, "-af", filtre, *fin])
            if self.valeurs:
                return
        raise RuntimeError(erreur or "aucun son lu")

    def _lancer(self, commande):
        proc = subprocess.Popen([str(c) for c in commande], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, **options_processus())
        PROCESSUS_EN_COURS.add(proc)
        reste = b""
        try:
            while bloc := proc.stdout.read(PAS * 2 * 200):      # deux secondes de film à la fois
                if self.arret.is_set():
                    raise Interrompu
                bloc = reste + bloc
                entier = len(bloc) // (PAS * 2) * (PAS * 2)
                reste = bloc[entier:]
                sons = array("h", bloc[:entier])
                self.valeurs += bytes(niveau(max(max(t), -min(t)))
                                      for t in (sons[k:k + PAS] for k in range(0, len(sons), PAS)))
                time.sleep(0)       # laisse la main à l'interface
            code = proc.wait()
            return f"ffmpeg s'est arrêté (code {code})" if code else ""
        finally:
            if proc.poll() is None:
                arreter_processus(proc)
            proc.stdout.close()
            PROCESSUS_EN_COURS.discard(proc)

    def debut_proche(self, t, rayon):
        """Début de voix net le plus proche de t (secondes), à moins de `rayon`, sinon None. Rapide : sert
        d'aimant pendant qu'on glisse une réplique ; calage_son.py vérifie ensuite sur le vrai son."""
        marge = CALME_AVANT + 0.05
        a = max(0, round((t - rayon - marge) / TRANCHE))
        b = round((t + rayon + VOIX_APRES + 0.05) / TRANCHE)
        morceau = [v + SILENCE for v in self.valeurs[a:b]]
        heures = [(a + k) * TRANCHE for k in debuts_de_voix(morceau)]
        heures = [h for h in heures if abs(h - t) <= rayon]
        return min(heures, key=lambda h: abs(h - t), default=None)

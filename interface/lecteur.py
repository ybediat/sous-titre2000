"""La vidéo (mpv) posée dans la fenêtre Qt, avec le sous-titre dessiné par-dessus.

mpv vit dans ses propres fils : on ne lui parle que par commandes asynchrones et on garde ce qu'il annonce, pour
que l'interface n'attende jamais le disque. Tous les sauts tombent sur l'image exacte."""

import os
import re
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QWidget

import journal
from commun import SORTIES_VIDEO, WINDOWS

DLL_MPV = "libmpv-2.dll"
DELAI_SAUT = 0.6            # secondes : juste après un saut, l'image n'est pas encore sûre
RE_BALISE = re.compile(r"</?([a-z]+)[^<>]*>|\{[^}]*\}", re.I)


def charger_mpv():
    """Module python-mpv si libmpv est trouvée, sinon None. Même recherche que lecteur.py (version Tk) : à côté de
    l'application, puis dans Stremio ou mpv. Sous Linux, libmpv vient du système."""
    if WINDOWS:
        dossiers = [Path(sys.argv[0]).resolve().parent, Path(__file__).resolve().parent.parent]
        dossiers += [d / "mpv-lgpl" for d in dossiers]      # là où compiler.bat la range
        if os.environ.get("LOCALAPPDATA"):
            dossiers.append(Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Stremio")
        dossiers += [Path(r"C:\Program Files\mpv"), Path(r"C:\Program Files\Stremio")]
        for d in dossiers:
            if (d / DLL_MPV).exists():
                os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")
                try:
                    os.add_dll_directory(str(d))
                except (AttributeError, OSError):
                    pass
                break
    try:
        import mpv
        return mpv
    except Exception as e:
        journal.noter("Chargement de mpv (lecteur intégré)", e)
        return None


def en_ass(texte):
    """Texte d'un sous-titre -> texte ASS : italiques et gras gardés, tout le reste neutralisé."""
    morceaux, fin = [], 0

    def neutre(t):
        return t.replace("\\", "\\\u2060").replace("{", "(").replace("}", ")")
    for m in RE_BALISE.finditer(texte):
        morceaux.append(neutre(texte[fin:m.start()]))
        balise = (m[1] or "").lower()
        if balise in ("i", "b"):
            morceaux.append("{\\" + balise + ("0" if m[0].startswith("</") else "1") + "}")
        fin = m.end()
    morceaux.append(neutre(texte[fin:]))
    return "".join(morceaux).strip().replace("\n", r"\N")


class Lecteur(QWidget):
    charge = Signal(float)          # vidéo prête : sa durée
    echec = Signal(str)
    clique = Signal()
    _evenement = Signal(str, object)    # ce que mpv annonce, renvoyé au fil de l'interface

    def __init__(self):
        super().__init__()
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow)
        self.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet("background: #000;")
        self.setMinimumSize(320, 180)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.m = None
        self.video = None
        self.duree = 0.0
        self.origine = 0.0          # heure inscrite dans le fichier pour ce que mpv appelle zéro (les .ts)
        self._temps = None
        self._pause = True
        self._cherche = False       # un saut est en cours
        self._cible = None          # heure demandée, tant que l'image n'est pas arrivée
        self._a_envoyer = None      # dernier saut demandé pendant qu'un autre se faisait
        self._dernier_saut = 0.0
        self._sous_titre = ""
        self._coupe = False
        self._evenement.connect(self._recevoir, Qt.ConnectionType.QueuedConnection)
        self._rappel = QTimer(self, interval=40)
        self._rappel.timeout.connect(self._relancer_saut)

    # --- Ouverture ---
    def ouvrir(self, video):
        """Lance la vidéo, en pause. Faux si le lecteur n'est pas disponible."""
        self.fermer_video()
        if self.m is None and not self._creer():
            return False
        self.video = Path(video)
        self._commande("loadfile", str(video), "replace")
        self._regler("pause", "yes")
        return True

    def _creer(self):
        mpv = charger_mpv()
        if mpv is None:
            return False
        sorties = os.environ.get("ST2000_VO") or SORTIES_VIDEO
        options = {"vo": sorties} if sorties else {}
        try:
            # Ni sous-titres ni touches de mpv : le recalage en cours est affiché par nous, le clavier reste à Qt
            self.m = mpv.MPV(wid=str(int(self.winId())), hr_seek="yes", sub_auto="no", sid="no", keep_open="yes",
                             input_default_bindings=False, input_vo_keyboard=False, input_cursor=False, osc=False,
                             osd_level=0, pause=True, **options)
        except Exception as e:
            journal.noter("Démarrage du lecteur vidéo", e)
            self.m = None
            return False

        def annoncer(nom, valeur):      # appelé dans un fil de mpv
            try:
                self._evenement.emit(nom, valeur)
            except RuntimeError:
                pass                    # fenêtre déjà fermée
        for nom in ("time-pos", "duration", "pause", "seeking", "demuxer-start-time"):
            self.m.observe_property(nom, annoncer)

        @self.m.event_callback("file-loaded", "end-file")
        def _(evenement):
            infos = evenement.as_dict() if hasattr(evenement, "as_dict") else {}
            nom, raison = infos.get("event", b""), infos.get("reason", b"")
            nom, raison = (x.decode() if isinstance(x, bytes) else str(x) for x in (nom, raison))
            annoncer("=" + nom, raison)
        self._regler("mute", "yes" if self._coupe else "no")
        return True

    def fermer_video(self):
        if self.m is not None and self.video is not None:
            self._commande("stop")
        self.video, self._temps, self.duree, self.origine = None, None, 0.0, 0.0
        self._cible = self._a_envoyer = None
        self._pause = True
        self.sous_titre("")

    def terminer(self):
        """Arrête mpv dans un fil à part (il se bloquerait depuis celui de l'interface). Renvoie ce fil ou None."""
        m, self.m = self.m, None
        self._rappel.stop()
        if m is None:
            return None
        f = threading.Thread(target=m.terminate, daemon=True)
        f.start()
        return f

    # --- Échanges avec mpv ---
    def _commande(self, *args):
        if self.m is not None:
            try:
                self.m.command_async(*args, callback=lambda erreur, resultat: None)
            except Exception as e:
                journal.noter("Commande au lecteur vidéo", e)

    def _regler(self, propriete, valeur):
        self._commande("set", propriete, valeur)

    def _recevoir(self, nom, valeur):
        if nom == "time-pos":
            self._temps = valeur
        elif nom == "duration":
            self.duree = valeur or self.duree
        elif nom == "demuxer-start-time":
            self.origine = float(valeur or 0)
        elif nom == "pause":
            self._pause = bool(valeur)
        elif nom == "seeking":
            self._cherche = bool(valeur)
            if not self._cherche:
                self._relancer_saut()
        elif nom == "=file-loaded" and self.video is not None:
            self._laisser_la_souris_a_qt()
            QTimer.singleShot(50, lambda: self.charge.emit(self.duree))     # la durée suit de peu
        elif nom == "=end-file" and valeur in ("error", "4"):
            self.echec.emit("Cette vidéo ne peut pas être lue.")

    def _laisser_la_souris_a_qt(self):
        """Windows : la fenêtre de mpv prendrait les clics et le clavier. Désactivée, elle les laisse à Qt."""
        if not WINDOWS:
            return
        try:
            import ctypes
            u = ctypes.windll.user32
            u.FindWindowExW.restype = ctypes.c_void_p
            enfant = u.FindWindowExW(ctypes.c_void_p(int(self.winId())), None, None, None)
            if enfant:
                u.EnableWindow(ctypes.c_void_p(enfant), False)
        except Exception as e:
            journal.noter("Fenêtre du lecteur vidéo", e)

    # --- Lecture ---
    def pret(self):
        return self.video is not None and self._temps is not None

    def heure(self):
        """Heure affichée (secondes) : celle demandée tant que l'image n'est pas arrivée."""
        return self._cible if self._cible is not None else (self._temps or 0.0)

    def heure_sure(self):
        """L'heure exacte de l'image, ou None pendant un saut et juste après."""
        if self._cible is not None or self._temps is None or time.monotonic() - self._dernier_saut < DELAI_SAUT:
            return None
        return self._temps

    def en_lecture(self):
        return self.video is not None and not self._pause

    def lire(self, oui=True):
        if self.video is not None:
            self._pause = not oui
            self._regler("pause", "no" if oui else "yes")

    def basculer(self):
        self.lire(self._pause)

    def aller(self, t):
        if self.video is None:
            return
        self._cible = max(0.0, min(t, self.duree - 0.05) if self.duree else t)
        self._a_envoyer = self._cible
        self._dernier_saut = time.monotonic()
        self._relancer_saut()
        self._rappel.start()

    def _relancer_saut(self):
        """Un saut à la fois : pendant qu'on glisse le ruban, seule la dernière heure demandée compte."""
        if self._cherche and time.monotonic() - self._dernier_saut < 3:
            return
        if self._a_envoyer is not None:
            t, self._a_envoyer = self._a_envoyer, None
            self._cherche = True
            self._commande("seek", f"{t:.3f}", "absolute+exact")
        elif self._cible is not None and self._temps is not None and (
                abs(self._temps - self._cible) < 0.3 or time.monotonic() - self._dernier_saut > 1.5):
            self._cible = None
            self._rappel.stop()

    def image(self, sens):
        """Image suivante (1) ou précédente (-1)."""
        self._pause, self._cible = True, None
        self._commande("frame-step" if sens > 0 else "frame-back-step")

    def couper_son(self, oui):
        self._coupe = oui
        self._regler("mute", "yes" if oui else "no")

    def piste_audio(self, rang):
        self._regler("aid", str(rang + 1))

    def sous_titre(self, texte):
        """Dessiné par mpv : rien de Qt ne peut se poser au-dessus de la vidéo."""
        if texte == self._sous_titre:
            return
        self._sous_titre = texte
        ass = r"{\an2\fs46\b1\bord3\shad0\1c&HFFFFFF&\3c&H1A0818&}" + en_ass(texte) if texte else ""
        self._commande("osd-overlay", 1, "ass-events" if ass else "none", ass, 0, 720, 0, "no", "no")

    # --- Souris ---
    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self.clique.emit()
        super().mousePressEvent(ev)

"""
Sous-titres 2000 — recalage et traduction de fichiers SRT.

Version 3 :
- traductions à la chaîne : plusieurs fichiers × plusieurs langues, dans une file d'attente ;
- moteur de traduction réécrit (cache par couple de langues, reprises avec attente croissante,
  repli ligne par ligne, balises <i> / {n8} préservées, lignes recoupées proprement) ;
- interface en ttk, avec quatre onglets (Téléchargement / Vidéo locale / Recalage / Traduction) ;
- vidéo déjà sur le disque : intégrer des SRT et/ou la recompresser en HEVC (nouveau MKV à côté) ;
- téléchargement de vidéos (plateformes, replays…) avec choix de la piste audio (VO) et des sous-titres, via
  yt-dlp et ffmpeg récupérés à la première utilisation dans le dossier « outils » ;
- deux moteurs : Google (en ligne) ou hors ligne (modèles OPUS-MT via ctranslate2), le second
  prenant le relais automatiquement si Google bloque.

Moteur hors ligne (facultatif) : python -m pip install ctranslate2 sentencepiece

Organisation (fichiers à garder ensemble, dans le même dossier) :
- soustitre20003.py  la fenêtre principale (point d'entrée : c'est lui qu'on lance)
- onglet_*.py        un fichier par onglet : telechargement, file_dl, locale, recalage, traduction
- fenetre_playlist.py, reglages_compression.py, file_travaux.py   morceaux d'interface partagés
- journal.py         les erreurs, notées dans « journal_erreurs.txt »
- lecteur.py         le lecteur vidéo intégré (mpv)
- theme.py           l'apparence : couleurs, style ttk, icônes, infobulles
- recalage.py        logique du recalage (sans interface)
- fichier_srt.py     lecture et écriture des SRT (sans interface)
- calage_son.py      début exact d'une réplique d'après le son (sans interface)
- traduction.py      logique de la traduction (sans interface)
- telechargement.py  logique du téléchargement et des vidéos locales : yt-dlp, ffmpeg, MKV (sans interface)
- commun.py          ce que tous partagent : langues, dossier de l'application, noms de fichiers
                     et tout ce qui change entre Windows et Linux (le code est le même pour les deux)
"""

import contextlib
import queue
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

import requests

import journal
from commun import Interrompu, sans_veille
from onglet_file_dl import OngletFileTelechargements
from onglet_locale import OngletLocale
from onglet_recalage import OngletRecalage
from onglet_telechargement import OngletTelechargement
from onglet_traduction import OngletTraduction
from telechargement import (
    DOSSIER_OUTILS, PROCESSUS_EN_COURS, arreter_processus, effacer_vieux_cookies, installer_outils,
    MiseAJourYtdlp, outil_ytdlp, outils_manquants
)
from theme import C, appliquer_theme, poser_icone


class SubtitleToolApp(OngletRecalage, OngletTraduction, OngletTelechargement, OngletFileTelechargements, OngletLocale):
    """La fenêtre, et ce que les onglets partagent. Chaque onglet a son fichier."""

    def __init__(self, root):
        self.root = root
        root.title("Sous-titres 2000 — Recalage & Traduction")
        appliquer_theme(root)

        # --- Partagé par les onglets ---
        self.messages = queue.Queue()  # les fils ne touchent jamais Tk directement
        self.maj_ytdlp = MiseAJourYtdlp()   # une recherche par jour
        self.encodeurs = None        # encodeurs HEVC qui marchent sur ce PC (détectés une fois)
        self._verrou_outils = threading.Lock()  # deux onglets peuvent vouloir installer les outils en même temps
        self._quitte = False         # fermeture en cours : plus rien de nouveau ne doit démarrer
        self._fils = []              # fils de travail lancés : on les laisse finir leur ménage en quittant

        # État de chaque onglet (voir les fichiers onglet_*.py)
        self._preparer_recalage()
        self._preparer_traduction()
        self._preparer_telechargement()
        self._preparer_file_dl()
        self._preparer_locale()

        self._construire()
        journal.surveiller(root, lambda texte: self._statut(texte, "erreur"))
        self._afficher_point()
        self._rafraichir_taches()
        root.after(100, self._ecouter)
        root.protocol("WM_DELETE_WINDOW", self._quitter)

    def _construire(self):
        racine = ttk.Frame(self.root, padding=(20, 16, 20, 10))
        racine.pack(fill="both", expand=True)

        entete = ttk.Frame(racine)
        entete.pack(fill="x", pady=(0, 12))
        bloc = ttk.Frame(entete)
        bloc.pack(side="left", fill="x", expand=True)
        ttk.Label(bloc, text="Sous-titres 2000", style="Titre.TLabel").pack(anchor="w")
        self.lbl_fichier = ttk.Label(bloc, text="Aucun fichier ouvert", style="Muet.TLabel")
        self.lbl_fichier.pack(anchor="w")
        poser_icone(ttk.Button(entete, text="Ouvrir un fichier SRT…", style="Page.Accent.TButton",
                               command=self.select_file), "dossier", accent=True).pack(side="right")

        # Barre d'état posée AVANT les onglets : jamais rognée si la fenêtre est basse
        self.lbl_statut = ttk.Label(racine, text="", style="Statut.TLabel")
        self.lbl_statut.pack(side="bottom", fill="x", pady=(8, 0))

        self.nb = nb = ttk.Notebook(racine)
        nb.pack(fill="both", expand=True)
        self.onglet_dl = ttk.Frame(nb, padding=16, style="Onglet.TFrame")
        self.onglet_fdl = ttk.Frame(nb, padding=16, style="Onglet.TFrame")
        self.onglet_recalage = ttk.Frame(nb, padding=16, style="Onglet.TFrame")
        self.onglet_trad = ttk.Frame(nb, padding=16, style="Onglet.TFrame")
        self.onglet_loc = ttk.Frame(nb, padding=16, style="Onglet.TFrame")
        nb.add(self.onglet_dl, text="Téléchargement")
        nb.add(self.onglet_fdl, text="File de téléchargements")
        nb.add(self.onglet_loc, text="Vidéo locale")
        nb.add(self.onglet_recalage, text="Recalage")
        nb.add(self.onglet_trad, text="Traduction")
        self._construire_telechargement()
        self._construire_file_dl()
        self._construire_locale()
        self._construire_recalage()
        self._construire_traduction()
        nb.select(self.onglet_recalage)   # l'usage le plus courant reste le recalage

    def _accord_outils(self, besoin_ytdlp=True):
        """Demande l'accord avant de télécharger yt-dlp / ffmpeg. Vrai si tout est déjà là ou si
        l'utilisateur accepte ; rien ne se télécharge sans cette réponse."""
        manquants = outils_manquants(besoin_ytdlp)
        if not manquants:
            return True
        liste = "\n".join(f"• {m}" for m in manquants)
        return messagebox.askyesno(
            "Téléchargement nécessaire",
            f"Pour continuer, Sous-Titres 2000 doit télécharger depuis GitHub (une seule fois) :\n\n{liste}\n\n"
            f"Ils seront rangés dans :\n{DOSSIER_OUTILS}\n\nTélécharger maintenant ?")

    def _lancer_fil(self, cible, *args):
        """Lance un travail dans son fil, et le retient pour attendre sa fin en quittant."""
        self._fils = [f for f in self._fils if f.is_alive()]
        fil = threading.Thread(target=sans_veille(cible), args=args, daemon=True)
        self._fils.append(fil)
        fil.start()

    @contextlib.contextmanager
    def _outils_reserves(self, arret):
        """(Thread) Un seul travail à la fois installe les outils ; « Arrêter » coupe aussi l'attente."""
        while not self._verrou_outils.acquire(timeout=0.3):
            if arret.is_set():
                raise Interrompu
        try:
            yield
        finally:
            self._verrou_outils.release()

    def _preparer_outils(self, poster, arret=None):
        """(Thread) yt-dlp et ffmpeg prêts, et yt-dlp mis à jour une fois par jour.
        arret : l'événement qui interrompt ce travail (celui de l'onglet par défaut, ou celui de la file)."""
        arret = arret or self.arret_dl
        signaler = lambda texte: poster(("dl_info", texte))
        with self._outils_reserves(arret):   # l'analyse et la file ne doivent pas écrire yt-dlp en même temps
            absent = outil_ytdlp() is None
            ytdlp, ffmpeg = installer_outils(signaler, arret)
            if absent:              # tout juste téléchargé : c'est la dernière version
                self.maj_ytdlp.noter_faite()
            elif self.maj_ytdlp.a_faire():
                signaler("Recherche d'une mise à jour de yt-dlp…")
                self.maj_ytdlp.chercher(ytdlp, arret)
        return ytdlp, ffmpeg

    def _poster_erreur(self, genre, action, e):
        """(Thread) Fin d'un travail par une erreur ou un arrêt. genre : « dl_fin » ou « loc_fin »."""
        journal.noter(f"{action} impossible", e)
        if isinstance(e, Interrompu):
            message = f"{action} arrêté{'e' if action == 'Analyse' else ''}.", "info"
        elif isinstance(e, requests.RequestException):
            message = f"{action} impossible : erreur réseau ({type(e).__name__}).", "erreur"
        else:
            message = f"{action} impossible : {e}", "erreur"
            if genre == "dl_fin":
                self.maj_ytdlp.noter_echec()
        self.messages.put((genre, *message))

    def _statut(self, texte, genre="info"):
        couleur = {"info": C["muet"], "ok": C["succes"], "erreur": C["danger"]}[genre]
        self.lbl_statut.configure(text=texte, foreground=couleur)
        if self.lecteur is not None:
            self.lecteur.statut(texte, genre)

    def _ecouter(self):
        """Relève les messages du thread de traduction (seul endroit où l'interface est mise à jour)."""
        try:
            while True:
                if self._quitte:    # un message pourrait lancer la vidéo suivante ou ouvrir une boîte
                    return
                genre, *args = self.messages.get_nowait()
                try:
                    getattr(self, f"_msg_{genre}")(*args)
                except Exception as e:
                    # Un message qui plante ne doit pas couper l'écoute (sinon la fin de série
                    # n'arrive jamais et les boutons restent verrouillés)
                    journal.noter(f"Erreur interne (message « {genre} »)", e)
        except queue.Empty:
            pass
        finally:
            if not self._quitte:
                self.root.after(80, self._ecouter)

    def _quitter(self):
        if self._quitte:        # deuxième clic sur la croix pendant la fermeture
            return
        if self.travail_en_cours and not messagebox.askyesno(
                "Traduction en cours", "Des traductions sont en cours. Quitter quand même ?"):
            return
        if (self.dl_en_cours or self.file_dl.en_cours) and not messagebox.askyesno(
                "Téléchargement en cours", "Un téléchargement est en cours. Quitter quand même ?"):
            return
        if (self.loc_en_cours or self.file_loc.en_cours) and not messagebox.askyesno(
                "Traitement en cours", "Une vidéo est en cours de traitement. Quitter quand même ?"):
            return
        self._quitte = True
        self.root.withdraw()    # la fenêtre disparaît tout de suite ; le ménage se fait derrière
        fin = time.monotonic() + 6
        for arret in (self.arret, self.arret_dl, self.file_dl.arret, self.arret_loc, self.file_loc.arret,
                      self.arret_ffmpeg):
            arret.set()
        # yt-dlp et ffmpeg ne doivent pas continuer seuls. Chacun est coupé dans son fil : taskkill peut
        # prendre plusieurs secondes, et la fermeture restait figée pendant ce temps
        coupes = [threading.Thread(target=arreter_processus, args=(proc,), daemon=True)
                  for proc in list(PROCESSUS_EN_COURS)]
        for fil in coupes:
            fil.start()
        if self.lecteur is not None:
            self.lecteur.fermer(attendre=True)
        # Les fils finissent leur ménage (copie des cookies, fichiers provisoires), 6 s au plus en tout
        while any(f.is_alive() for f in [*coupes, *self._fils]) and time.monotonic() < fin:
            self.root.update()
            time.sleep(0.02)
        self.root.destroy()


def main():
    # Texte net sur les écrans en 125 % / 150 % (sinon Windows étire une image floue)
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    # COM « STA » sur le fil de Tk, pour toute la vie de l'application. mpv initialise COM sur le
    # fil qui le crée et le désinitialise sur celui qui l'arrête : arrêté depuis Tk, il laissait ce
    # fil sans COM, et la boîte « Ouvrir » suivante se bloquait pour de bon (constaté le
    # 29/11/2026 sur l'exe : dialogue déplacé sur un autre fil, attendant Tk qui l'attendait).
    try:
        ctypes.windll.ole32.CoInitializeEx(None, 2)     # COINIT_APARTMENTTHREADED
    except Exception:
        pass
    # Barre des tâches : l'icône de l'application, pas celle de Python (lancé en script)
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SousTitres2000")
    except Exception:
        pass
    # Nom de classe fixe : sous Linux, le raccourci du menu (StartupWMClass) s'y rattache
    root = tk.Tk(className="SousTitres2000")
    echelle = root.winfo_fpixels("1i") / 96
    root.geometry(f"{int(800 * echelle)}x{int(840 * echelle)}")
    root.minsize(int(660 * echelle), int(720 * echelle))
    effacer_vieux_cookies()
    SubtitleToolApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()

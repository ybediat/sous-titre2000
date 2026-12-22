"""Lecteur vidéo intégré (mpv) pour relever les points d'ancrage à la milliseconde."""

import bisect
import os
import sys
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog

import journal
from commun import EXTENSIONS_VIDEO, WINDOWS, police, police_mono, secondes
from recalage import RE_BALISES, format_ecart, format_temps, vlc_time_to_timedelta
from theme import C, POLICE_GRAS, POLICE_PETITE, bouton_aide, poser_icone


# =====================================================================
# Lecteur vidéo intégré (mpv) pour relever les points d'ancrage
# =====================================================================
# mpv plutôt que VLC : testé le 29/11/2026, VLC 3 (libvlc) ne donne l'heure que par paliers
# d'environ 0,5 s, ne la met pas à jour image par image, et un saut en pause tombe sur l'image
# clé précédente (3 s trop tôt). mpv donne l'heure exacte de chaque image (1/24 s près).
DLL_MPV = "libmpv-2.dll"


def dossiers_mpv():
    """Où chercher libmpv-2.dll : à côté de l'application, puis dans Stremio (qui l'installe)."""
    dossiers = [Path(sys.argv[0]).resolve().parent, Path(__file__).resolve().parent]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        dossiers.append(Path(local) / "Programs" / "Stremio")
    dossiers += [Path(r"C:\Program Files\mpv"), Path(r"C:\Program Files\Stremio")]
    return dossiers


def charger_mpv():
    """Module python-mpv si libmpv est trouvée, sinon None. Importé à la demande : sans mpv,
    le reste de l'application marche normalement.
    Linux : libmpv s'installe avec le gestionnaire de paquets (libmpv2) et python-mpv la trouve
    seul ; on ne cherche pas de DLL."""
    for d in (dossiers_mpv() if WINDOWS else ()):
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


class LecteurVideo(tk.Toplevel):
    """Fenêtre de recalage complète : la vidéo (mpv, heure exacte à l'image près) et, à droite,
    tout le recalage (contexte, points, vérification, enregistrement). Tant qu'elle est ouverte,
    la fenêtre principale est réduite : on ne jongle pas entre deux fenêtres.

    Navigation libre dans tout le film (barre, ±1 min, « Aller à »), pour les sous-titres très
    décalés. La barre ne déplace la vidéo qu'au lâcher (pas d'images qui défilent pendant qu'on
    la tire) ; les ancres restent dans la première moitié.
    Sous l'image : les sous-titres tels qu'ils tomberaient avec le recalage estimé d'après les
    points déjà relevés.
    """
    TIC = 40  # ms entre deux rafraîchissements de l'heure et du sous-titre affiché

    def __init__(self, app, mpv, video):
        super().__init__(app.root)
        self.app = app
        self.title(f"Recalage — {video.name}")
        self.configure(background=C["bg"])
        self.e = e = self.winfo_fpixels("1i") / 96
        larg = min(int(1420 * e), self.winfo_screenwidth() - 60)
        haut = min(int(860 * e), self.winfo_screenheight() - 100)
        self.geometry(f"{larg}x{haut}+20+10")
        self.minsize(int(1000 * e), int(600 * e))
        self.video = video
        self.point_cale = None    # dernier point calé sur le son : celui que le bouton « revenir » annule
        self._cible = None        # (secondes, lecture) : saut à faire dès que la vidéo est chargée
        self._debuts = None       # (liste des sous-titres, leurs débuts) pour l'affichage
        self._glisse = False      # la barre de position est en train d'être tirée
        self._fermee = False
        self.mode = "points"     # « points » (relevés) ou « verif » (contrôle avant d'enregistrer)
        self._dernier_saut = 0.0  # time.time() du dernier saut demandé
        self._chargement = None   # time.time() du lancement de la vidéo, tant qu'elle n'est pas lue

        self._construire()
        self.update_idletasks()
        # Pas de sous-titres de mpv (ni fichier à côté, ni piste du MKV) : c'est nous qui affichons
        # les nôtres, avec le recalage en cours. Clavier et souris restent à la fenêtre Tk.
        self.m = None
        try:
            self.m = mpv.MPV(wid=str(self.ecran.winfo_id()), hr_seek="yes", sub_auto="no", sid="no",
                             keep_open="yes", input_default_bindings=False, input_vo_keyboard=False,
                             input_cursor=False, osc=False, osd_level=0, mute="yes")
            self._lancer(video)
        except Exception:
            # Pas de fenêtre vide laissée à l'écran ; mpv (s'il a démarré) s'arrête comme d'habitude
            self._fermee = True
            self.withdraw()
            if self.m is None:
                self.destroy()
            else:
                arret = threading.Thread(target=self._arreter_mpv, daemon=True)
                arret.start()
                self._detruire_apres(arret)
            raise
        self.protocol("WM_DELETE_WINDOW", self.fermer)
        self.mode_points()
        self.aller_au_point()
        self.focus_force()
        self._tic()

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------
    def _construire(self):
        e = self.e
        s = ttk.Style(self)
        s.configure("Lecteur.TButton", padding=(8, 6))
        s.configure("Grand.Accent.TButton", padding=(8, 9), font=POLICE_GRAS)

        def bouton(parent, texte, commande, style="Lecteur.TButton", cote="left", **kw):
            # takefocus=False : sinon Espace activerait AUSSI le bouton qui a le focus.
            # width négatif = largeur minimale (sinon ~11 caractères chacun)
            b = ttk.Button(parent, text=texte, command=commande, style=style, takefocus=False,
                           width=-5, **kw)
            b.pack(side=cote, padx=2)
            return b
        self._bouton = bouton

        # Panneau de droite posé AVANT la vidéo : il garde sa largeur quand la fenêtre rétrécit
        self.largeur_panneau = int(400 * e)
        panneau = ttk.Frame(self, style="Onglet.TFrame", padding=(16, 14), width=self.largeur_panneau)
        panneau.pack(side="right", fill="y")
        panneau.pack_propagate(False)
        self.panneau = panneau

        gauche = tk.Frame(self, background=C["bg"])
        gauche.pack(side="left", fill="both", expand=True)
        self.ecran = tk.Frame(gauche, background="black")
        self.ecran.pack(fill="both", expand=True)
        self.lbl_st = tk.Label(gauche, text="", background="black", foreground="white",
                               font=police(15), height=2, justify="center")
        self.lbl_st.pack(fill="x")
        self.lbl_st.bind("<Configure>", lambda ev: self.lbl_st.configure(wraplength=max(200, ev.width - 40)))

        # Barre de position + « Aller à »
        ligne = ttk.Frame(gauche, padding=(12, 10, 12, 2), style="Interne.TFrame")
        ligne.pack(fill="x")
        self.lbl_temps = ttk.Label(ligne, text="--:--:--.---", font=police_mono(15),
                                   background=C["carte"], width=13)
        self.lbl_temps.pack(side="left", padx=(0, 10))
        # side="right" : le premier posé est le plus à droite
        poser_icone(self._bouton(ligne, "Vidéo…", self.changer_video, cote="right"), "film").pack_configure(padx=(10, 0))
        self.entry_aller = ttk.Entry(ligne, width=10, font=police_mono(10))
        self.entry_aller.pack(side="right")
        self.entry_aller.bind("<Return>", lambda ev: (self.aller_a(), "break")[1])
        self.entry_aller.bind("<KP_Enter>", lambda ev: (self.aller_a(), "break")[1])
        ttk.Label(ligne, text="Aller à :", style="Carte.TLabel").pack(side="right", padx=(12, 6))
        self.lbl_duree = ttk.Label(ligne, text="", style="Carte.TLabel", font=police_mono(10))
        self.lbl_duree.pack(side="right", padx=(8, 0))
        self.curseur = ttk.Scale(ligne, from_=0, to=1000, orient="horizontal", takefocus=False,
                                 command=self._curseur_bouge)
        self.curseur.pack(side="left", fill="x", expand=True)
        self.curseur.bind("<ButtonPress-1>", self._curseur_pris)
        self.curseur.bind("<ButtonRelease-1>", self._curseur_lache)

        barre = ttk.Frame(gauche, padding=(12, 4, 12, 4), style="Interne.TFrame")
        barre.pack(fill="x")
        for texte, delta in (("−1 min", -60), ("−10 s", -10), ("−1 s", -1), ("−0,2 s", -0.2)):
            bouton(barre, texte, lambda d=delta: self.deplacer(d))
        poser_icone(bouton(barre, "Image", self.image_precedente), "chevron_g")
        poser_icone(bouton(barre, "", self.lecture_pause), "lecture_pause")
        poser_icone(bouton(barre, "Image", self.image_suivante), "chevron_d", cote="right")
        for texte, delta in (("+0,2 s", 0.2), ("+1 s", 1), ("+10 s", 10), ("+1 min", 60)):
            bouton(barre, texte, lambda d=delta: self.deplacer(d))

        bouton_aide(barre, "Raccourcis clavier\n"
                           "Espace : lecture / pause\n"
                           "← → : ±1 s · Maj + ← → : ±0,2 s\n"
                           "Virgule / point : image par image\n"
                           "Entrée : c'est ici\n\n"
                           "« C'est ici » n'a pas besoin d'être parfait : si la réplique vient après un "
                           "silence, l'application écoute le son et cale le point sur le début de la voix.\n\n"
                           "Sous l'image : les sous-titres placés d'après les points déjà relevés."
                    ).pack(side="right", padx=(8, 2))
        barre.configure(padding=(12, 4, 12, 10))

        self._construire_points(panneau)
        self._construire_verification(panneau)

        self.lbl_message = ttk.Label(panneau, text="", style="Carte.TLabel", justify="left",
                                     wraplength=self.largeur_panneau - 40, font=POLICE_PETITE)
        self.lbl_message.pack(side="bottom", fill="x", pady=(8, 0))

        # Un clic sur la vidéo peut lui donner le focus clavier : un clic ailleurs le reprend
        for w in (self.lbl_st, barre, ligne, panneau):
            w.bind("<Button-1>", lambda ev: self.focus_set(), add="+")

        for touche, action in (
                ("<space>", self.lecture_pause),
                ("<Left>", lambda: self.deplacer(-1)), ("<Right>", lambda: self.deplacer(1)),
                ("<Shift-Left>", lambda: self.deplacer(-0.2)), ("<Shift-Right>", lambda: self.deplacer(0.2)),
                ("<comma>", self.image_precedente), ("<period>", self.image_suivante),
                ("<Return>", self._entree), ("<KP_Enter>", self._entree)):
            self.bind(touche, lambda ev, a=action: self._touche(a))

    def _touche(self, action):
        # Pendant la saisie dans « Aller à », les touches servent à écrire
        if isinstance(self.focus_get(), (ttk.Entry, tk.Entry)):
            return None
        action()
        return "break"

    def _entree(self):
        if self.mode == "points":
            self.c_est_ici()

    def _texte(self, parent, style="CarteTexte.TLabel", text=""):
        return ttk.Label(parent, text=text, style=style, justify="left",
                         wraplength=self.largeur_panneau - 60)

    def _construire_points(self, panneau):
        f = self.cadre_points = ttk.Frame(panneau, style="Onglet.TFrame")
        haut = ttk.Frame(f, style="Onglet.TFrame")
        haut.pack(fill="x")
        self.lbl_point = ttk.Label(haut, text="", style="CarteSection.TLabel")
        self.lbl_point.pack(side="left")
        self.lbl_pastilles = ttk.Label(haut, text="", style="Pastilles.TLabel", background=C["carte"])
        self.lbl_pastilles.pack(side="left", padx=8)

        def carte(titre, actif):
            cadre = ttk.Frame(f, style="CarteActive.TFrame" if actif else "Carte.TFrame", padding=(12, 8))
            cadre.pack(fill="x", pady=4)
            entete = ttk.Label(cadre, text=titre,
                               style="CarteTitreActif.TLabel" if actif else "CarteTitre.TLabel")
            entete.pack(anchor="w")
            corps = self._texte(cadre, "CarteTexteActif.TLabel" if actif else "CarteTexte.TLabel")
            corps.pack(fill="x", pady=(3, 0))
            return entete, corps
        self.carte_avant = carte("AVANT", False)
        self.carte_actuel = carte("À RECALER", True)
        self.carte_apres = carte("APRÈS", False)

        self.lbl_releve = ttk.Label(f, text="", style="Carte.TLabel", justify="left",
                                    wraplength=self.largeur_panneau - 40)
        self.lbl_releve.pack(fill="x", pady=(6, 6))

        poser_icone(ttk.Button(f, text="C'est ici  (Entrée)", style="Grand.Accent.TButton", takefocus=False,
                               command=self.c_est_ici), "coche", accent=True).pack(fill="x", pady=(0, 6))
        nav = ttk.Frame(f, style="Onglet.TFrame")
        nav.pack(fill="x")
        # Toujours là, grisé tant qu'aucun point n'est calé sur le son : s'il apparaissait, il décalerait
        # les autres boutons au moment où l'on clique
        self.btn_annuler_calage = ttk.Button(f, text="Revenir à l'heure relevée", state="disabled", style="Lecteur.TButton", takefocus=False,
                                             command=lambda: self.app.annuler_calage(self.point_cale))
        self.btn_annuler_calage.pack(fill="x", pady=(6, 0))
        self.btn_point_prec = poser_icone(self._bouton(nav, "Point", self.app.prev_point), "chevron_g")
        self.btn_point_suiv = poser_icone(self._bouton(nav, "Point", self.app.next_point), "chevron_d", cote="right")
        self._bouton(nav, "Revoir", self.aller_au_point)
        nav2 = ttk.Frame(f, style="Onglet.TFrame")
        nav2.pack(fill="x", pady=(4, 0))
        self.btn_changer = self._bouton(nav2, "Changer de sous-titre", self.app.changer_ancre)
        self.btn_effacer = self._bouton(nav2, "Effacer le relevé", self.effacer_releve)

        ttk.Separator(f).pack(fill="x", pady=12)
        self.btn_verifier = ttk.Button(f, text="Vérifier et appliquer le recalage…", takefocus=False,
                                       style="Accent.TButton", command=self.app.finish_recalage)
        self.btn_verifier.pack(fill="x")

    def _construire_verification(self, panneau):
        f = self.cadre_verif = ttk.Frame(panneau, style="Onglet.TFrame")
        ttk.Label(f, text="Vérification du recalage", style="CarteSection.TLabel").pack(anchor="w")
        self.lbl_resume = ttk.Label(f, text="", style="Carte.TLabel", justify="left",
                                    font=police_mono(10), wraplength=self.largeur_panneau - 40)
        self.lbl_resume.pack(fill="x", pady=(8, 8))
        cadre = ttk.Frame(f, style="CarteActive.TFrame", padding=(12, 8))
        cadre.pack(fill="x", pady=4)
        self.lbl_verif_titre = ttk.Label(cadre, text="", style="CarteTitreActif.TLabel")
        self.lbl_verif_titre.pack(anchor="w")
        self.lbl_verif_texte = self._texte(cadre, "CarteTexteActif.TLabel")
        self.lbl_verif_texte.pack(fill="x", pady=(3, 0))
        self._texte(f, text="Ce sous-titre n'a pas servi au calcul. Sous l'image, il doit s'afficher "
                            "pile quand la réplique commence. Naviguez librement pour contrôler "
                            "d'autres passages : les sous-titres affichés sont déjà recalés."
                    ).pack(fill="x", pady=(8, 10))
        self._bouton(f, "Revoir ce passage", self.revoir_verification, cote="top").pack(fill="x", pady=2)
        poser_icone(ttk.Button(f, text="Enregistrer le recalage", style="Grand.Accent.TButton", takefocus=False,
                               command=self.enregistrer), "coche", accent=True).pack(fill="x", pady=(8, 2))
        poser_icone(self._bouton(f, "Retour aux points", self.mode_points, cote="top"), "chevron_g").pack(fill="x", pady=2)

    # ------------------------------------------------------------------
    # Panneau de droite
    # ------------------------------------------------------------------
    def statut(self, texte, genre="info"):
        couleur = {"info": C["muet"], "ok": C["succes"], "erreur": C["danger"]}[genre]
        self.lbl_message.configure(text=texte, foreground=couleur)

    def mode_points(self):
        self.mode = "points"
        self.cadre_verif.pack_forget()
        self.cadre_points.pack(fill="both", expand=True)
        self.rafraichir()

    def mode_verification(self):
        r = self.app.calcul_recalage()
        if r is None:
            self.statut("Relevez au moins un point avant de vérifier.", "erreur")
            return
        self.mode = "verif"
        self.statut("")
        self.cadre_points.pack_forget()
        self.cadre_verif.pack(fill="both", expand=True)
        scale, offset, resume = r
        n = len(self.app.points_saisis())
        self.lbl_resume.configure(text=f"{resume}\nd'après {n} point(s) sur {len(self.app.sample_indices)}")
        self.revoir_verification()

    def revoir_verification(self):
        app = self.app
        v = app.validation_index
        if v is None:
            self.lbl_verif_titre.configure(text="AUCUN SOUS-TITRE DE CONTRÔLE")
            self.lbl_verif_texte.configure(text="Fichier trop court : contrôlez un passage au choix.")
            return
        scale, offset = app.estimation()
        t = secondes(app.subs[v].start) * scale + offset
        self.lbl_verif_titre.configure(text=f"CONTRÔLE  ·  #{v + 1}  ·  attendu à {format_temps(t)}")
        self.lbl_verif_texte.configure(text=app.subs[v].text)
        self._aller(t - 3, True)

    def enregistrer(self):
        r = self.app.calcul_recalage()
        if r is None:
            return
        scale, offset, _ = r
        sortie = self.app.appliquer_recalage(scale, offset)
        if sortie is not None:
            self.mode_points()
            self.statut(f"{self.app.lbl_statut.cget('text')}. Les sous-titres affichés sont ceux du "
                        "nouveau fichier ; vous pouvez relever de nouveaux points pour affiner.", "ok")

    def effacer_releve(self):
        app = self.app
        app.entry_time.delete(0, "end")
        app.save_current()
        app._afficher_point()

    def _heure_attendue(self):
        """(heure vidéo où la réplique du point courant devrait commencer, d'où vient ce chiffre)."""
        app = self.app
        k = app.point
        if app.ancres_nouvelles[k] is not None:
            return app.ancres_nouvelles[k], "relevé"
        scale, offset = app.estimation(sauf=k)
        t = secondes(app.subs[app.sample_indices[k]].start) * scale + offset
        return t, ("estimé" if app.points_saisis(sauf=k) else "fichier")

    def rafraichir(self):
        """Recopie l'état du recalage (point courant, contexte, relevés) dans le panneau."""
        app = self.app
        if self._fermee or not app.subs or self.mode != "points":
            return
        n = len(app.sample_indices)
        k = app.point
        idx = app.sample_indices[k]
        sub = app.subs[idx]
        self.lbl_point.configure(text=f"Point {k + 1} sur {n}")
        self.lbl_pastilles.configure(text=" ".join(
            "◉" if j == k else ("●" if app.ancres_nouvelles[j] is not None else "○") for j in range(n)))
        self.carte_avant[1].configure(text=app._contexte(idx, -1))
        self.carte_apres[1].configure(text=app._contexte(idx, +1))
        silence = secondes(sub.start) - secondes(app.subs[idx - 1].end) if idx > 0 else None
        info = f"  ·  {format_ecart(silence)[1:]} de silence avant" if silence and silence >= 1 else ""
        self.carte_actuel[0].configure(text=f"À RECALER  ·  #{idx + 1}{info}")
        self.carte_actuel[1].configure(text=sub.text)
        t, origine = self._heure_attendue()
        calage = app.calage_du_point(k)
        par_le_son = f" (ajusté de {format_ecart(calage[1] - calage[0], 2)} d'après le son)" if calage else ""
        self.lbl_releve.configure(text={
            "relevé": f"✓ Relevé à {format_temps(t)}{par_le_son}",
            "estimé": f"Pas encore relevé · attendu vers {format_temps(t)} (d'après les autres points)",
            "fichier": f"Pas encore relevé · dans le fichier à {format_temps(t)}",
        }[origine], foreground=C["succes"] if origine == "relevé" else C["muet"])
        self.btn_point_prec.configure(state="normal" if k > 0 else "disabled")
        self.btn_point_suiv.configure(state="normal" if k < n - 1 else "disabled")
        nb = len(app.candidats[k])
        self.btn_changer.configure(state="normal" if nb > 1 else "disabled",
                                   text=f"Changer de sous-titre ({app.choix[k] + 1}/{nb})")
        self.btn_effacer.configure(state="normal" if origine == "relevé" else "disabled")
        self.btn_verifier.configure(state="normal" if app.points_saisis() else "disabled")
        # Le bouton vise le point affiché s'il a été ajusté, sinon le dernier qui l'a été
        ajustes = [j for j in app.calages if app.calage_du_point(j)]
        self.point_cale = k if k in ajustes else (ajustes[-1] if ajustes else None)
        if self.point_cale is None:
            self.btn_annuler_calage.configure(text="Revenir à l'heure relevée", state="disabled")
        else:
            self.btn_annuler_calage.configure(text=f"Point {self.point_cale + 1} : revenir à l'heure relevée",
                                              state="normal")

    # ------------------------------------------------------------------
    # Déplacements
    # ------------------------------------------------------------------
    def _temps(self):
        """Heure exacte de l'image affichée (secondes), ou None si la vidéo n'est pas chargée."""
        try:
            return self.m.time_pos
        except Exception:
            return None

    def _lancer(self, video):
        self.title(f"Recalage — {video.name}")
        self.video = video
        self.m.mute = True              # pas de son avant le premier saut
        self.m.play(str(video))
        self._chargement = time.time()

    def changer_video(self):
        app = self.app
        choisi = filedialog.askopenfilename(
            parent=self, title="Vidéo correspondant aux sous-titres",
            initialdir=str(app.file_path.parent),
            filetypes=[("Vidéos", " ".join(f"*{e}" for e in EXTENSIONS_VIDEO)), ("Tous", "*.*")])
        self.focus_force()
        if not choisi:
            return
        app.video = Path(choisi)
        app.video_srt = app.file_path.name
        self._lancer(app.video)
        self.statut("")
        self.aller_au_point()

    def _aller(self, t, lecture):
        """lecture : True = lire, False = pause, None = garder l'état actuel."""
        self._cible = (max(0.0, t), lecture)
        self._dernier_saut = time.time()
        self._appliquer_cible()

    def _appliquer_cible(self):
        if self._cible is None or self._temps() is None:
            return
        t, lecture = self._cible
        self._cible = None
        duree = self.m.duration
        if duree:
            t = min(t, max(0.0, duree - 1))
        self.m.seek(t, "absolute+exact")
        if lecture is not None:
            self.m.pause = not lecture
        self.m.mute = False

    def deplacer(self, delta):
        if self._cible is not None:      # un saut est déjà en attente : on le corrige
            t, lecture = self._cible
            self._aller(t + delta, lecture)
        elif self._temps() is not None:
            self.m.seek(delta, "relative+exact")

    def aller_a(self):
        texte = self.entry_aller.get().strip()
        td = vlc_time_to_timedelta(texte) if texte else None
        if td is None:
            self.statut(f"Heure « {texte} » non reconnue (ex. 1:23:45 ou 83:12).", "erreur")
            return
        self._aller(td.total_seconds(), None)
        self.focus_set()                # rend les raccourcis clavier

    def _curseur_pris(self, ev):
        self._glisse = True

    def _curseur_bouge(self, valeur):
        duree = self._duree()
        if self._glisse and duree:
            self.lbl_temps.configure(text="→ " + format_temps(float(valeur) / 1000 * duree)[:8])

    def _curseur_lache(self, ev):
        duree = self._duree()
        self._glisse = False
        if duree:
            self._aller(float(self.curseur.get()) / 1000 * duree, None)
        self.focus_set()

    def piste_audio(self):
        """Rang (0, 1…) de la piste audio écoutée, ou None si la vidéo n'a pas de son."""
        try:
            piste = self.m.aid
            if isinstance(piste, int) and piste > 0:
                return piste - 1
            # PC sans sortie son : mpv n'écoute aucune piste, mais la vidéo en a peut-être une
            return 0 if any(p.get("type") == "audio" for p in self.m.track_list) else None
        except Exception:
            return None

    def origine_du_temps(self):
        """Heure inscrite dans le fichier pour ce que mpv appelle zéro."""
        try:
            return float(self.m.demuxer_start_time or 0)
        except Exception:
            return 0.0

    def _duree(self):
        try:
            return self.m.duration
        except Exception:
            return None

    def lecture_pause(self):
        if self._temps() is not None:
            self.m.pause = not self.m.pause

    def image_suivante(self):
        if self._temps() is not None:
            self.m.frame_step()        # met aussi en pause

    def image_precedente(self):
        if self._temps() is not None:
            self.m.frame_back_step()

    # ------------------------------------------------------------------
    # Points d'ancrage
    # ------------------------------------------------------------------
    def aller_au_point(self):
        """Va 4 s avant l'endroit où la réplique du point courant devrait commencer, et lit."""
        if not self.app.subs or self._fermee:
            return
        if self.mode != "points":
            self.mode_points()
        t, _ = self._heure_attendue()
        self._aller(t - 4, True)

    def c_est_ici(self):
        # Juste après un saut (ex. Entrée appuyée deux fois : le 1er relevé envoie au point
        # suivant), l'image affichée n'est pas celle qu'on a regardée : on ignore
        if self._temps() is None or self._cible is not None or time.time() - self._dernier_saut < 0.6:
            return
        self.m.pause = True
        t = self._temps()
        if t is None:
            return
        app = self.app
        k, j = app.point, app.point_en_conflit(app.point, t)
        if j is not None:
            a_k, a = app.ancres_anciennes[k], app.ancres_anciennes[j]
            self.statut(f"Pas enregistré : le point {j + 1} est relevé à {format_temps(app.ancres_nouvelles[j])}, or ce "
                        f"sous-titre vient {'après' if a_k > a else 'avant'} lui dans le film. "
                        f"Vérifiez l'image, ou effacez le relevé du point {j + 1}.", "erreur")
            return
        if self.app.valider_depuis_lecteur(t):
            self.aller_au_point()
            return
        manquants = len(self.app.sample_indices) - len(self.app.points_saisis())
        if manquants:
            self.statut(f"Point relevé à {format_temps(t)}. Il reste {manquants} point(s) vide(s) : "
                        "« ‹ Point » pour y revenir.", "ok")
        else:
            self.statut(f"Point relevé à {format_temps(t)}. Tous les points sont relevés : "
                        "« Vérifier et appliquer le recalage ».", "ok")

    # ------------------------------------------------------------------
    def _sous_titre_a(self, t):
        """Texte du sous-titre visible à t (secondes vidéo) avec le recalage estimé."""
        subs = self.app.subs
        if not subs:
            return ""
        if self._debuts is None or self._debuts[0] is not subs:
            self._debuts = (subs, [secondes(s.start) for s in subs])
        scale, offset = self.app.estimation()
        if scale <= 0:                  # relevés incohérents : pas d'affichage possible
            return ""
        origine = (t - offset) / scale
        i = bisect.bisect_right(self._debuts[1], origine) - 1
        if 0 <= i < len(subs) and origine < secondes(subs[i].end):
            return RE_BALISES.sub("", subs[i].text)
        return ""

    def _tic(self):
        if self._fermee:
            return
        try:
            self._appliquer_cible()
            t = self._temps()
            duree = self._duree()
            if t is not None:
                self._chargement = None
            elif self._chargement is not None and time.time() - self._chargement > 8:
                self._chargement = None
                self.statut("Cette vidéo ne se lit pas (fichier abîmé ou format inconnu). "
                            "« Vidéo… » pour en choisir une autre.", "erreur")
            if t is not None and not self._glisse:
                self.lbl_temps.configure(text=format_temps(t))
                if duree:
                    self.curseur.set(t / duree * 1000)
                    self.lbl_duree.configure(text="/ " + format_temps(duree)[:8])
            if t is not None:
                texte = self._sous_titre_a(t)
                if self.lbl_st.cget("text") != texte:
                    self.lbl_st.configure(text=texte)
        except Exception as e:
            journal.noter("Suivi de la lecture", e)     # répétée à chaque instant : notée une seule fois
        self.after(self.TIC, self._tic)

    def fermer(self, attendre=False):
        """Arrête mpv puis détruit la fenêtre.

        mpv est arrêté dans un fil à part pendant que Tk continue de traiter ses messages : en
        s'arrêtant, mpv détruit l'image qu'il a incrustée dans notre fenêtre, et Windows fait
        alors attendre mpv sur le fil de Tk. Arrêter mpv depuis le fil de Tk pouvait donc tout
        bloquer (gel constaté sur l'exe compilé). La fenêtre n'est détruite qu'après mpv.
        attendre=True (en quittant l'application) : on attend la fin de mpv, au plus 3 s."""
        if self._fermee:
            return
        self._fermee = True
        try:
            self.m.pause = True
        except Exception:
            pass
        self.withdraw()
        self.app.lecteur_ferme()
        arret = threading.Thread(target=self._arreter_mpv, daemon=True)
        arret.start()
        if attendre:
            fin = time.time() + 3
            while arret.is_alive() and time.time() < fin:
                self.update()
                time.sleep(0.02)
            self.destroy()
        else:
            self._detruire_apres(arret)

    def _arreter_mpv(self):
        try:
            self.m.terminate()
        except Exception:
            pass

    def _detruire_apres(self, arret, essais=100):
        if arret.is_alive() and essais > 0:
            self.after(50, lambda: self._detruire_apres(arret, essais - 1))
        else:
            self.destroy()

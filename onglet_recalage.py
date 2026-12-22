"""Onglet « Recalage » : points relevés, lecteur intégré, enregistrement du SRT recalé."""

import copy
import threading
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import journal
from calage_son import CALME_AVANT, RAYON, trouver_debut
from commun import EXTENSIONS_VIDEO, WINDOWS, chemin_version, police_mono, secondes
from fichier_srt import Heure
from lecteur import charger_mpv, LecteurVideo
from recalage import (
    CONTEXTE, alerte_points_proches, calculer_recalage, choisir_ancres, choisir_validation, deviner_video,
    format_ecart, format_temps, lire_srt, texte_brut, vlc_time_to_timedelta
)
from telechargement import DOSSIER_OUTILS, TAILLE_FFMPEG, dossier_ffmpeg, installer_outils
from theme import C, bouton_aide, poser_icone


class OngletRecalage:
    """Partie de l'application (voir soustitre20003.SubtitleToolApp) : self y est la fenêtre entière."""

    def _preparer_recalage(self):
        """État de l'onglet au lancement."""
        self.subs = None
        self.file_path = None
        self.sample_indices = []
        self.ancres_anciennes = []   # secondes, temps actuels des points d'ancrage
        self.ancres_nouvelles = []   # secondes saisies par l'utilisateur (None = non renseigné)
        self.saisies = []
        self.point = 0
        self.validation_index = None
        self.calages = {}            # point -> (heure relevée, heure calée sur le son)
        self.calages_en_cours = 0    # écoutes du son pas encore finies
        self.calages_a_faire = []    # (point, heure relevée) à écouter dès que ffmpeg sera installé
        self.ffmpeg_refuse = False   # refusé par l'utilisateur : on ne redemande pas avant le prochain lancement
        self.ffmpeg_en_cours = False
        self.arret_ffmpeg = threading.Event()
        self._verif_en_attente = False
        self.candidats = []          # par point : indices des sous-titres possibles (meilleur d'abord)
        self.choix = []              # par point : rang du candidat retenu
        self.lecteur = None          # fenêtre LecteurVideo ouverte, ou None
        self.video = None            # dernière vidéo ouverte dans le lecteur
        self.video_srt = None        # nom du SRT pour lequel elle a été prise

    def _carte(self, parent, titre, actif):
        cadre = ttk.Frame(parent, style="CarteActive.TFrame" if actif else "Carte.TFrame", padding=(14, 10))
        cadre.pack(fill="both" if actif else "x", expand=actif, pady=4)
        entete = ttk.Label(cadre, text=titre, style="CarteTitreActif.TLabel" if actif else "CarteTitre.TLabel")
        entete.pack(anchor="w")
        corps = ttk.Label(cadre, text="", justify="left", anchor="nw",
                          style="CarteTexteActif.TLabel" if actif else "CarteTexte.TLabel")
        corps.pack(fill="both", expand=True, pady=(4, 0))
        # Le texte se replie à la largeur de la carte, quelle que soit la taille de la fenêtre
        cadre.bind("<Configure>", lambda e: corps.configure(wraplength=max(100, e.width - 32)))
        return entete, corps

    def _construire_recalage(self):
        f = self.onglet_recalage
        haut = ttk.Frame(f, style="Interne.TFrame")
        haut.pack(fill="x")
        self.lbl_point = ttk.Label(haut, text="", style="CarteSection.TLabel")
        self.lbl_point.pack(side="left")
        self.lbl_pastilles = ttk.Label(haut, text="", style="Pastilles.TLabel", background=C["carte"])
        self.lbl_pastilles.pack(side="left", padx=10)
        bouton_aide(haut, "Repérez dans la vidéo le moment où la réplique encadrée commence.\n\n"
                          "Le plus précis : « Lecteur intégré », qui relève l'heure à la milliseconde. "
                          "Sinon, saisissez l'heure lue dans votre lecteur (01:23:45.600 · 83:12 · 1h20m5s).\n\n"
                          "Réplique ambiguë ? « Changer de sous-titre » en propose une autre au même endroit."
                    ).pack(side="left")
        self.btn_renum = ttk.Button(haut, text="Trier et renuméroter", command=self.run_renumbering)
        self.btn_renum.pack(side="right")

        ttk.Frame(f, style="Interne.TFrame", height=8).pack(fill="x")

        self.carte_prec = self._carte(f, "PRÉCÉDENT", actif=False)
        self.carte_actuel = self._carte(f, "À RECALER", actif=True)
        self.carte_suiv = self._carte(f, "SUIVANT", actif=False)

        bas = ttk.Frame(f, style="Interne.TFrame")
        bas.pack(fill="x", pady=(12, 0))
        ttk.Label(bas, text="Apparaît à :", style="Carte.TLabel").pack(side="left")
        self.entry_time = ttk.Entry(bas, width=14, font=police_mono(11))
        self.entry_time.pack(side="left", padx=8)
        self.entry_time.bind("<Return>", lambda e: self.next_point())
        self.btn_prec = poser_icone(ttk.Button(bas, style="Icone.TButton", command=self.prev_point), "chevron_g")
        self.btn_prec.pack(side="left", padx=(4, 2))
        self.btn_suiv = poser_icone(ttk.Button(bas, style="Icone.TButton", command=self.next_point), "chevron_d")
        self.btn_suiv.pack(side="left", padx=2)
        self.btn_appliquer = poser_icone(ttk.Button(bas, text="Appliquer le recalage", style="Accent.TButton",
                                                    command=self.finish_recalage), "coche", accent=True)
        self.btn_appliquer.pack(side="right")

        outils = ttk.Frame(f, style="Interne.TFrame")
        outils.pack(fill="x", pady=(8, 0))
        self.btn_lecteur = poser_icone(ttk.Button(outils, text="Lecteur intégré…", command=self.ouvrir_lecteur), "film")
        self.btn_lecteur.pack(side="left")
        self.btn_changer = ttk.Button(outils, text="Changer de sous-titre", command=self.changer_ancre)
        self.btn_changer.pack(side="left", padx=8)
        self.btn_vers_video = poser_icone(ttk.Button(outils, text="Intégrer à la vidéo…",
                                                     command=self._recalage_vers_locale), "film")
        self.btn_vers_video.pack(side="right")

    def select_file(self):
        f = filedialog.askopenfilename(title="Sélectionner un fichier SRT", filetypes=[("Sous-titres SRT", "*.srt")])
        if f:
            self.ouvrir_srt(Path(f))

    def ouvrir_srt(self, chemin):
        """Ouvre un SRT pour le recalage (et la file de traduction). Renvoie True si c'est fait."""
        try:
            subs, encodage = lire_srt(chemin)
            if len(subs) == 0:
                raise ValueError("aucun sous-titre trouvé dans ce fichier.")
        except Exception as e:
            messagebox.showerror("Erreur de lecture", f"Impossible de lire le fichier SRT.\n{e}")
            return False
        if self.lecteur is not None:    # il montre la vidéo de l'ancien fichier
            self.lecteur.fermer()
        self.subs = subs
        self._ajouter_noms_detectes(subs)
        self._remplacer_fichier_courant(Path(chemin))
        self._preparer_ancres()
        self._afficher_point()
        self._statut(f"Fichier chargé ({encodage}) : {self.file_path.name}", "ok")
        return True

    def _remplacer_fichier_courant(self, nouveau, version=False):
        """Le fichier courant change : la file de traduction suit. version : `nouveau` est une nouvelle
        version du fichier courant (recalée…) et prend sa place. Sinon c'est un autre fichier : il ne
        remplace que celui qu'« Ouvrir » avait mis là, jamais un fichier ajouté exprès."""
        ancien, liste = self.file_path, self.fichiers_trad
        remplace = ancien in liste and ancien != nouveau and (version or ancien == self.fichier_auto)
        if nouveau in liste:
            if remplace:
                liste.remove(ancien)
                self.fichier_auto = None
        else:
            if remplace:
                liste[liste.index(ancien)] = nouveau
            else:
                liste.append(nouveau)
            if not version or ancien == self.fichier_auto:
                self.fichier_auto = nouveau
        self.file_path = nouveau
        self.lbl_fichier.configure(text=f"{nouveau.name} · {len(self.subs)} sous-titres")
        self._rafraichir_taches()

    def _preparer_ancres(self):
        """4 points d'ancrage, chacun choisi dans sa tranche entre le 10e sous-titre et le milieu
        du fichier, parmi les sous-titres faciles à repérer (voir note_ancre)."""
        self.candidats = choisir_ancres(self.subs)
        self.choix = [0] * len(self.candidats)
        self.sample_indices = [c[0] for c in self.candidats]
        self.ancres_anciennes = [secondes(self.subs[i].start) for i in self.sample_indices]
        self.ancres_nouvelles = [None] * len(self.sample_indices)
        self.saisies = [""] * len(self.sample_indices)
        self.calages = {}
        self.point = 0
        self._maj_validation()

    def _maj_validation(self):
        self.validation_index = choisir_validation(self.subs, self.sample_indices)

    def changer_ancre(self):
        """Remplace le sous-titre du point courant par le candidat suivant de la même tranche."""
        if not self.subs:
            return
        k = self.point
        if len(self.candidats[k]) < 2:
            self._statut("Pas d'autre sous-titre disponible pour ce point.", "erreur")
            return
        self.choix[k] = (self.choix[k] + 1) % len(self.candidats[k])
        idx = self.candidats[k][self.choix[k]]
        self.sample_indices[k] = idx
        self.ancres_anciennes[k] = secondes(self.subs[idx].start)
        self.ancres_nouvelles[k] = None     # l'heure saisie valait pour l'ancien sous-titre
        self.saisies[k] = ""
        self._maj_validation()
        self._afficher_point()
        if self.lecteur is not None:
            self.lecteur.aller_au_point()

    def points_saisis(self, sauf=None):
        return [(a, n) for k, (a, n) in enumerate(zip(self.ancres_anciennes, self.ancres_nouvelles))
                if n is not None and k != sauf]

    def estimation(self, sauf=None):
        """(scale, offset) d'après les points déjà saisis ; (1, 0) s'il n'y en a aucun."""
        points = self.points_saisis(sauf)
        if not points:
            return 1.0, 0.0
        scale, offset, _ = calculer_recalage(points)
        return scale, offset

    def _contexte(self, idx, sens):
        """Les CONTEXTE sous-titres avant (sens=-1) ou après (sens=+1), avec leur écart par
        rapport à celui à recaler : « −4,2 s  ·  Texte »."""
        t0 = secondes(self.subs[idx].start)
        rang = range(idx - CONTEXTE, idx) if sens < 0 else range(idx + 1, idx + 1 + CONTEXTE)
        lignes = []
        for j in rang:
            if 0 <= j < len(self.subs):
                texte = texte_brut(self.subs[j].text)
                if len(texte) > 110:
                    texte = texte[:107] + "…"
                lignes.append(f"{format_ecart(secondes(self.subs[j].start) - t0):>8}   {texte}")
        return "\n".join(lignes) or "—"

    def _afficher_point(self):
        actif = bool(self.subs)
        etat = "normal" if actif else "disabled"
        for w in (self.entry_time, self.btn_prec, self.btn_suiv, self.btn_appliquer, self.btn_renum,
                  self.btn_changer, self.btn_lecteur):
            w.configure(state=etat)
        if not actif:
            self.lbl_point.configure(text="Aucun fichier")
            self.lbl_pastilles.configure(text="")
            self.carte_prec[1].configure(text="")
            self.carte_actuel[0].configure(text="À RECALER")
            self.carte_actuel[1].configure(text="Ouvrez un fichier SRT pour commencer.")
            self.carte_suiv[1].configure(text="")
            return

        n = len(self.sample_indices)
        self.lbl_point.configure(text=f"Point d'ancrage {self.point + 1} sur {n}")
        self.lbl_pastilles.configure(text=" ".join(
            "◉" if k == self.point else ("●" if self.ancres_nouvelles[k] is not None else "○")
            for k in range(n)))
        idx = self.sample_indices[self.point]
        sub = self.subs[idx]
        self.carte_prec[0].configure(text="AVANT")
        self.carte_prec[1].configure(text=self._contexte(idx, -1))
        silence = secondes(sub.start) - secondes(self.subs[idx - 1].end) if idx > 0 else None
        info = f"  ·  {format_ecart(silence)[1:]} de silence avant" if silence and silence >= 1 else ""
        self.carte_actuel[0].configure(
            text=f"À RECALER  ·  #{idx + 1}  ·  {format_temps(secondes(sub.start))}{info}")
        self.carte_actuel[1].configure(text=sub.text)
        self.carte_suiv[0].configure(text="APRÈS")
        self.carte_suiv[1].configure(text=self._contexte(idx, +1))
        nb = len(self.candidats[self.point])
        self.btn_changer.configure(state="normal" if nb > 1 else "disabled",
                                   text=f"Changer de sous-titre ({self.choix[self.point] + 1}/{nb})")
        self.btn_prec.configure(state="normal" if self.point > 0 else "disabled")
        self.btn_suiv.configure(state="normal" if self.point < n - 1 else "disabled")
        self.entry_time.delete(0, "end")
        self.entry_time.insert(0, self.saisies[self.point])
        if self.lecteur is None:
            self.entry_time.focus_set()
        else:                       # le lecteur reprend tout le recalage : il suit le point courant
            self.lecteur.rafraichir()

    def save_current(self):
        texte = self.entry_time.get().strip()
        self.saisies[self.point] = texte
        if not texte:
            self.ancres_nouvelles[self.point] = None
            return True
        td = vlc_time_to_timedelta(texte)
        if td is None:
            messagebox.showwarning("Format invalide", f"Le format de temps « {texte} » n'est pas reconnu.")
            return False
        self.ancres_nouvelles[self.point] = td.total_seconds()
        return True

    def next_point(self):
        if not self.subs or not self.save_current():
            return
        if self.point < len(self.sample_indices) - 1:
            self.point += 1
        self._afficher_point()
        if self.lecteur is not None:
            self.lecteur.aller_au_point()

    def prev_point(self):
        if not self.subs or not self.save_current():
            return
        if self.point > 0:
            self.point -= 1
        self._afficher_point()
        if self.lecteur is not None:
            self.lecteur.aller_au_point()

    def calcul_recalage(self):
        """(scale, offset, résumé lisible) d'après les points saisis, ou None s'il n'y en a aucun."""
        points = self.points_saisis()
        if not points:
            return None
        scale, offset, simple = calculer_recalage(points)
        lignes = [f"Décalage : {offset:+.3f} s"]
        if simple:
            lignes.append("Mode décalage simple (pas de dérive de vitesse détectée).")
        else:
            lignes.append(f"Étirement : {scale:.6f} ({(scale - 1) * 100:+.3f} %)")
            # À 25 im/s le film dure moins longtemps qu'à 23,976 : les heures rétrécissent (× 0,959)
            if 0.959 < scale < 0.961:
                lignes.append("(Probable conversion 23,976 ou 24 → 25 im/s)")
            if 1.040 < scale < 1.043:
                lignes.append("(Probable conversion 25 → 23,976 ou 24 im/s)")
            if not 0.9 < scale < 1.1:
                lignes.append("⚠ Étirement inhabituel : un point est sans doute mal relevé.")
        alerte = alerte_points_proches(points, max(secondes(s.end) for s in self.subs), simple)
        if alerte:
            lignes.append(alerte)
        return scale, offset, "\n".join(lignes)

    def _reprendre_verification(self, lecteur):
        self._verif_en_attente = False
        if self.lecteur is lecteur:     # sinon le lecteur a été fermé entre-temps : demande abandonnée
            self.finish_recalage()

    def finish_recalage(self):
        if self.calages_en_cours:       # le dernier point relevé est encore à l'écoute : une seconde, en général
            self._statut("Calage du dernier point sur le son…")
            if not self._verif_en_attente:      # deux clics ne doivent pas ouvrir deux vérifications
                self._verif_en_attente = True
                self.root.after(100, self._reprendre_verification, self.lecteur)
            return
        if not self.subs or not self.save_current():
            return
        r = self.calcul_recalage()
        if r is None:
            self._statut("Aucun point de recalage saisi.", "erreur")
            return
        if self.lecteur is not None:     # vérification dans le lecteur, qu'on garde en main
            self.lecteur.mode_verification()
            return
        scale, offset, msg = r
        if self.validation_index is not None:
            v = self.subs[self.validation_index]
            predit = secondes(v.start) * scale + offset
            extrait = " ".join(v.text.split())[:60]
            msg += (f"\n\n— Vérification —\nLe sous-titre #{self.validation_index + 1} « {extrait} » "
                    f"devrait apparaître à {format_temps(predit)}.\nContrôlez-le dans votre vidéo.")
        if messagebox.askyesno("Confirmer le recalage", msg + "\n\nAppliquer ?"):
            self.appliquer_recalage(scale, offset)

    def appliquer_recalage(self, scale, offset):
        if scale <= 0:      # points inversés ou au même instant : le fichier serait détruit
            messagebox.showerror("Recalage impossible", "Deux points se contredisent (même heure, ou ordre inversé). "
                                                        "Vérifiez les heures relevées.")
            return None
        # Sur une copie : si l'enregistrement échoue, self.subs reste intact (sinon un 2e essai
        # appliquerait le décalage deux fois)
        subs = copy.deepcopy(self.subs)
        for sub in subs:
            sub.start = Heure(round(max(0.0, secondes(sub.start) * scale + offset) * 1000))
            sub.end = Heure(round(max(0.0, secondes(sub.end) * scale + offset) * 1000))
        # Ce qui tombe entièrement avant le début de la vidéo s'empilait à 00:00:00 : retiré
        gardes = [sub for sub in subs if sub.end.ordinal > 0]
        retires = len(subs) - len(gardes)
        if not gardes:
            messagebox.showerror("Recalage impossible", "Avec ces points, tous les sous-titres tomberaient avant le "
                                                        "début de la vidéo. Vérifiez les heures saisies.")
            return None
        libelle = "Recalage enregistré"
        if retires:
            subs.data = gardes
            for i, sub in enumerate(subs, 1):
                sub.index = i
            s = "s" if retires > 1 else ""
            libelle += f" ({retires} sous-titre{s} d'avant le début de la vidéo retiré{s})"
        return self._enregistrer_version(subs, "recale", libelle)

    def ouvrir_lecteur(self):
        if not self.subs:
            return
        if self.lecteur is not None:
            self.lecteur.lift()
            self.lecteur.focus_force()
            return
        mpv = charger_mpv()
        if mpv is None:
            if WINDOWS:
                besoin = ("Le lecteur intégré a besoin de mpv (fichier libmpv-2.dll) et du module python-mpv.\n"
                          "Stremio l'installe ; sinon, copiez libmpv-2.dll à côté de l'application.")
            else:
                besoin = ("Le lecteur intégré a besoin de la bibliothèque libmpv et du module python-mpv.\n"
                          "Sous Ubuntu : sudo apt install libmpv2 (libmpv1 sur les anciennes versions),\n"
                          "puis python -m pip install python-mpv.")
            messagebox.showerror("Lecteur indisponible",
                                 f"{besoin}\n\nEn attendant, vous pouvez saisir les heures à la main.")
            return
        # La vidéo qui porte le nom du SRT ; sinon celle déjà choisie pour CE sous-titre (« film »
        # vaut aussi pour « film_recalé ») — jamais celle d'un autre épisode du même dossier
        video = deviner_video(self.file_path)
        if video is None and self._video_du_meme_film():
            video = self.video
        if video is None or not video.exists():
            choisi = filedialog.askopenfilename(
                title="Vidéo correspondant aux sous-titres", initialdir=str(self.file_path.parent),
                filetypes=[("Vidéos", " ".join(f"*{e}" for e in EXTENSIONS_VIDEO)), ("Tous", "*.*")])
            if not choisi:
                return
            video = Path(choisi)
        self.video = video
        self.video_srt = self.file_path.name
        installer_ffmpeg = self._demander_ffmpeg()      # avant d'ouvrir : la question ne coupe pas le film
        try:
            self.lecteur = LecteurVideo(self, mpv, video)
            self.root.iconify()     # tout le recalage se fait dans le lecteur
            if installer_ffmpeg:
                self._installer_ffmpeg()
        except Exception as e:
            self.lecteur = None
            journal.noter("Ouverture du lecteur", e)
            messagebox.showerror("Lecteur indisponible", f"Impossible d'ouvrir la vidéo.\n{e}")

    def lecteur_ferme(self):
        self.lecteur = None
        if self._quitte:        # la fenêtre principale ne doit pas réapparaître
            return
        self.root.deiconify()
        self._afficher_point()

    def valider_depuis_lecteur(self, t):
        """« C'est ici » dans le lecteur : t (secondes) devient l'heure du point courant.
        Renvoie True s'il reste un point suivant (on y est passé)."""
        if not self.subs:
            return False
        self.entry_time.delete(0, "end")
        self.entry_time.insert(0, format_temps(t))
        if not self.save_current():
            return False
        self.calages.pop(self.point, None)      # nouveau relevé : l'ancien ajustement ne compte plus
        self._caler_sur_le_son(self.point)
        suite = self.point < len(self.sample_indices) - 1
        if suite:
            self.point += 1
        self._afficher_point()
        n = len(self.points_saisis())
        self._statut(f"Point relevé à {format_temps(t)} ({n}/{len(self.sample_indices)} saisis).", "ok")
        return suite

    # --- Calage d'un point sur le début de la voix (voir calage_son.py) ---
    def _caler_sur_le_son(self, k):
        """Écoute le son autour de l'heure relevée du point k, sans faire attendre : le point suivant
        s'affiche tout de suite, et la réponse arrive par _msg_calage."""
        ffmpeg, piste = dossier_ffmpeg(), self.lecteur.piste_audio()
        rayon = self._rayon_de_calage(k)
        if piste is None:       # vidéo muette
            return
        self.calages_en_cours += 1
        if ffmpeg is None:
            if self.ffmpeg_en_cours:
                self.calages_a_faire.append((k, self.ancres_nouvelles[k]))
            self.messages.put(("calage", k, self.ancres_nouvelles[k], None, "pas de ffmpeg"))
            return
        if not rayon:
            self.messages.put(("calage", k, self.ancres_nouvelles[k], None, "pas de silence"))
            return
        self._lancer_fil(self._travail_calage, ffmpeg, self.lecteur.video, k, self.ancres_nouvelles[k], piste,
                         rayon, self.lecteur.origine_du_temps())

    def _demander_ffmpeg(self):
        """Vrai s'il faut installer ffmpeg et que l'utilisateur est d'accord. Sans lui, le son ne peut pas
        être écouté : cela arrive au premier lancement, dans un dossier tout neuf."""
        if self.ffmpeg_refuse or self.ffmpeg_en_cours or dossier_ffmpeg() is not None:
            return False
        accord = messagebox.askyesno(
            "Caler sur le début des phrases",
            "Pour caler les sous-titres sur le début exact des phrases, l'application écoute le son de la vidéo "
            f"avec ffmpeg, qui n'est pas encore installé.\n\nLe télécharger depuis GitHub ({TAILLE_FFMPEG}, une seule "
            f"fois) ? Il sera rangé dans :\n{DOSSIER_OUTILS}\n\nVous pourrez commencer le recalage pendant ce temps. "
            "Si vous refusez, le recalage marche aussi, avec les heures que vous relevez.")
        self.ffmpeg_refuse = not accord
        return accord

    def _installer_ffmpeg(self):
        self.ffmpeg_en_cours = True
        self._statut("Installation de ffmpeg en cours : vous pouvez commencer.", "info")
        self._lancer_fil(self._travail_ffmpeg)

    def _travail_ffmpeg(self):
        """(Thread) Installe ffmpeg pendant que l'utilisateur relève ses points."""
        erreur = None
        try:
            with self._outils_reserves(self.arret_ffmpeg):
                installer_outils(lambda texte: None, self.arret_ffmpeg, besoin_ytdlp=False)
        except Exception as e:
            erreur = e
            if not self._quitte:
                journal.noter("Installation de ffmpeg pour le calage", e)
        self.messages.put(("ffmpeg_calage", erreur))

    def _msg_ffmpeg_calage(self, erreur):
        self.ffmpeg_en_cours = False
        a_faire, self.calages_a_faire = self.calages_a_faire, []
        if erreur is not None:
            self._statut("ffmpeg n'a pas pu être installé : les heures relevées sont gardées telles quelles.", "erreur")
            return
        self._statut("ffmpeg est prêt : les points seront calés sur le début des phrases.", "ok")
        if self.lecteur is None or self.lecteur.mode != "points":      # à la vérification, plus rien ne bouge
            return
        for k, t in a_faire:        # points relevés pendant l'installation, s'ils n'ont pas changé depuis
            if k < len(self.ancres_nouvelles) and self.ancres_nouvelles[k] == t:
                self._caler_sur_le_son(k)

    def _rayon_de_calage(self, k):
        """Jusqu'où chercher le début de la réplique du point k (secondes) ; 0 si elle ne vient pas après un
        silence : le son ne montrerait que le début de la réplique d'avant."""
        i = self.sample_indices[k]
        debut = secondes(self.subs[i].start)
        rayon = RAYON
        if i > 0:
            if debut - secondes(self.subs[i - 1].end) < CALME_AVANT:
                return 0
            rayon = min(rayon, (debut - secondes(self.subs[i - 1].start)) / 2)
        if i + 1 < len(self.subs):      # à mi-chemin des répliques voisines, on trouverait la leur
            rayon = min(rayon, (secondes(self.subs[i + 1].start) - debut) / 2)
        return max(0, rayon)

    def _travail_calage(self, ffmpeg, video, k, t, piste, rayon, origine):
        """(Thread) Cherche le début de la voix près de t."""
        trouve, lu = None, False
        try:
            trouve = trouver_debut(ffmpeg, video, t, piste, rayon, origine)
            lu = True
        except Exception as e:
            if not self._quitte:        # en quittant, ffmpeg est coupé exprès
                journal.noter("Calage d'un point sur le son", e)
        self.messages.put(("calage", k, t, trouve, lu))

    def _msg_calage(self, k, t, trouve, lu=True):
        """trouve : heure du début de la voix, ou None ; lu : le son a pu être écouté,
        ou « pas de silence » s'il ne servait à rien de l'écouter,
        ou « pas de ffmpeg »."""
        self.calages_en_cours -= 1
        # Le point a pu changer pendant l'écoute (autre relevé, autre sous-titre, autre fichier, heure en
        # train d'être tapée)
        if k >= len(self.ancres_nouvelles) or self.ancres_nouvelles[k] is None \
                or abs(self.ancres_nouvelles[k] - t) > 0.002 \
                or (k == self.point and self.entry_time.get().strip() != self.saisies[k]):
            return
        if not lu:
            self._statut(f"Point {k + 1} : le son de la vidéo n'a pas pu être lu. L'heure relevée est gardée.", "info")
        elif lu == "pas de ffmpeg":
            if self.ffmpeg_en_cours:
                texte = "il sera calé sur le son dès que ffmpeg sera installé."
            else:
                texte = "ffmpeg n'est pas installé, le son n'a pas pu être écouté. L'heure relevée est gardée."
            self._statut(f"Point {k + 1} : {texte}", "info")
        elif lu == "pas de silence":
            self._statut(f"Point {k + 1} : cette réplique ne vient pas après un silence, son début ne s'entend pas. "
                         "L'heure relevée est gardée.", "info")
        elif trouve is None or self.point_en_conflit(k, trouve) is not None:
            self._statut(f"Point {k + 1} : pas de début de voix net dans le son (musique, bruit de fond…). "
                         "L'heure relevée est gardée.", "info")
        elif abs(trouve - t) < 0.04:        # moins d'une image
            self._statut(f"Point {k + 1} : le son confirme l'heure relevée.", "ok")
        else:
            self.calages[k] = (t, trouve)
            self._changer_heure(k, trouve)
            self._statut(f"Point {k + 1} calé sur le début de la voix : ajusté de {format_ecart(trouve - t, 2)}.", "ok")

    def point_en_conflit(self, k, t):
        """Rang d'un autre point que l'heure t contredirait pour le point k, sinon None. Les sous-titres se
        suivent dans le même ordre dans la vidéo : un relevé qui n'est pas dans cet ordre, ou qui tombe au
        même instant qu'un autre, est forcément une erreur."""
        for j, (a, n) in enumerate(zip(self.ancres_anciennes, self.ancres_nouvelles)):
            if j != k and n is not None and ((n - t) * (a - self.ancres_anciennes[k]) < 0 or abs(n - t) < 0.05):
                return j
        return None

    def calage_du_point(self, k):
        """(heure relevée, heure calée) si l'heure actuelle du point k vient du son, sinon None."""
        if k in self.calages and self.ancres_nouvelles[k] is not None \
                and abs(self.ancres_nouvelles[k] - self.calages[k][1]) < 0.002:
            return self.calages[k]
        return None

    def annuler_calage(self, k):
        """Le point k reprend l'heure relevée à la main."""
        calage = self.calage_du_point(k)
        if calage:
            del self.calages[k]
            self._changer_heure(k, calage[0])
            self._statut(f"Point {k + 1} : retour à l'heure relevée, {format_temps(calage[0])}.", "info")

    def _changer_heure(self, k, t):
        self.ancres_nouvelles[k] = t
        self.saisies[k] = format_temps(t)
        if k == self.point:
            self.entry_time.delete(0, "end")
            self.entry_time.insert(0, self.saisies[k])
        if self.lecteur is not None:
            self.lecteur.rafraichir()

    def run_renumbering(self):
        if not self.subs or not self.save_current():
            return
        ordre = sorted(range(len(self.subs)), key=lambda i: self.subs[i].start)
        subs = copy.deepcopy(self.subs)
        subs.data = [subs[i] for i in ordre]
        for i, sub in enumerate(subs, 1):
            sub.index = i
        # Les heures n'ont pas bougé : les points déjà relevés restent valables, à leur nouveau rang
        rangs = {ancien: nouveau for nouveau, ancien in enumerate(ordre)} if self.points_saisis() else None
        self._enregistrer_version(subs, "recompte", "Sous-titres triés et renumérotés", rangs)

    def _enregistrer_version(self, subs, suffixe, libelle, rangs=None):
        """Enregistre `subs` ; ce n'est qu'une fois l'écriture réussie qu'il remplace self.subs.
        rangs : {ancien rang: nouveau rang} pour garder les points relevés, sinon on repart de zéro."""
        sortie = chemin_version(self.file_path, suffixe)
        try:
            subs.save(str(sortie), encoding="utf-8")
        except Exception as e:
            messagebox.showerror("Erreur de sauvegarde", f"Impossible d'enregistrer le fichier.\n{e}")
            self._statut("Erreur lors de la sauvegarde.", "erreur")
            return None
        # La version enregistrée devient le fichier courant (et c'est elle qu'on traduira)
        self.subs = subs
        self._remplacer_fichier_courant(sortie, version=True)
        if rangs is None:
            self._preparer_ancres()
        else:
            self.candidats = [[rangs[i] for i in zone] for zone in self.candidats]
            self.sample_indices = [rangs[i] for i in self.sample_indices]
            self._maj_validation()
        self._afficher_point()
        self._statut(f"{libelle} : {sortie.name}", "ok")
        return sortie

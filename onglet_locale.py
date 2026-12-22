"""Onglet « Vidéo locale » : ajouter des SRT à une vidéo du disque, la recompresser."""

import threading
from pathlib import Path
from tkinter import filedialog, ttk

from commun import EXTENSIONS_VIDEO, decouper_srt, montrer_fichier, normaliser, taille_lisible
from file_travaux import creer_liste, FileTravaux, Suivi
from recalage import deviner_video, format_temps
from reglages_compression import ReglagesCompression
from telechargement import (
    ENCODEURS_HEVC, LANGUE_UTILISATEUR, analyser_video_locale, chemin_resultat_local, encodeurs_disponibles,
    installer_outils, libelle_srt, nom_langue, srt_a_cote, traiter_video_locale
)
from theme import POLICE_PETITE, bouton_aide, ChoixMultiple, poser_icone


class OngletLocale:
    """Partie de l'application (voir soustitre20003.SubtitleToolApp) : self y est la fenêtre entière."""

    def _preparer_locale(self):
        """État de l'onglet au lancement."""
        self.arret_loc = threading.Event()
        self.loc_en_cours = False
        self.loc_video = None        # vidéo choisie
        self.loc_infos = None        # InfosVideo de cette vidéo (None tant qu'elle n'est pas analysée)
        self.loc_srts = {}           # chemin (str) -> (Path, code, libellé), proposés à l'intégration
        self.loc_resultat = None     # dernier MKV produit
        # Pendant que la file tourne, la carte reste libre pour préparer la suivante
        self.file_loc = FileTravaux(self, self._travail_file_loc, "traitée", self._etat_loc)

    def _construire_locale(self):
        f = self.onglet_loc

        # --- Vidéo ---
        carte = ttk.Frame(f, style="Carte.TFrame", padding=(14, 12))
        carte.pack(fill="x")
        entete = ttk.Frame(carte, style="Interne.TFrame")
        entete.pack(fill="x")
        ttk.Label(entete, text="Vidéo", style="CarteSection.TLabel").pack(side="left")
        bouton_aide(entete, "Une vidéo déjà sur ce PC : ajoutez-lui des sous-titres (par exemple ceux que "
                            "vous venez de recaler) et/ou recompressez-la en HEVC pour qu'elle prenne moins "
                            "de place.\n\nLe fichier d'origine n'est jamais modifié : le résultat est un "
                            "nouveau MKV à côté. Les pistes audio et sous-titres déjà présentes sont "
                            "gardées.").pack(side="left", padx=6)
        self.btn_loc_choisir = poser_icone(ttk.Button(entete, text="Choisir une vidéo…", style="Accent.TButton",
                                                      command=self._choisir_video_loc), "film", accent=True)
        self.btn_loc_choisir.pack(side="right")
        self.lbl_loc_video = ttk.Label(carte, text="Aucune vidéo choisie", style="CarteTexte.TLabel",
                                       justify="left")
        self.lbl_loc_video.pack(fill="x", pady=(6, 0))
        self.lbl_loc_infos = ttk.Label(carte, text="", style="CarteTexte.TLabel", font=POLICE_PETITE,
                                       justify="left")
        self.lbl_loc_infos.pack(fill="x")
        carte.bind("<Configure>", lambda e: [l.configure(wraplength=max(200, e.width - 30))
                                             for l in (self.lbl_loc_video, self.lbl_loc_infos)], add="+")

        # --- Ce qu'on en fait ---
        pistes = ttk.Frame(f, style="Carte.TFrame", padding=(14, 12))
        pistes.pack(fill="x", pady=(12, 0))
        pistes.columnconfigure(1, weight=1)
        ttk.Label(pistes, text="Sous-titres à ajouter", style="CarteSection.TLabel").grid(row=0, column=0,
                                                                                         sticky="w")
        ligne_s = ttk.Frame(pistes, style="Interne.TFrame")
        ligne_s.grid(row=0, column=1, sticky="ew", padx=12, pady=3)
        self.btn_loc_ajouter = poser_icone(ttk.Button(ligne_s, text="Ajouter…", command=self._ajouter_srt_loc),
                                           "plus")
        self.btn_loc_ajouter.pack(side="right", padx=(8, 0))
        self.choix_loc_st = ChoixMultiple(ligne_s, vide="Aucun", largeur=40, au_changement=self._etat_loc,
                                          invite="Aucun SRT à côté de la vidéo : « Ajouter… »")
        self.choix_loc_st.pack(side="left", fill="x", expand=True)
        self.lbl_loc_st = ttk.Label(pistes, text="", style="CarteTexte.TLabel", font=POLICE_PETITE,
                                    justify="left")
        self.lbl_loc_st.grid(row=1, column=1, sticky="w", padx=12)

        ttk.Label(pistes, text="Compression", style="CarteSection.TLabel").grid(row=2, column=0, sticky="nw",
                                                                                pady=(10, 0))
        self.compression_loc = ReglagesCompression(
            pistes, "Choisissez d'abord une vidéo : l'application cherche aussi ce que ce PC sait encoder.")
        self.compression_loc.grid(row=2, column=1, sticky="ew", padx=12, pady=(10, 0))
        for w in (self.compression_loc.case, self.compression_loc.cb_mode,
                  self.compression_loc.cb_encodeur, self.compression_loc.cb_niveau):
            w.bind("<<ComboboxSelected>>", lambda e: self._etat_loc(), add="+")
        self.compression_loc.case.configure(command=self._etat_loc)

        ttk.Label(pistes, text="Résultat", style="CarteSection.TLabel").grid(row=3, column=0, sticky="nw",
                                                                             pady=(10, 0))
        self.lbl_loc_sortie = ttk.Label(pistes, text="—", style="CarteTexte.TLabel", justify="left")
        self.lbl_loc_sortie.grid(row=3, column=1, sticky="w", padx=12, pady=(10, 0))
        pistes.bind("<Configure>", lambda e: [l.configure(wraplength=max(200, e.width - 200))
                                              for l in (self.lbl_loc_st, self.lbl_loc_sortie)], add="+")
        self.btn_loc_file = poser_icone(ttk.Button(pistes, text="Mettre en file d'attente",
                                                   command=self._mettre_en_file_loc), "plus")
        self.btn_loc_file.grid(row=4, column=1, sticky="w", padx=12, pady=(10, 0))

        # Message sur sa propre ligne : un long compte rendu ne doit pas écraser les trois boutons
        bas = ttk.Frame(f, style="Interne.TFrame")
        bas.pack(side="bottom", fill="x")
        self.lbl_loc_prog = ttk.Label(f, text="", style="CarteTexte.TLabel", justify="left")
        self.lbl_loc_prog.pack(side="bottom", fill="x", pady=(0, 8))
        f.bind("<Configure>", lambda e: self.lbl_loc_prog.configure(wraplength=max(200, e.width - 40)), add="+")
        self.barre_loc = ttk.Progressbar(f, mode="determinate", maximum=100)
        self.barre_loc.pack(side="bottom", fill="x", pady=(14, 6))
        self.suivi_loc = Suivi(self.barre_loc, self.lbl_loc_prog)     # commun à la carte et à la file
        self.btn_loc_lancer = poser_icone(ttk.Button(bas, text="Créer le MKV", style="Accent.TButton",
                                                     command=self.lancer_locale), "lecture", accent=True)
        self.btn_loc_lancer.pack(side="right")
        self.btn_loc_arreter = poser_icone(ttk.Button(bas, text="Arrêter", command=self._arreter_loc), "stop")
        self.btn_loc_arreter.pack(side="right", padx=6)
        self.btn_loc_dossier = poser_icone(ttk.Button(bas, text="Ouvrir le dossier",
                                                      command=self._ouvrir_dossier_loc), "dossier")
        self.btn_loc_dossier.pack(side="right")

        # --- File d'attente : posée après le bas, c'est elle qui rétrécit si la fenêtre est basse ---
        file = ttk.Frame(f, style="Interne.TFrame")
        file.pack(fill="both", expand=True, pady=(12, 0))
        barre = ttk.Frame(file, style="Interne.TFrame")
        barre.pack(fill="x", pady=(0, 6))
        ttk.Label(barre, text="File d'attente", style="CarteSection.TLabel").pack(side="left")
        bouton_aide(barre, "Préparez une vidéo dans la carte du dessus puis « Mettre en file d'attente » : "
                           "la carte se vide et la vidéo attend ici avec ses réglages. Recommencez pour "
                           "les suivantes (la compression choisie reste la même).\n\n"
                           "« Lancer la file » les traite toutes à la suite. On peut en ajouter pendant "
                           "que la file tourne. Après un arrêt, relancer reprend les vidéos en attente."
                    ).pack(side="left", padx=6)
        self.btn_file_lancer = poser_icone(ttk.Button(barre, text="Lancer la file", style="Accent.TButton",
                                                      command=self._lancer_file_loc), "lecture", accent=True)
        self.btn_file_lancer.pack(side="right")
        self.btn_file_vider = ttk.Button(barre, text="Vider", command=lambda: self.file_loc.retirer(self.file_loc.travaux))
        self.btn_file_vider.pack(side="right", padx=6)
        self.btn_file_retirer = ttk.Button(barre, text="Retirer", command=lambda: self.file_loc.retirer(self.arbre_loc.selection()))
        self.btn_file_retirer.pack(side="right")
        cadre = ttk.Frame(file, style="Carte.TFrame", padding=4)
        cadre.pack(fill="both", expand=True)
        self.arbre_loc = creer_liste(cadre, (("video", "Vidéo", 260), ("quoi", "Traitement", 200),
                                             ("etat", "État", 200)), height=4)
        self.file_loc.poser(self.arbre_loc, self.suivi_loc)
        self.arbre_loc.bind("<<TreeviewSelect>>", lambda e: self._etat_loc())
        self._etat_loc()

    def _etat_loc(self):
        """Active ou grise les commandes de l'onglet, et annonce le nom du résultat."""
        occupe = self.loc_en_cours
        pret = self.loc_infos is not None and not occupe
        etat = lambda oui: "normal" if oui else "disabled"
        self.btn_loc_choisir.configure(state=etat(not occupe))
        self.btn_loc_ajouter.configure(state=etat(self.loc_video is not None and not occupe))
        if self.choix_loc_st.actif != (pret and bool(self.choix_loc_st.options)):
            self.choix_loc_st.activer(pret)
        video = self.loc_infos.video if self.loc_infos else None
        note = ""
        if video and video.codec == "hevc":
            note = ("Cette vidéo est déjà en HEVC : la recompresser fera peu gagner. Si le gain est trop "
                    "faible, aucune vidéo recompressée n'est gardée.")
        self.compression_loc.activer(pret, note)
        srts = self.choix_loc_st.choisis()
        compresse = self.compression_loc.reglage() is not None
        self.btn_loc_lancer.configure(state=etat(pret and (srts or compresse) and not self.file_loc.en_cours))
        self.btn_loc_file.configure(state=etat(pret and (srts or compresse)))
        self.btn_loc_arreter.configure(state=etat(occupe or self.file_loc.en_cours))
        self.btn_loc_dossier.configure(state=etat(self.loc_video is not None or self.loc_resultat is not None))
        self.btn_file_lancer.configure(state=etat(self.file_loc.en_attente() and not occupe and not self.file_loc.en_cours))
        retirables = self.file_loc.retirables()
        self.btn_file_vider.configure(state=etat(bool(retirables)))
        self.btn_file_retirer.configure(state=etat(any(i in retirables for i in self.arbre_loc.selection())))
        if self.loc_video is None:
            texte = "—"
        elif self.loc_infos is None:
            texte = "…"
        elif not srts and not compresse:
            texte = "Cochez des sous-titres à ajouter et/ou la compression."
        else:
            texte = (f"{chemin_resultat_local(self.loc_video, self.loc_infos, compresse, len(srts)).name}, à côté de la vidéo "
                     "(l'original n'est pas modifié)")
        self.lbl_loc_sortie.configure(text=texte)

    def _choisir_video_loc(self):
        dossier = self.loc_video.parent if self.loc_video else self.dl_dossier
        motif = " ".join(f"*{e}" for e in EXTENSIONS_VIDEO)
        f = filedialog.askopenfilename(title="Choisir une vidéo", initialdir=str(dossier),
                                       filetypes=[("Vidéos", motif), ("Tous les fichiers", "*.*")])
        if f:
            self._ouvrir_video_loc(Path(f))

    def _ouvrir_video_loc(self, video, srts=None):
        """Prépare l'onglet pour `video`. srts : SRT à cocher (sinon le plus récent de chaque langue)."""
        if self.loc_en_cours:
            return
        if not self._accord_outils(besoin_ytdlp=False):
            self._statut("Téléchargement de ffmpeg refusé : la vidéo n'a pas été ouverte.", "info")
            return
        self.loc_video, self.loc_infos, self.loc_resultat = video, None, None
        self.loc_srts = {}
        a_cote = srt_a_cote(video)
        trouves = a_cote + [Path(p) for p in (srts or []) if Path(p) not in a_cote]
        for p in trouves:
            self.loc_srts[str(p)] = (p, *libelle_srt(p, video))
        if srts is not None:
            coches = [str(Path(p)) for p in srts]
        else:   # « film.fr.srt » et « film.fr_recalé.srt » : un seul français, le plus récent
            recents = {}
            for cle, (p, code, _) in self.loc_srts.items():
                if code and (code not in recents or p.stat().st_mtime > recents[code].stat().st_mtime):
                    recents[code] = p
            coches = [str(p) for p in recents.values()]
        self._afficher_srts_loc(coches)
        self.lbl_loc_video.configure(text=video.name)
        self.lbl_loc_infos.configure(text="Analyse de la vidéo…")
        self.lbl_loc_st.configure(text="")
        self._lancer_loc(self._travail_loc_analyse, video)

    def _afficher_srts_loc(self, coches):
        options = []
        for cle, (p, code, libelle) in self.loc_srts.items():
            options.append((cle, f"{libelle} ({p.name})" if code else f"{p.name} (langue inconnue)"))
        self.choix_loc_st.definir(options, coches=coches, invite="Aucun SRT à côté de la vidéo : « Ajouter… »")

    def _ajouter_srt_loc(self):
        if self.loc_video is None:
            return
        chemins = filedialog.askopenfilenames(title="Ajouter des sous-titres", initialdir=str(self.loc_video.parent),
                                              filetypes=[("Sous-titres SRT", "*.srt")])
        if not chemins:
            return
        coches = self.choix_loc_st.choisis()
        for c in chemins:
            p = Path(c)
            self.loc_srts[str(p)] = (p, *libelle_srt(p, self.loc_video))
            if str(p) not in coches:
                coches.append(str(p))
        self._afficher_srts_loc(coches)
        self.choix_loc_st.activer(self.loc_infos is not None and not self.loc_en_cours)
        self._etat_loc()

    def _ouvrir_dossier_loc(self):
        cible = self.loc_resultat or self.loc_video
        if cible is not None:
            montrer_fichier(cible)

    def _video_du_meme_film(self):
        """La dernière vidéo ouverte vaut-elle pour le SRT courant ? Oui s'il porte le même titre, quelles
        que soient sa langue et sa version (« film.fr », « film.fr.recale.2 »), jamais un autre épisode."""
        return bool(self.video and self.video_srt
                    and normaliser(decouper_srt(self.file_path)[0]) == normaliser(decouper_srt(self.video_srt)[0]))

    def _recalage_vers_locale(self):
        """Bouton du recalage : intégrer le SRT courant dans sa vidéo."""
        if self.file_path is None:
            self._statut("Ouvrez d'abord un fichier SRT.", "erreur")
            return
        if self.loc_en_cours:
            self._statut("Une vidéo est déjà en cours de traitement (onglet « Vidéo locale »).", "erreur")
            return
        video = None
        if self._video_du_meme_film():
            video = self.video
        video = video or deviner_video(self.file_path)
        if video is None or not Path(video).exists():
            motif = " ".join(f"*{e}" for e in EXTENSIONS_VIDEO)
            f = filedialog.askopenfilename(title="Vidéo où intégrer ces sous-titres",
                                           initialdir=str(self.file_path.parent),
                                           filetypes=[("Vidéos", motif), ("Tous les fichiers", "*.*")])
            if not f:
                return
            video = f
        self.nb.select(self.onglet_loc)
        self._ouvrir_video_loc(Path(video), srts=[self.file_path])

    def _lancer_loc(self, cible, *args):
        self.loc_en_cours = True
        self.arret_loc.clear()
        self.suivi_loc.attendre("Démarrage…")
        self._etat_loc()
        self._lancer_fil(cible, *args)

    def _ffmpeg_loc(self, poster, arret=None, msg_info=("loc_info",)):
        """(Thread) ffmpeg prêt (téléchargé la première fois), et les encodeurs de ce PC connus."""
        arret = arret or self.arret_loc
        with self._outils_reserves(arret):
            _, ffmpeg = installer_outils(lambda texte: poster((*msg_info, texte)), arret, besoin_ytdlp=False)
        if self.encodeurs is None:
            poster((*msg_info, "Recherche des encodeurs HEVC de ce PC…"))
            encodeurs = encodeurs_disponibles(ffmpeg, arret)
            self.encodeurs = encodeurs      # tout de suite : l'autre onglet ne le refera pas
            poster(("dl_encodeurs", encodeurs))
        return ffmpeg

    def _travail_loc_analyse(self, video):
        poster = self.messages.put
        try:
            ffmpeg = self._ffmpeg_loc(poster)
            poster(("loc_info", "Analyse de la vidéo…"))
            poster(("loc_analyse", video, analyser_video_locale(ffmpeg, video, self.arret_loc)))
        except Exception as e:
            poster(("loc_analyse", video, None))
            self._poster_erreur("loc_fin", "Analyse", e)

    def _msg_loc_analyse(self, video, infos):
        if video != self.loc_video:
            return
        self.loc_infos = infos
        if infos is None:
            self.lbl_loc_infos.configure(text="Vidéo illisible.")
            return
        morceaux = []
        if infos.duree:
            h, m = divmod(int(infos.duree) // 60, 60)
            morceaux.append(f"{h} h {m:02d}" if h else f"{m} min")
        v = infos.video
        morceaux.append(" ".join(x for x in (v.codec.upper().replace("H264", "H.264"),
                                             f"{min(v.hauteur, v.largeur or v.hauteur)}p" if v.hauteur else "") if x))
        def noms(pistes):   # « und » (langue non précisée) : rien à afficher
            return ", ".join(p.titre or (nom_langue(p.langue) if p.langue != "und" else "") or "sans nom"
                             for p in pistes)
        audios, sts = infos.de_genre("audio"), infos.de_genre("subtitle")
        if audios:
            nommees = noms(audios) if any(p.titre or p.langue not in ("", "und") for p in audios) else ""
            morceaux.append(f"{len(audios)} piste{'s' if len(audios) > 1 else ''} audio"
                            + (f" ({nommees})" if nommees else ""))
        if infos.taille:
            morceaux.append(taille_lisible(infos.taille))
        self.lbl_loc_infos.configure(text=" · ".join(morceaux))
        self.lbl_loc_st.configure(text=f"Déjà dans la vidéo : {noms(sts)}" if sts else
                                  "La vidéo n'a pas encore de sous-titres.")
        self._msg_loc_fin("Vidéo prête : choisissez les sous-titres à ajouter et/ou la compression.", "ok")

    def _srts_choisis_loc(self):
        srts = [self.loc_srts[cle] for cle in self.choix_loc_st.choisis()]
        # Complets d'abord, le français en tête (comme pour un téléchargement)
        srts.sort(key=lambda s: (bool(s[1].partition("-")[2]), s[1].partition("-")[0].lower() != LANGUE_UTILISATEUR))
        return srts

    def lancer_locale(self):
        if self.loc_en_cours or self.file_loc.en_cours or self.loc_infos is None:
            return
        srts = self._srts_choisis_loc()
        encodage = self.compression_loc.arguments()
        if not srts and not encodage:
            return
        if not self._accord_outils(besoin_ytdlp=False):
            self._statut("Téléchargement de ffmpeg refusé : rien n'a été lancé.", "info")
            return
        self.loc_resultat = None
        self._lancer_loc(self._travail_locale, self.loc_video, self.loc_infos, srts, encodage)

    def _travail_locale(self, video, infos, srts, encodage):
        """(Thread) La vidéo de la carte."""
        poster = self.messages.put
        try:
            poster(("loc_termine", *self._traiter_loc(video, infos, srts, encodage, self.arret_loc, poster,
                                                      ("loc_info",), ("loc_prog",))))
        except Exception as e:
            self._poster_erreur("loc_fin", "Traitement", e)

    def _travail_file_loc(self, iid, t):
        """(Thread) Une vidéo de la file."""
        poster = self.messages.put
        try:
            poster(("fil_termine", iid, *self._traiter_loc(t["video"], t["infos"], t["srts"], t["encodage"],
                                                           self.file_loc.arret, poster, ("fil_info", iid),
                                                           ("fil_prog", iid))))
        except Exception as e:
            poster(("fil_echec", iid, e))

    def _traiter_loc(self, video, infos, srts, encodage, arret, poster, msg_info, msg_prog):
        """(Thread) Traite une vidéo locale. msg_info, msg_prog : débuts des messages d'étape et de
        progression. Renvoie ce qu'attend _bilan_loc."""
        ffmpeg = self._ffmpeg_loc(poster, arret, msg_info)
        etape = "Compression HEVC" if encodage else "Intégration des sous-titres"
        poster((*msg_info, etape + "…"))

        def avancement(fraction, vitesse, reste):
            poster((*msg_prog, etape, fraction * 100, vitesse, format_temps(reste)[:8] if reste is not None else ""))

        def info(texte):    # compression sans gain : on intègre à la vidéo d'origine
            nonlocal etape
            etape = "Intégration des sous-titres"
            poster((*msg_info, texte))
        sortie, garde = traiter_video_locale(ffmpeg, video, infos, srts, arret, encodage, avancement, info=info)
        return video, sortie, garde, bool(encodage), len(srts)

    def _msg_loc_info(self, texte):
        if self.file_loc.en_cours:  # analyse de la carte pendant que la file tourne : la barre est à la file
            self.lbl_loc_infos.configure(text=texte)
            return
        self.suivi_loc.attendre(texte)

    def _msg_loc_prog(self, quoi, pc, vitesse, reste):
        self.suivi_loc.avancer(pc, f"{quoi} : {pc:.1f} %".replace(".", ","), vitesse=vitesse, reste=reste)

    @staticmethod
    def _bilan_loc(video, sortie, garde, compression, nb_srts):
        """(texte, genre) du compte rendu d'une vidéo traitée."""
        if sortie is None:
            return "Compression inutile ici (gain trop faible) : aucun fichier créé.", "info"
        texte = f"Créé : {sortie.name}"
        if nb_srts:
            texte += f" · {nb_srts} sous-titre{'s' if nb_srts > 1 else ''} ajouté{'s' if nb_srts > 1 else ''}"
        if garde:
            avant, apres = video.stat().st_size, sortie.stat().st_size
            texte += f" · {taille_lisible(avant)} → {taille_lisible(apres)} ({apres * 100 // avant} %)"
        elif compression:
            texte += " · compression inutile ici (gain trop faible), vidéo copiée telle quelle"
        return texte, "ok"

    def _msg_loc_termine(self, video, sortie, garde, compression, nb_srts):
        self.loc_resultat = sortie
        self._msg_loc_fin(*self._bilan_loc(video, sortie, garde, compression, nb_srts), barre=100)

    def _msg_loc_fin(self, texte, genre, barre=0):
        self.loc_en_cours = False
        if not self.file_loc.en_cours:      # sinon, fin d'une analyse de la carte : la barre est à la file
            self.suivi_loc.finir(texte, genre, barre)
        self._statut(texte, genre)
        self._etat_loc()

    # --- File d'attente de l'onglet Vidéo locale ---
    def _arreter_loc(self):
        if self.file_loc.en_cours:
            self.file_loc.arret.set()
        else:
            self.arret_loc.set()

    def _mettre_en_file_loc(self):
        """La vidéo de la carte, avec ses réglages, passe dans la file ; la carte se vide."""
        if self.loc_en_cours or self.loc_infos is None:
            return
        srts = self._srts_choisis_loc()
        reglage = self.compression_loc.reglage()
        encodage = self.compression_loc.arguments()
        if not srts and not encodage:
            return
        morceaux = []
        if reglage:
            cle, niveau = reglage
            morceaux.append(f"HEVC ({ENCODEURS_HEVC[cle]['nom']}, {niveau.lower()})")
        if srts:
            morceaux.append(f"+ {', '.join(s[2] for s in srts)}" if reglage else
                            f"Sous-titres : {', '.join(s[2] for s in srts)}")
        self.file_loc.ajouter((self.loc_video.name, " ".join(morceaux)),
                              {"video": self.loc_video, "infos": self.loc_infos, "srts": srts, "encodage": encodage})
        nom = self.loc_video.name
        self._vider_carte_loc()
        self._statut(f"Mis en file d'attente : {nom}", "ok")

    def _vider_carte_loc(self):
        self.loc_video, self.loc_infos, self.loc_srts = None, None, {}
        self.choix_loc_st.definir([], invite="Aucun SRT à côté de la vidéo : « Ajouter… »")
        self.choix_loc_st.activer(False)
        self.lbl_loc_video.configure(text="Aucune vidéo choisie")
        self.lbl_loc_infos.configure(text="")
        self.lbl_loc_st.configure(text="")
        self._etat_loc()

    def _lancer_file_loc(self):
        if self.file_loc.en_cours or self.loc_en_cours:
            return
        if not self._accord_outils(besoin_ytdlp=False):
            self._statut("Téléchargement de ffmpeg refusé : la file n'a pas été lancée.", "info")
            return
        self.file_loc.lancer()

    def _msg_fil_info(self, iid, texte):
        self.file_loc.informer(iid, texte)

    def _msg_fil_prog(self, iid, quoi, pc, vitesse, reste):
        self.suivi_loc.avancer(pc, self.file_loc.prefixe(), f"{quoi} : {pc:.1f} %".replace(".", ","),
                               vitesse=vitesse, reste=reste)
        self.file_loc.etat_ligne(iid, f"{quoi.split()[0]} {pc:.0f} %", "encours")

    def _msg_fil_termine(self, iid, video, sortie, garde, compression, nb_srts):
        def compte(t):
            if sortie is not None:
                self.loc_resultat = sortie
            try:
                texte, genre = self._bilan_loc(video, sortie, garde, compression, nb_srts)
            except OSError:     # fichier déplacé entre-temps : compte rendu sans les tailles
                texte, genre = (f"Créé : {sortie.name}" if sortie else "Terminé"), "ok"
            return texte, "ok" if genre == "ok" else "muet"
        self.file_loc.terminer(iid, compte)

    def _msg_fil_echec(self, iid, e):
        self.file_loc.echouer(iid, e)

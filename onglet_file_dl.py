"""Onglet « File de téléchargements » : vidéos mises de côté, une à une ou par playlist."""

import json
from tkinter import messagebox, ttk

import requests

from commun import Interrompu, montrer_fichier
from fenetre_playlist import FenetrePlaylist
from file_travaux import creer_liste, FileTravaux, Suivi
from telechargement import (
    cle_video, entrees_playlist, erreur_ytdlp, executer_ytdlp, noter_telecharge, pistes_disponibles,
    sous_titres_voulus
)
from theme import C, bouton_aide, poser_icone


class OngletFileTelechargements:
    """Partie de l'application (voir soustitre20003.SubtitleToolApp) : self y est la fenêtre entière."""

    def _preparer_file_dl(self):
        """État de l'onglet au lancement."""
        # Elle tourne à part : l'onglet Téléchargement reste libre pour analyser la suivante
        self.file_dl = FileTravaux(self, self._travail_file_dl, "téléchargée", self._etat_dl)

    def _construire_file_dl(self):
        """Onglet « File de téléchargements » : vidéos mises de côté depuis l'onglet Téléchargement
        (une à une, ou toute une playlist), téléchargées ensuite à la suite."""
        f = self.onglet_fdl
        barre = ttk.Frame(f, style="Interne.TFrame")
        barre.pack(fill="x", pady=(0, 6))
        ttk.Label(barre, text="Vidéos à télécharger", style="CarteSection.TLabel").pack(side="left")
        bouton_aide(barre, "Dans l'onglet Téléchargement, analysez une vidéo, choisissez ses pistes puis "
                           "« Ajouter à la file » : elle attend ici avec ses réglages. Une playlist analysée "
                           "propose d'ajouter toutes ses vidéos d'un coup.\n\n"
                           "« Lancer la file » les télécharge l'une après l'autre, dans l'ordre de la liste "
                           "(▲ ▼ pour le changer) ; une vidéo en échec est notée et la suivante démarre. "
                           "On peut analyser et ajouter d'autres vidéos pendant que la file tourne. Après "
                           "un arrêt, relancer reprend les vidéos en attente.\n\n"
                           "Double-clic sur une vidéo terminée : ouvre son dossier."
                    ).pack(side="left", padx=6)
        self.btn_fdl_vider = ttk.Button(barre, text="Vider", command=lambda: self.file_dl.retirer(self.file_dl.travaux))
        self.btn_fdl_vider.pack(side="right")
        self.btn_fdl_retirer = ttk.Button(barre, text="Retirer", command=lambda: self.file_dl.retirer(self.arbre_dl.selection()))
        self.btn_fdl_retirer.pack(side="right", padx=6)
        self.btn_fdl_descendre = ttk.Button(barre, text="▼", width=3, command=lambda: self._deplacer_file_dl(1))
        self.btn_fdl_descendre.pack(side="right")
        self.btn_fdl_monter = ttk.Button(barre, text="▲", width=3, command=lambda: self._deplacer_file_dl(-1))
        self.btn_fdl_monter.pack(side="right", padx=(0, 4))

        # Bas : boutons, puis message et barre (posés avant la liste : c'est elle qui rétrécit)
        bas = ttk.Frame(f, style="Interne.TFrame")
        bas.pack(side="bottom", fill="x")
        self.lbl_fdl = ttk.Label(f, text="", style="CarteTexte.TLabel", justify="left")
        self.lbl_fdl.pack(side="bottom", fill="x", pady=(0, 8))
        f.bind("<Configure>", lambda e: self.lbl_fdl.configure(wraplength=max(200, e.width - 40)), add="+")
        self.barre_fdl = ttk.Progressbar(f, mode="determinate", maximum=100)
        self.barre_fdl.pack(side="bottom", fill="x", pady=(14, 6))
        self.btn_fdl_lancer = poser_icone(ttk.Button(bas, text="Lancer la file", style="Accent.TButton",
                                                     command=self._lancer_file_dl), "lecture", accent=True)
        self.btn_fdl_lancer.pack(side="right")
        self.btn_fdl_arreter = poser_icone(ttk.Button(bas, text="Arrêter", command=self.file_dl.arret.set), "stop")
        self.btn_fdl_arreter.pack(side="right", padx=6)

        cadre = ttk.Frame(f, style="Carte.TFrame", padding=4)
        cadre.pack(fill="both", expand=True)
        self.arbre_dl = creer_liste(cadre, (("video", "Vidéo", 280), ("reglages", "Réglages", 200),
                                            ("etat", "État", 200)))
        self.file_dl.poser(self.arbre_dl, Suivi(self.barre_fdl, self.lbl_fdl))
        self.arbre_dl.bind("<<TreeviewSelect>>", lambda e: self._etat_file_dl())
        self.arbre_dl.bind("<Double-1>", self._ouvrir_resultat_file_dl)
        self.lbl_fdl.configure(text="Aucune vidéo pour l'instant : ajoutez-en depuis l'onglet Téléchargement.",
                               foreground=C["muet"])
        self._etat_file_dl()

    # --- Playlist analysée ---
    def _msg_dl_playlist(self, info):
        """Une playlist : la carte du dessus se vide (rien à télécharger seul) et la fenêtre de
        choix des vidéos s'ouvre."""
        self.dl_info, self.dl_url = None, ""
        entrees = entrees_playlist(info)
        titre = info.get("title") or "Playlist"
        n = len(entrees)
        self.lbl_video.configure(text=f"Playlist : {titre} · {n} vidéo{'s' if n > 1 else ''}")
        self.lbl_video.pack(fill="x", pady=(6, 0))
        if not entrees:
            self._msg_dl_fin("Cette playlist ne contient aucune vidéo accessible.", "erreur")
            return
        self._msg_dl_fin(f"Playlist analysée : {n} vidéo{'s' if n > 1 else ''}. Cochez celles à mettre "
                         "dans la file.", "ok")
        FenetrePlaylist(self, info, entrees)

    @staticmethod
    def _resume_reglages(t):
        """Texte court de la colonne « Réglages »."""
        if t["audio_seul"]:
            return "MP3 (audio seul)"
        morceaux = [f"{t['hauteur']}p max" if t["hauteur"] else "Meilleure qualité"]
        if t["audios"] is None:
            morceaux.append("audio VO")
        elif t["audios"]:
            morceaux.append(", ".join(a.libelle for a in t["audios"]))
        langues = t["codes"] if t["codes"] is not None else t["langues_st"]
        if langues:
            morceaux.append("ST " + ", ".join(langues))
        if t["compression"]:
            morceaux.append("HEVC")
        return " · ".join(morceaux)

    def _mettre_en_file_dl(self, travail):
        """Ajoute un travail en fin de file. travail : titre, url, dossier, audio_seul, hauteur,
        audios (None : la VO, choisie au téléchargement), codes (None : d'après langues_st),
        libelles_st, langues_st, integrer, compression, cle (la vidéo, pour repérer un doublon), et pour
        une vidéo de playlist : marque, a_noter (à inscrire parmi les vidéos déjà récupérées)."""
        iid = self.file_dl.ajouter((travail["titre"], self._resume_reglages(travail)), travail)
        if not self.file_dl.en_cours:
            self.lbl_fdl.configure(text="« Lancer la file » pour télécharger les vidéos en attente.",
                                   foreground=C["muet"])
        self._etat_file_dl()
        return iid

    def _ajouter_file_dl(self):
        """La vidéo analysée, avec exactement les pistes et réglages choisis, passe dans la file."""
        if self.dl_en_cours or self.dl_info is None:
            return
        if self.entry_url.get().strip() != self.dl_url:
            self._statut("L'adresse a changé : cliquez d'abord sur « Analyser ».", "erreur")
            return
        choisis = set(self.choix_audio.choisis())
        audios = [a for a in self.dl_audios if a.format_id in choisis]
        if self.dl_audios and not audios:
            self._statut("Cochez au moins une piste audio.", "erreur")
            return
        audio_seul = self.audio_seul_var.get()
        qualite = self.qualite_var.get()
        titre = self.dl_info.get("title") or self.dl_url
        # Même vidéo déjà en file, seule ou par une playlist (le son seul et la vidéo sont deux demandes)
        cle = cle_video(self.dl_info.get("extractor_key") or "", self.dl_info.get("id") or self.dl_url)
        if any(t.get("cle") == cle and t["audio_seul"] == audio_seul and t["etat"] in ("attente", "encours")
               for t in self.file_dl.travaux.values()) and not messagebox.askyesno(
                "Déjà dans la file", f"« {titre} » est déjà dans la file de téléchargements. L'ajouter une deuxième fois ?"):
            return
        self._mettre_en_file_dl({
            "cle": cle,
            "titre": titre, "url": self.dl_url, "dossier": self.dl_dossier, "audio_seul": audio_seul,
            "hauteur": int(qualite[:-1]) if qualite.endswith("p") and not audio_seul else None,
            "audios": audios[:1] if audio_seul else audios, "codes": [] if audio_seul else self.choix_st.choisis(),
            "libelles_st": dict(self.dl_libelles_st), "langues_st": [], "integrer": self.integrer_var.get(),
            "compression": None if audio_seul else self.compression_dl.reglage()})
        self._statut(f"Ajouté à la file de téléchargements : {titre} (onglet « File de téléchargements »)", "ok")
        self._etat_dl()

    def _etat_file_dl(self):
        """Active ou grise les boutons de la file."""
        if self.file_dl.liste is None:      # onglet de la file pas encore construit
            return
        etat = lambda oui: "normal" if oui else "disabled"
        retirables = self.file_dl.retirables()
        selection = self.arbre_dl.selection()
        self.btn_fdl_lancer.configure(state=etat(self.file_dl.en_attente() and not self.file_dl.en_cours))
        self.btn_fdl_arreter.configure(state=etat(self.file_dl.en_cours))
        self.btn_fdl_vider.configure(state=etat(bool(retirables)))
        self.btn_fdl_retirer.configure(state=etat(any(i in retirables for i in selection)))
        self.btn_fdl_monter.configure(state=etat(bool(selection)))
        self.btn_fdl_descendre.configure(state=etat(bool(selection)))
        restantes = len(self.file_dl.restants())
        self.nb.tab(self.onglet_fdl, text=f"File de téléchargements ({restantes})" if restantes
                    else "File de téléchargements")

    def _deplacer_file_dl(self, sens):
        """Monte (-1) ou descend (+1) les vidéos choisies d'un cran : l'ordre de la liste est celui
        des téléchargements."""
        lignes = list(self.arbre_dl.get_children())
        choisies = sorted(self.arbre_dl.selection(), key=lignes.index, reverse=sens > 0)
        for iid in choisies:
            k = self.arbre_dl.index(iid)
            cible = k + sens
            if 0 <= cible < len(lignes) and lignes[cible] not in choisies:
                self.arbre_dl.move(iid, "", cible)
                lignes = list(self.arbre_dl.get_children())
        if choisies:
            self.arbre_dl.see(choisies[0])

    def _ouvrir_resultat_file_dl(self, ev):
        iid = self.arbre_dl.identify_row(ev.y)
        resultat = self.file_dl.travaux.get(iid, {}).get("resultat")
        if resultat is not None:
            montrer_fichier(resultat)

    def _lancer_file_dl(self):
        if self.file_dl.en_cours or not self.file_dl.en_attente():
            return
        if not self._accord_outils():
            self._statut("Téléchargement des outils refusé : la file n'a pas été lancée.", "info")
            return
        self.file_dl.lancer()

    def _travail_file_dl(self, iid, t):
        """(Thread) Une vidéo de la file. Ses messages de progression portent l'iid de sa ligne."""
        arret = self.file_dl.arret

        def poster(message):    # « dl_info » / « dl_prog » de l'onglet -> « fdl_… » de la file
            genre, *args = message
            if genre in ("dl_info", "dl_prog"):
                self.messages.put(("f" + genre, iid, *args))
            else:
                self.messages.put(message)
        try:
            audios, codes, libelles = t["audios"], t["codes"], t["libelles_st"]
            if audios is None:
                # Vidéo de playlist : ses pistes ne sont connues que maintenant. Audio : la VO (ou celle
                # du site par défaut) ; sous-titres : ceux des langues voulues qu'elle propose.
                ytdlp, _ = self._preparer_outils(poster, arret)
                poster(("dl_info", "Analyse de la vidéo…"))
                nom_cx, args_cx = self.connexion
                code, lignes = executer_ytdlp(ytdlp, ["-J", "--no-playlist", "--no-warnings", *args_cx, t["url"]],
                                              arret)
                texte = next((l for l in lignes if l.startswith("{")), None)
                if code != 0 or texte is None:
                    raise RuntimeError(erreur_ytdlp(lignes, nom_cx))
                info = json.loads(texte)
                if info.get("_type") == "playlist":
                    raise RuntimeError("c'est elle-même une playlist : analysez-la à part.")
                _, _, sous_titres, proposee = pistes_disponibles(info)
                audios = [proposee] if proposee else []
                codes = sous_titres_voulus(sous_titres, t["langues_st"])
                libelles = dict(sous_titres)
            if t["audio_seul"]:
                fichier = self._telecharger_audio_seul(t["url"], audios[:1], t["dossier"], arret, poster)
                resultat = (fichier, [], None, 0)
            else:
                resultat = self._telecharger_video(t["url"], audios, t["hauteur"], codes, t["integrer"],
                                                   t["dossier"], t["compression"], libelles, arret, poster)
            if t.get("a_noter"):    # vidéo de playlist : ne sera plus proposée la prochaine fois
                try:
                    noter_telecharge(t["dossier"], t["cle"], t.get("marque", ""))
                except OSError:
                    pass
            self.messages.put(("fdl_termine", iid, *resultat))
        except Exception as e:
            if not isinstance(e, (Interrompu, requests.RequestException)):
                self.maj_ytdlp.noter_echec()
            self.messages.put(("fdl_echec", iid, e))

    def _msg_fdl_info(self, iid, texte):
        self.file_dl.informer(iid, texte)

    def _msg_fdl_prog(self, iid, quoi, pc, vitesse, reste):
        self.file_dl.suivi.avancer(pc, self.file_dl.prefixe(), f"{quoi} : {pc}", vitesse=vitesse, reste=reste)
        self.file_dl.etat_ligne(iid, f"{quoi.split()[0]} {pc}", "encours")

    def _msg_fdl_termine(self, iid, video, srts, gain=None, nb_integres=0):
        def compte(t):
            t["resultat"] = video
            if not self.dl_en_cours:    # la carte « Sous-titres téléchargés » montre la dernière vidéo
                self._montrer_resultat_dl(video, srts)
            return f"Terminé : {video.name}" + (f" ({gain[1] * 100 // gain[0]} %)" if gain and gain[1] else ""), "ok"
        self.file_dl.terminer(iid, compte)

    def _msg_fdl_echec(self, iid, e):
        self.file_dl.echouer(iid, e)

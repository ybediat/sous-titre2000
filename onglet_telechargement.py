"""Onglet « Téléchargement » : analyse d'une adresse, choix des pistes, téléchargement et finition."""

import json
import re
import threading
import time
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import journal
from commun import LANGUAGES, WINDOWS, langue_courte, montrer_fichier, taille_lisible, verifier_place
from file_travaux import Suivi
from recalage import duree_lisible, format_temps, lire_srt
from reglages_compression import ReglagesCompression
from telechargement import (
    ARGS_INFOS_YTDLP, ARGS_NOMS_FICHIERS, CHOIX_CONNEXION, CONNEXION_AUCUNE, CONNEXION_FICHIER, ENCODEURS_HEVC,
    LANGUE_UTILISATEUR, NOMS_LANGUES, QUALITE_MAX, RE_VO, args_connexion, assembler_mkv, creer_chantier,
    ecrire_reglages, effacer_chantier, encodeurs_disponibles, entrees_playlist, erreur_ytdlp, est_auto,
    executer_ytdlp, lire_reglages, modele_sortie, nom_langue, onglet_videos, pistes_disponibles,
    renommer_selon_convention, selection_formats, sortir_du_chantier, telecharger_ytdlp, tri_formats
)
from theme import bouton_aide, ChoixMultiple, poser_icone


class OngletTelechargement:
    """Partie de l'application (voir soustitre20003.SubtitleToolApp) : self y est la fenêtre entière."""

    def _preparer_telechargement(self):
        """État de l'onglet au lancement."""
        self.arret_dl = threading.Event()
        self.dl_en_cours = False
        self.dl_info = None          # réponse de yt-dlp -J pour l'adresse analysée
        self._etape_dl = None        # (texte, début) de l'étape sans pourcentage en cours
        self._minuteur_dl = None     # after() du compteur de temps de cette étape
        self.dl_url = ""
        self.dl_audios = []          # [PisteAudio], la VO d'abord
        self.dl_libelles_st = {}     # code -> libellé affiché (repris comme nom de piste dans le MKV)
        self.dl_resultats = []       # SRT obtenus au dernier téléchargement
        self.dl_video = None         # vidéo obtenue au dernier téléchargement
        videos = Path.home() / "Videos"
        self.dl_dossier = videos if videos.is_dir() else Path.home() / "Downloads"
        self.integrer_var = tk.BooleanVar(value=True)   # sous-titres aussi DANS le MKV
        self.audio_seul_var = tk.BooleanVar(value=False)  # le son seul, en MP3 (une chanson sans son clip)
        self.qualite_var = tk.StringVar(value=QUALITE_MAX)
        # Connexion aux sites à compte (cookies d'un navigateur ou d'un fichier), gardée d'une session à l'autre
        reglages = lire_reglages()
        choix = reglages.get("connexion")
        self.connexion_var = tk.StringVar(value=choix if choix in CHOIX_CONNEXION else CONNEXION_AUCUNE)
        self.fichier_cookies = reglages.get("fichier_cookies") or ""
        self.connexion = (CONNEXION_AUCUNE, [])  # (nom, arguments yt-dlp), lu par les fils sans toucher à Tk
        self._appliquer_connexion()

    def _construire_telechargement(self):
        f = self.onglet_dl

        # --- Adresse ---
        carte = ttk.Frame(f, style="Carte.TFrame", padding=(14, 12))
        carte.pack(fill="x")
        entete = ttk.Frame(carte, style="Interne.TFrame")
        entete.pack(fill="x")
        ttk.Label(entete, text="Adresse de la vidéo", style="CarteSection.TLabel").pack(side="left")
        bouton_aide(entete, "Collez l'adresse de la page d'une vidéo (plateforme de vidéos, replay d'une "
                            "chaîne…) puis « Analyser » : les pistes audio et les sous-titres proposés "
                            "s'affichent ci-dessous.\n\n"
                            "La première fois, yt-dlp et ffmpeg sont téléchargés dans le dossier "
                            "« outils » (~115 Mo).").pack(side="left", padx=6)
        bouton_aide(entete, "Pour les vidéos réservées aux abonnés ou aux membres : connectez-vous au site "
                            "dans votre navigateur comme d'habitude, puis choisissez ce navigateur ici. "
                            "L'application réutilise cette connexion ; aucun mot de passe n'est demandé ni "
                            "enregistré.\n\n"
                            + ("Sous Windows, Chrome et Edge ne laissent plus lire leurs cookies par d'autres "
                               "programmes : utilisez Firefox (fermé de préférence), ou un fichier "
                               "cookies.txt exporté depuis votre navigateur.\n\n" if WINDOWS else
                               "Avec Chrome ou Chromium, fermez-le avant de lancer le téléchargement.\n\n")
                            + "Les vidéos protégées contre la copie (DRM : Netflix, Canal+, la plupart des "
                              "films loués…) ne peuvent pas être téléchargées, même avec un compte."
                    ).pack(side="right", padx=(6, 0))
        self.cb_connexion = ttk.Combobox(entete, textvariable=self.connexion_var, state="readonly", width=20,
                                         values=CHOIX_CONNEXION)
        self.cb_connexion.pack(side="right")
        self.cb_connexion.bind("<<ComboboxSelected>>", lambda e: self._changer_connexion())
        ttk.Label(entete, text="Connexion", style="CarteTexte.TLabel").pack(side="right", padx=(0, 8))
        ligne = ttk.Frame(carte, style="Interne.TFrame")
        ligne.pack(fill="x", pady=(6, 0))
        self.btn_analyser = poser_icone(ttk.Button(ligne, text="Analyser", style="Accent.TButton",
                                                   command=self.analyser_video), "loupe", accent=True)
        self.btn_analyser.pack(side="right")
        self.entry_url = ttk.Entry(ligne)
        self.entry_url.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.entry_url.bind("<Return>", lambda e: self.analyser_video())
        # Titre et durée de la vidéo analysée : affiché seulement après l'analyse
        self.lbl_video = ttk.Label(carte, style="CarteTexte.TLabel", justify="left")
        carte.bind("<Configure>", lambda e: self.lbl_video.configure(wraplength=max(200, e.width - 30)), add="+")

        # --- Pistes ---
        pistes = ttk.Frame(f, style="Carte.TFrame", padding=(14, 12))
        pistes.pack(fill="x", pady=(12, 0))
        pistes.columnconfigure(1, weight=1)
        ttk.Label(pistes, text="Pistes audio", style="CarteSection.TLabel").grid(row=0, column=0, sticky="nw")
        self.choix_audio = ChoixMultiple(pistes, vide="Aucune : cochez-en au moins une")
        self.choix_audio.grid(row=0, column=1, sticky="w", padx=12, pady=3)
        ttk.Label(pistes, text="Qualité", style="CarteSection.TLabel").grid(row=1, column=0, sticky="w")
        ligne_q = ttk.Frame(pistes, style="Interne.TFrame")
        ligne_q.grid(row=1, column=1, sticky="w", padx=12, pady=3)
        self.cb_qualite = ttk.Combobox(ligne_q, textvariable=self.qualite_var, state="disabled", width=14,
                                       values=[QUALITE_MAX])
        self.cb_qualite.pack(side="left")
        self.case_audio_seul = ttk.Checkbutton(ligne_q, variable=self.audio_seul_var, style="Carte.TCheckbutton",
                                               text="Audio seulement", command=self._etat_dl)
        self.case_audio_seul.pack(side="left", padx=(16, 0))
        bouton_aide(ligne_q, "Seulement le son, sans l'image : pour récupérer une chanson sans son clip, "
                             "un podcast…\n\nLe fichier est un MP3 (meilleure qualité), avec le titre et la "
                             "miniature de la vidéo comme pochette. Pas de sous-titres ni de compression "
                             "dans ce cas.").pack(side="left", padx=6)
        ttk.Label(pistes, text="Sous-titres", style="CarteSection.TLabel").grid(row=2, column=0, sticky="w")
        self.choix_st = ChoixMultiple(pistes, vide="Aucun", au_changement=self._etat_dl)
        self.choix_st.grid(row=2, column=1, sticky="w", padx=12, pady=3)
        ligne_i = ttk.Frame(pistes, style="Interne.TFrame")
        ligne_i.grid(row=3, column=1, sticky="w", padx=12, pady=(4, 0))
        self.case_integrer = ttk.Checkbutton(ligne_i, variable=self.integrer_var, style="Carte.TCheckbutton",
                                             text="Intégrer aussi les sous-titres dans le MKV")
        self.case_integrer.pack(side="left")
        bouton_aide(ligne_i, "MKV : chaque piste garde son nom et sa langue, la première est jouée par "
                             "défaut.\n\nLes fichiers SRT sont aussi posés à côté de la vidéo, "
                             "intégrés ou non.").pack(side="left", padx=6)

        # --- Compression HEVC (facultative) ---
        ttk.Label(pistes, text="Compression", style="CarteSection.TLabel").grid(row=4, column=0, sticky="nw",
                                                                                pady=(8, 0))
        self.compression_dl = ReglagesCompression(
            pistes, "Cliquez sur « Analyser » : l'application cherche d'abord ce que ce PC sait encoder.")
        self.compression_dl.grid(row=4, column=1, sticky="ew", padx=12, pady=(8, 0))

        ttk.Label(pistes, text="Enregistrer dans", style="CarteSection.TLabel").grid(row=7, column=0, sticky="w",
                                                                                     pady=(10, 0))
        ligne_d = ttk.Frame(pistes, style="Interne.TFrame")
        ligne_d.grid(row=7, column=1, sticky="ew", padx=12, pady=(10, 0))
        self.btn_dossier = ttk.Button(ligne_d, text="Changer…", command=self._choisir_dossier_dl)
        self.btn_dossier.pack(side="right")
        self.lbl_dossier = ttk.Label(ligne_d, text=str(self.dl_dossier), style="CarteTexte.TLabel")
        self.lbl_dossier.pack(side="left", fill="x", expand=True)

        # --- Résultat : passer directement au recalage ou à la traduction ---
        res = ttk.Frame(f, style="Carte.TFrame", padding=(14, 12))
        res.pack(fill="x", pady=(12, 0))
        ttk.Label(res, text="Sous-titres téléchargés", style="CarteSection.TLabel").pack(anchor="w")
        ligne_r = ttk.Frame(res, style="Interne.TFrame")
        ligne_r.pack(fill="x", pady=(6, 0))
        self.cb_srt = ttk.Combobox(ligne_r, state="disabled", width=40)
        self.cb_srt.pack(side="left", fill="x", expand=True)
        self.btn_dossier_ouvrir = poser_icone(ttk.Button(ligne_r, text="Ouvrir le dossier",
                                                         command=self._ouvrir_dossier_dl), "dossier")
        self.btn_dossier_ouvrir.pack(side="right", padx=(8, 0))
        ligne_r2 = ttk.Frame(res, style="Interne.TFrame")
        ligne_r2.pack(fill="x", pady=(8, 0))
        self.btn_vers_recalage = ttk.Button(ligne_r2, text="Recaler ce fichier", command=self._dl_vers_recalage)
        self.btn_vers_recalage.pack(side="left")
        self.btn_vers_trad = ttk.Button(ligne_r2, text="Ajouter à la traduction", command=self._dl_vers_traduction)
        self.btn_vers_trad.pack(side="left", padx=8)


        # Message sur sa propre ligne : un long compte rendu ne doit pas écraser les trois boutons
        bas = ttk.Frame(f, style="Interne.TFrame")
        bas.pack(side="bottom", fill="x")
        self.lbl_dl_prog = ttk.Label(f, text="", style="CarteTexte.TLabel", justify="left")
        self.lbl_dl_prog.pack(side="bottom", fill="x", pady=(0, 8))
        f.bind("<Configure>", lambda e: self.lbl_dl_prog.configure(wraplength=max(200, e.width - 40)), add="+")
        self.barre_dl = ttk.Progressbar(f, mode="determinate", maximum=100)
        self.barre_dl.pack(side="bottom", fill="x", pady=(14, 6))
        self.suivi_dl = Suivi(self.barre_dl, self.lbl_dl_prog)
        self.btn_telecharger = poser_icone(ttk.Button(bas, text="Télécharger", style="Accent.TButton",
                                                      command=self.telecharger_video), "telecharger", accent=True)
        self.btn_telecharger.pack(side="right")
        self.btn_dl_arreter = poser_icone(ttk.Button(bas, text="Arrêter", command=self.arret_dl.set), "stop")
        self.btn_dl_arreter.pack(side="right", padx=6)
        self.btn_dl_file = poser_icone(ttk.Button(bas, text="Ajouter à la file", command=self._ajouter_file_dl),
                                       "plus")
        self.btn_dl_file.pack(side="right")

        self._etat_dl()

    def _etat_dl(self):
        """Active ou grise les commandes de l'onglet selon ce qui est possible maintenant."""
        occupe = self.dl_en_cours
        pret = self.dl_info is not None and not occupe
        fini = bool(self.dl_resultats) and not occupe
        etat = lambda oui: "normal" if oui else "disabled"
        self.btn_analyser.configure(state=etat(not occupe))
        self.cb_connexion.configure(state="readonly" if not occupe else "disabled")
        self.entry_url.configure(state=etat(not occupe))
        self.btn_telecharger.configure(state=etat(pret))
        self.btn_dl_file.configure(state=etat(pret))
        self.btn_dl_arreter.configure(state=etat(occupe))
        self.btn_dossier.configure(state=etat(not occupe))
        audio_seul = self.audio_seul_var.get()
        video = pret and not audio_seul     # réglages qui n'ont de sens qu'avec l'image
        self.cb_qualite.configure(state="readonly" if video else "disabled")
        self.case_audio_seul.configure(state=etat(pret))
        if self.choix_audio.actif != (pret and bool(self.choix_audio.options)):
            self.choix_audio.activer(pret)
        if self.choix_st.actif != (video and bool(self.choix_st.options)):
            self.choix_st.activer(video)
        self.case_integrer.configure(state=etat(video and bool(self.choix_st.choisis())))
        self.cb_srt.configure(state="readonly" if fini else "disabled")
        self.btn_vers_recalage.configure(state=etat(fini))
        self.btn_vers_trad.configure(state=etat(fini))
        self.btn_dossier_ouvrir.configure(state=etat(self.dl_video is not None))
        self.compression_dl.activer(video)
        self._etat_file_dl()

    # --- Compression ---
    def _msg_dl_encodeurs(self, encodeurs):
        """Encodeurs HEVC de ce PC (détectés une fois) : valent pour les deux onglets."""
        self.encodeurs = encodeurs
        self.compression_dl.definir_encodeurs(encodeurs)
        self.compression_loc.definir_encodeurs(encodeurs)

    def _choisir_dossier_dl(self):
        d = filedialog.askdirectory(title="Dossier où enregistrer les vidéos", initialdir=str(self.dl_dossier))
        if d:
            self.dl_dossier = Path(d)
            self.lbl_dossier.configure(text=str(self.dl_dossier))

    def _ouvrir_dossier_dl(self):
        if self.dl_video is not None:
            montrer_fichier(self.dl_video)

    # --- Connexion aux sites qui demandent un compte ---
    def _appliquer_connexion(self):
        """Recalcule les arguments yt-dlp de la connexion choisie (lus ensuite par les fils)."""
        choix = self.connexion_var.get()
        if choix == CONNEXION_FICHIER and not Path(self.fichier_cookies or "").is_file():
            choix = CONNEXION_AUCUNE     # fichier déplacé ou supprimé depuis
            self.connexion_var.set(choix)
        self.connexion = (choix, args_connexion(choix, self.fichier_cookies))

    def _changer_connexion(self):
        choix = self.connexion_var.get()
        if choix == CONNEXION_FICHIER:
            fichier = filedialog.askopenfilename(
                title="Fichier de cookies (format Netscape, cookies.txt)",
                filetypes=[("Cookies", "*.txt"), ("Tous les fichiers", "*.*")],
                initialdir=str(Path(self.fichier_cookies).parent) if self.fichier_cookies else None)
            if not fichier:
                self.connexion_var.set(self.connexion[0])    # annulé : on garde la connexion d'avant
                return
            self.fichier_cookies = fichier
        self._appliquer_connexion()
        ecrire_reglages(connexion=self.connexion[0], fichier_cookies=self.fichier_cookies)
        nom = self.connexion[0]
        if nom == CONNEXION_AUCUNE:
            self._statut("Connexion : aucune (vidéos publiques seulement).", "info")
        elif nom == CONNEXION_FICHIER:
            self._statut(f"Connexion : cookies du fichier {self.fichier_cookies}", "ok")
        else:
            conseil = (" Sous Windows, si la lecture échoue, préférez Firefox ou un fichier cookies.txt."
                       if WINDOWS and nom != "Firefox" else "")
            self._statut(f"Connexion : session ouverte dans {nom}.{conseil}", "ok")

    def _lancer_dl(self, cible, *args):
        self.dl_en_cours = True
        self.arret_dl.clear()
        self._msg_dl_info("Démarrage…")
        self._etat_dl()
        self._lancer_fil(cible, *args)

    def analyser_video(self):
        url = self.entry_url.get().strip()
        if self.dl_en_cours or not url:
            return
        if not re.match(r"https?://", url, re.I):
            self._statut("Collez l'adresse complète de la page (elle commence par https://).", "erreur")
            return
        # Vidéo ouverte depuis une playlist (« …watch?v=…&list=… ») : laquelle des deux veut-on ?
        playlist = False
        if re.search(r"[?&]list=", url) and re.search(r"[?&]v=", url):
            playlist = messagebox.askyesno(
                "Vidéo d'une playlist",
                "Cette adresse ouvre une vidéo qui fait partie d'une playlist.\n\n"
                "Oui : analyser toute la playlist (pour en mettre les vidéos dans la file).\n"
                "Non : seulement cette vidéo.")
        if not self._accord_outils():
            self._statut("Téléchargement des outils refusé : rien n'a été lancé.", "info")
            return
        self._lancer_dl(self._travail_analyse, url, playlist)

    def _travail_analyse(self, url, playlist=False):
        poster = self.messages.put
        try:
            ytdlp, ffmpeg = self._preparer_outils(poster)
            if self.encodeurs is None:
                poster(("dl_info", "Recherche des encodeurs HEVC de ce PC…"))
                poster(("dl_encodeurs", encodeurs_disponibles(ffmpeg, self.arret_dl)))
            poster(("dl_info", "Analyse de la page…"))
            # --flat-playlist : une playlist est listée sans ouvrir chacune de ses vidéos (quelques
            # secondes au lieu de plusieurs minutes) ; sans effet sur une vidéo seule.
            # --write-auto-subs : sans lui, yt-dlp tait les traductions automatiques des vraies
            # pistes (YouTube : « fr-ar »…). Rien n'est écrit, -J ne télécharge rien.
            nom_cx, args_cx = self.connexion
            code, lignes = executer_ytdlp(ytdlp, ["-J", "--flat-playlist", "--no-warnings", "--write-auto-subs",
                                                  *args_cx,
                                                  "--yes-playlist" if playlist else "--no-playlist", url],
                                          self.arret_dl)
            texte = next((l for l in lignes if l.startswith("{")), None)
            if code != 0 or texte is None:
                raise RuntimeError(erreur_ytdlp(lignes, nom_cx))
            info = json.loads(texte)
            if info.get("_type") == "playlist" and not entrees_playlist(info):
                # Chaîne YouTube : ses « vidéos » sont ses onglets (Vidéos, Shorts, Direct), qui
                # échouaient ensuite un à un dans la file. On analyse plutôt l'onglet « Vidéos ».
                onglet = onglet_videos(info)
                if onglet:
                    poster(("dl_info", "Chaîne : analyse de son onglet « Vidéos »…"))
                    code, lignes = executer_ytdlp(ytdlp, ["-J", "--flat-playlist", "--no-warnings", *args_cx,
                                                          "--yes-playlist", onglet], self.arret_dl)
                    texte = next((l for l in lignes if l.startswith("{")), None)
                    if code != 0 or texte is None:
                        raise RuntimeError(erreur_ytdlp(lignes, nom_cx))
                    info = json.loads(texte)
                elif info.get("entries"):
                    raise RuntimeError("cette page regroupe plusieurs playlists : ouvrez celle que vous "
                                       "voulez et collez son adresse.")
            if info.get("_type") == "playlist":
                poster(("dl_playlist", info))
            else:
                poster(("dl_analyse", url, info))
        except Exception as e:
            self._poster_erreur("dl_fin", "Analyse", e)

    def _msg_dl_analyse(self, url, info):
        self.dl_info, self.dl_url = info, url
        self.dl_resultats, self.dl_video = [], None
        self.cb_srt.configure(values=[])
        self.cb_srt.set("")
        audios, hauteurs, sous_titres, proposee = pistes_disponibles(info)
        self.dl_audios = audios
        self.choix_audio.definir([(a.format_id, a.libelle) for a in audios],
                                 coches=[proposee.format_id] if proposee else (),
                                 invite="Piste unique (comprise dans la vidéo)")
        self.cb_qualite.configure(values=[QUALITE_MAX, *(f"{h}p" for h in hauteurs)])
        self.qualite_var.set(QUALITE_MAX)
        self.dl_libelles_st = dict(sous_titres)
        # Coché d'office : le vrai sous-titre français, jamais une piste automatique
        self.choix_st.definir(sous_titres, coches=[c for c, lib in sous_titres if c == "fr" and not est_auto(lib)],
                              invite="Aucun sous-titre proposé")
        duree = info.get("duration")
        morceaux = [info.get("title") or "Sans titre"]
        if duree:
            h, m = divmod(int(duree) // 60, 60)
            morceaux.append(f"{h} h {m:02d}" if h else f"{m} min")
        if info.get("extractor_key"):
            morceaux.append(info["extractor_key"])
        self.lbl_video.configure(text=" · ".join(morceaux))
        self.lbl_video.pack(fill="x", pady=(6, 0))
        if proposee and RE_VO.search(proposee.libelle):
            message = f"Version originale trouvée : « {proposee.libelle} ». Cochez d'autres pistes pour les garder aussi."
        elif len(audios) > 1:
            message = f"{len(audios)} pistes audio : cochez celles à garder."
        else:
            message = "Analyse terminée."
        self._msg_dl_fin(message, "ok", barre=0)

    def telecharger_video(self):
        if self.dl_en_cours or self.dl_info is None:
            return
        if self.entry_url.get().strip() != self.dl_url:
            self._statut("L'adresse a changé : cliquez d'abord sur « Analyser ».", "erreur")
            return
        # Dans l'ordre affiché (la VO d'abord) : la première piste cochée sera celle par défaut
        choisis = set(self.choix_audio.choisis())
        audios = [a for a in self.dl_audios if a.format_id in choisis]
        if self.dl_audios and not audios:
            self._statut("Cochez au moins une piste audio.", "erreur")
            return
        if not self._accord_outils():   # supprimés depuis l'analyse ?
            self._statut("Téléchargement des outils refusé : rien n'a été lancé.", "info")
            return
        self.dl_resultats, self.dl_video = [], None
        if self.audio_seul_var.get():
            self._lancer_dl(self._travail_audio_seul, self.dl_url, audios[:1], self.dl_dossier)
            return
        qualite = self.qualite_var.get()
        hauteur = int(qualite[:-1]) if qualite.endswith("p") else None
        codes = self.choix_st.choisis()
        integrer = self.integrer_var.get()
        self._lancer_dl(self._travail_telechargement, self.dl_url, audios, hauteur, codes, integrer,
                        self.dl_dossier, self.compression_dl.reglage())

    # Post-traitements de yt-dlp (progress.postprocessor) ; les autres : « Préparation du fichier… »
    ETAPES_YTDLP = {    # noms sans le préfixe « FFmpeg » (pp_key de yt-dlp)
        "VideoRemuxer": "Mise au format MKV…",
        "Merger": "Assemblage de la vidéo et des pistes audio…",
        "SubtitlesConvertor": "Conversion des sous-titres en SRT…",
        "FixupM3u8": "Correction du fichier vidéo…",
        "FixupM4a": "Correction du fichier audio…",
        "FixupStretched": "Correction du fichier vidéo…",
        "FixupTimestamp": "Correction du fichier vidéo…",
        "FixupDuration": "Correction du fichier vidéo…",
        "FixupDuplicateMoov": "Correction du fichier vidéo…",
        "MoveFiles": "Rangement du fichier…",
        "ExtractAudio": "Conversion en MP3…",
        "EmbedThumbnail": "Ajout de la pochette…",
        "ThumbnailsConvertor": "Préparation de la pochette…",
        "Metadata": "Ajout du titre et de l'artiste…",
    }

    def _executer_telechargement(self, ytdlp, args, dossier, noms, poster, arret):
        """(Thread) Lance yt-dlp avec suivi de la progression ; renvoie le fichier obtenu.
        dossier : un chantier (voir creer_chantier), que l'appelant efface."""
        args = ["--no-playlist", "--newline", "--progress", "--no-warnings", "-P", str(dossier),
                "--progress-template",
                "download:PROGRES %(progress._percent_str)s|%(progress._speed_str)s|"
                "%(progress._eta_str)s|%(info.format_id)s|%(info.vcodec)s",
                # Affiché même en mode silencieux, que --print impose : sans lui, aucune trace
                # de l'assemblage vidéo + audio, et la barre restait figée à 100 % tout du long
                "--progress-template", "postprocess:ETAPE %(progress.postprocessor)s|%(progress.status)s",
                "--print", "before_dl:TAILLE %(filesize,filesize_approx)s",     # connue avant de commencer
                "--print", "after_move:FICHIER %(filepath)s", *self.connexion[1], *args]

        def ligne(l):
            if l.startswith("PROGRES "):
                pc, vitesse, reste, fid, vcodec = (l[8:].split("|") + [""] * 5)[:5]
                if fid.strip() in noms:
                    quoi = f"Audio « {noms[fid.strip()]} »"
                else:
                    quoi = "Audio" if vcodec.strip() in ("none", "NA") else "Vidéo"
                poster(("dl_prog", quoi, pc.strip(), vitesse.strip(), reste.strip()))
            elif l.startswith("TAILLE "):
                # Deux fois la taille : à l'assemblage, les pistes séparées et le MKV sont là ensemble
                m = re.match(r"\d+", l[7:].strip())     # « NA » : le site ne la donne pas
                verifier_place(dossier, 2 * int(m.group()) if m else 0)
            elif l.startswith("ETAPE "):
                nom, _, etat = l[6:].partition("|")
                if etat.strip() == "started":
                    poster(("dl_info", self.ETAPES_YTDLP.get(nom.strip(), "Préparation du fichier…")))

        # yt-dlp relit la page avant le premier pourcentage : 5 à 30 s sur YouTube
        poster(("dl_info", "Connexion au site…"))
        code, lignes = telecharger_ytdlp(ytdlp, args, arret, ligne, lambda texte: poster(("dl_info", texte)))
        fichiers = [Path(l[8:].strip()) for l in lignes if l.startswith("FICHIER ")]
        if code != 0 or not fichiers or not fichiers[-1].exists():
            raise RuntimeError(erreur_ytdlp(lignes, self.connexion[0]))
        return fichiers[-1]

    def _travail_audio_seul(self, url, audios, dossier):
        """(Thread) Téléchargement lancé depuis l'onglet : le son seul, en MP3."""
        poster = self.messages.put
        try:
            fichier = self._telecharger_audio_seul(url, audios, dossier, self.arret_dl, poster)
            poster(("dl_termine", fichier, [], None, 0))
        except Exception as e:
            self._poster_erreur("dl_fin", "Téléchargement", e)

    def _telecharger_audio_seul(self, url, audios, dossier, arret, poster):
        """(Thread) Le son seul, en MP3 : une chanson sans son clip. audios : la piste cochée (ou aucune :
        la meilleure du site). Rangé directement dans le dossier choisi, pas dans un dossier de film.
        Renvoie le fichier obtenu."""
        noms = {a.format_id: a.libelle for a in audios}
        ytdlp, ffmpeg = self._preparer_outils(poster, arret)
        choix = f"{audios[0].format_id}/" if audios else ""
        chantier = creer_chantier(dossier)
        try:
            args = ["--ffmpeg-location", str(ffmpeg), "-o", modele_sortie(chantier), *ARGS_NOMS_FICHIERS,
                    "-f", f"{choix}ba/b",      # b : site sans piste audio séparée (on garde le son de la vidéo)
                    "-x", "--audio-format", "mp3", "--audio-quality", "0", *ARGS_INFOS_YTDLP,
                    "--embed-thumbnail", "--convert-thumbnails", "jpg", url]
            return sortir_du_chantier(self._executer_telechargement(ytdlp, args, chantier, noms, poster, arret), dossier)
        finally:
            effacer_chantier(chantier)

    def _travail_telechargement(self, url, audios, hauteur, codes, integrer, dossier, compression=None):
        """(Thread) Téléchargement lancé depuis l'onglet : vidéo + pistes choisies."""
        poster = self.messages.put
        try:
            resultat = self._telecharger_video(url, audios, hauteur, codes, integrer, dossier, compression,
                                               self.dl_libelles_st, self.arret_dl, poster)
            poster(("dl_termine", *resultat))
        except Exception as e:
            self._poster_erreur("dl_fin", "Téléchargement", e)

    def _telecharger_video(self, url, audios, hauteur, codes, integrer, dossier, compression, libelles_st,
                           arret, poster):
        """(Thread) La vidéo, ses pistes audio et ses sous-titres, assemblés (et compressés au besoin)
        dans un MKV rangé « Titre/Titre….mkv ». Renvoie (vidéo, SRT restés à côté, gain, nb intégrés).
        libelles_st : code -> nom de la piste de sous-titres dans le MKV."""
        ytdlp, ffmpeg = self._preparer_outils(poster, arret)
        chantier = creer_chantier(dossier)
        try:
            return self._telecharger_dans(chantier, ytdlp, ffmpeg, url, audios, hauteur, codes, integrer, dossier,
                                          compression, libelles_st, arret, poster)
        finally:
            effacer_chantier(chantier)

    def _telecharger_dans(self, chantier, ytdlp, ffmpeg, url, audios, hauteur, codes, integrer, dossier, compression,
                          libelles_st, arret, poster):
        """(Thread) Le travail de _telecharger_video, dans le sous-dossier provisoire `chantier`."""
        noms = {a.format_id: a.libelle for a in audios}
        args = ["--ffmpeg-location", str(ffmpeg), "-o", modele_sortie(chantier), *ARGS_NOMS_FICHIERS,
                "-f", selection_formats([a.format_id for a in audios]), "-S", tri_formats(hauteur),
                "--audio-multistreams",  # sinon yt-dlp ne garde qu'une piste audio
                # remux : un site qui donne un MP4 tout fait passe aussi en MKV (sous-titres intégrables)
                "--merge-output-format", "mkv", "--remux-video", "mkv", *ARGS_INFOS_YTDLP,   # titre, année, résumé, chapitres
                "--write-thumbnail", "--convert-thumbnails", "jpg"]  # miniature : jointe au MKV plus bas
        # Pause entre deux sous-titres : à la chaîne (playlist), YouTube répond vite « HTTP 429 »
        args_st = (["--write-subs", "--sub-langs", ",".join(codes), "--convert-subs", "srt",
                    "--sleep-subtitles", "2"] if codes else [])
        if any(est_auto(libelles_st.get(c, "")) for c in codes):
            # Pistes automatiques demandées. yt-dlp garde la vraie piste quand une langue a les deux.
            # Format TTML : le VTT automatique de YouTube répète chaque ligne (texte qui défile),
            # ce qui donne un SRT plein de doublons ; le TTML, lui, se convertit proprement
            args_st += ["--write-auto-subs", "--sub-format", "ttml/srt/best"]
        try:
            video = self._executer_telechargement(ytdlp, args + args_st + [url], chantier, noms, poster, arret)
        except RuntimeError as e:
            # yt-dlp abandonne toute la vidéo quand un sous-titre est refusé : on la reprend sans eux
            if not codes or "subtitle" not in str(e).lower():
                raise
            poster(("dl_info", "Sous-titres refusés par le site : nouvel essai sans eux…"))
            video = self._executer_telechargement(ytdlp, args + [url], chantier, noms, poster, arret)
        try:
            return self._finaliser_video(ffmpeg, video, audios, integrer, dossier, compression, libelles_st, arret, poster)
        except BaseException:
            # Arrêt ou échec APRÈS le téléchargement (compression, assemblage) : la vidéo est complète,
            # on la garde dans le dossier choisi, avec ses sous-titres
            for f in [video, *video.parent.glob("*.srt")]:
                try:
                    if f.exists():
                        sortir_du_chantier(f, dossier)
                except OSError:
                    pass
            raise

    def _finaliser_video(self, ffmpeg, video, audios, integrer, dossier, compression, libelles_st, arret, poster):
        """(Thread) Vidéo téléchargée : pistes nommées, sous-titres et pochette intégrés, compression au
        besoin, puis rangement dans « dossier/Titre ». Renvoie (vidéo, SRT, gain, nb intégrés)."""
        pochette = video.with_suffix(".jpg")    # miniature posée par yt-dlp (si le site en a une)
        debut = video.stem.lower() + "."
        srts = sorted(p for p in video.parent.iterdir()
                      if p.suffix.lower() == ".srt" and p.name.lower().startswith(debut))
        # Noms et langues des pistes, sous-titres intégrés (complets d'abord) : sans réencodage
        a_integrer = []
        if integrer:
            for p in srts:
                code_st = p.name[len(debut):-len(".srt")]
                a_integrer.append((p, code_st, libelles_st.get(code_st, nom_langue(code_st))))
            a_integrer.sort(key=lambda s: (bool(s[1].partition("-")[2]),
                                           s[1].partition("-")[0].lower() != LANGUE_UTILISATEUR))
        encodage = ENCODEURS_HEVC[compression[0]]["args"](compression[1]) if compression else None
        gain = None     # (taille avant, taille après) si la vidéo a été recompressée
        if video.suffix.lower() == ".mkv" and (audios or a_integrer or encodage or pochette.exists()):
            avant = video.stat().st_size
            etape = ["Compression HEVC" if encodage else "Finalisation du MKV"]
            poster(("dl_info", "Compression HEVC…" if encodage
                    else "Finalisation du MKV (noms et langues des pistes)…"))

            def avancement(fraction, vitesse, reste):
                poster(("dl_prog", etape[0], f"{fraction * 100:.1f}%", vitesse,
                        format_temps(reste)[:8] if reste is not None else ""))

            def info(texte):    # compression sans gain : on finalise la vidéo d'origine
                etape[0] = "Finalisation du MKV"
                poster(("dl_info", texte))
            garde = assembler_mkv(ffmpeg, video, audios, a_integrer, arret, encodage, avancement, info, pochette)
            if encodage:
                gain = (avant, video.stat().st_size if garde else None)
            # SRT intégrés : on retire les fichiers à côté de la vidéo, sinon les lecteurs
            # (VLC…) les chargent en plus des pistes du MKV et chaque langue apparaît deux fois
            integres = {p for p, _, _ in a_integrer}
            for p in integres:
                p.unlink(missing_ok=True)
            srts = [p for p in srts if p not in integres]
            nb_integres = len(integres)
        else:
            nb_integres = 0
        # « Titre/Titre.1080p.H264.IT[.SUBTITLE].mkv », d'après les pistes réellement obtenues : chaque
        # film dans son dossier, avec ses SRT non intégrés. La vidéo est déjà là : si ce rangement
        # échoue (ffprobe, arrêt demandé, fichier ouvert…), elle va dans le dossier choisi, sous son nom.
        try:
            video, srts = renommer_selon_convention(ffmpeg, video, srts, arret, dossier)
        except Exception as e:
            journal.noter("Rangement de la vidéo dans son dossier", e)
            video = sortir_du_chantier(video, dossier)
            srts = [sortir_du_chantier(p, dossier) for p in srts]
        return video, srts, gain, nb_integres

    def _msg_dl_info(self, texte):
        self.suivi_dl.attendre(texte)
        self._etape_dl = (texte, time.monotonic())
        if self._minuteur_dl is None:
            self._minuteur_dl = self.root.after(1000, self._compter_etape_dl)

    def _compter_etape_dl(self):
        """Étape sans pourcentage (assemblage, préparation…) : le temps écoulé à côté du texte,
        pour qu'on voie que l'application travaille toujours. S'arrête dès qu'une barre chiffrée
        ou la fin prend le relais."""
        self._minuteur_dl = None
        if self._etape_dl is None or not self.dl_en_cours:
            return
        texte, debut = self._etape_dl
        ecoule = time.monotonic() - debut
        if ecoule >= 3:     # les étapes éclair n'ont pas besoin de compteur
            self.lbl_dl_prog.configure(text=f"{texte} ({duree_lisible(ecoule)})")
        self._minuteur_dl = self.root.after(1000, self._compter_etape_dl)

    def _msg_dl_prog(self, quoi, pc, vitesse, reste):
        self._etape_dl = None
        self.suivi_dl.avancer(pc, f"{quoi} : {pc}", vitesse=vitesse, reste=reste)

    def _montrer_resultat_dl(self, video, srts):
        """Carte « Sous-titres téléchargés » : les SRT de la dernière vidéo obtenue."""
        self.dl_video, self.dl_resultats = video, srts
        self.cb_srt.configure(values=[p.name for p in srts])
        if srts:
            choix = next((p for p in srts if p.name.lower().endswith(".fr.srt")), srts[0])
            self.cb_srt.set(choix.name)
        else:
            self.cb_srt.set("")
        self._etat_dl()

    def _msg_dl_termine(self, video, srts, gain=None, nb_integres=0):
        self._montrer_resultat_dl(video, srts)
        n = len(srts)
        texte = f"Enregistré : {video.name}"
        if nb_integres:
            texte += f" · {nb_integres} sous-titre{'s' if nb_integres > 1 else ''} intégré{'s' if nb_integres > 1 else ''}"
        if n:
            texte += f" + {n} sous-titre{'s' if n > 1 else ''}"
        if gain and gain[1]:
            taille = taille_lisible
            texte += f" · compressé : {taille(gain[0])} → {taille(gain[1])} ({gain[1] * 100 // gain[0]} %)"
        elif gain:
            texte += " · compression inutile ici (gain trop faible), vidéo d'origine gardée"
        self._msg_dl_fin(texte, "ok", barre=100)

    def _msg_dl_fin(self, texte, genre, barre=0):
        self.dl_en_cours = False
        self._etape_dl = None
        self.suivi_dl.finir(texte, genre, barre)
        self._statut(texte, genre)
        self._etat_dl()

    def _srt_telecharge(self):
        nom = self.cb_srt.get()
        return next((p for p in self.dl_resultats if p.name == nom), None)

    def _dl_vers_recalage(self):
        srt = self._srt_telecharge()
        if srt is None:
            return
        if self.ouvrir_srt(srt):
            if self.dl_video is not None:   # au cas où le nom ne suffirait pas à la retrouver
                self.video, self.video_srt = self.dl_video, srt.name
            self.nb.select(self.onglet_recalage)

    def _dl_vers_traduction(self):
        srt = self._srt_telecharge()
        if srt is None:
            return
        if srt == self.fichier_auto:        # ajouté exprès : « Ouvrir » ne le remplacera plus
            self.fichier_auto = None
        if srt not in self.fichiers_trad:
            self.fichiers_trad.append(srt)
            try:
                self._ajouter_noms_detectes(lire_srt(srt)[0])
            except Exception:
                pass
        # « film.fr.srt » : la langue d'origine est le français
        code = langue_courte(srt.stem.rsplit(".", 1)[-1].lower()).split("-")[0]
        nom = NOMS_LANGUES.get(code)
        if nom in LANGUAGES and not self.travail_en_cours:
            self.source_var.set(nom)
        self._rafraichir_taches()
        self.nb.select(self.onglet_trad)
        self._statut(f"Ajouté à la file de traduction : {srt.name}", "ok")

"""Les travaux longs, sans interface : téléchargement, vidéo locale, traduction. Chaque fonction s'exécute dans
un fil et rend compte par un « suivi » : suivi.dire(texte) pour une étape, suivi.avancer(...) pour un pourcentage."""

import contextlib
import copy
import json
import re
import threading
from pathlib import Path

import requests

import journal
from commun import Interrompu, nom_outil, taille_lisible, verifier_place
from lisibilite import corriger
from recalage import format_temps, lire_srt
from telechargement import (
    ARGS_INFOS_YTDLP, ARGS_NOMS_FICHIERS, CONNEXION_AUCUNE, CONNEXION_FICHIER, CHOIX_CONNEXION, ENCODEURS_HEVC,
    LANGUE_UTILISATEUR, MiseAJourYtdlp, analyser_video_locale, args_connexion, assembler_mkv, creer_chantier,
    ecrire_reglages, effacer_chantier, encodeur_auto, encodeurs_disponibles, entrees_playlist, erreur_ytdlp, est_auto,
    executer, executer_ytdlp, installer_outils, lire_reglages, modele_sortie, nom_langue, noter_telecharge, onglet_videos,
    outil_ytdlp, pistes_disponibles, renommer_selon_convention, selection_formats, sortir_du_chantier, sous_titres_voulus,
    telecharger_ytdlp, traiter_video_locale, tri_formats
)
from traduction import (
    HORS_LIGNE_DISPONIBLE, MOTEUR_HORS_LIGNE, TOUS_LES_SUBSTITUTS, Cadence, Traducteur, TropDeRequetes, chaine_modeles,
    fonction_hors_ligne, modeles_manquants, resume_noms_manquants, traduire_sous_titres
)

# Sous-titres d'une vidéo qu'on peut ressortir en SRT (les autres sont des images : Blu-ray, DVD)
SOUS_TITRES_TEXTE = {"subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text"}


class GoogleRefuse(RuntimeError):
    """Google bloque et rien ne peut prendre le relais : inutile de lancer les traductions suivantes."""


class Moteur:
    """Un seul pour toute l'application : il garde ce que les travaux partagent."""

    def __init__(self):
        self.maj_ytdlp = MiseAJourYtdlp()       # une recherche par jour
        self.encodeurs = None                   # encodeurs HEVC de ce PC, cherchés une seule fois
        self._verrou_outils = threading.Lock()  # deux travaux ne doivent pas installer les outils ensemble
        self.cadence = Cadence()                # espace les requêtes à Google, toutes traductions confondues
        self.google_refuse = False              # Google a bloqué : la suite de la série passe hors ligne
        reglages = lire_reglages()
        choix = reglages.get("connexion")
        self.choisir_connexion(choix if choix in CHOIX_CONNEXION else CONNEXION_AUCUNE,
                               reglages.get("fichier_cookies") or "", garder=False)

    def choisir_connexion(self, choix, fichier_cookies="", garder=True):
        """Session ouverte dans un navigateur, ou fichier de cookies, pour les vidéos réservées à un compte."""
        if choix == CONNEXION_FICHIER and not Path(fichier_cookies or "").is_file():
            choix = CONNEXION_AUCUNE            # fichier déplacé ou supprimé depuis
        self.fichier_cookies = fichier_cookies
        self.connexion = (choix, args_connexion(choix, fichier_cookies))
        if garder:
            ecrire_reglages(connexion=choix, fichier_cookies=fichier_cookies)

    # --- Outils ---
    @contextlib.contextmanager
    def _outils_reserves(self, arret):
        while not self._verrou_outils.acquire(timeout=0.3):
            if arret.is_set():
                raise Interrompu
        try:
            yield
        finally:
            self._verrou_outils.release()

    def preparer_outils(self, suivi, arret):
        """yt-dlp et ffmpeg prêts (l'accord a été demandé avant), yt-dlp mis à jour une fois par jour."""
        with self._outils_reserves(arret):
            absent = outil_ytdlp() is None
            ytdlp, ffmpeg = installer_outils(suivi.dire, arret)
            if absent:
                self.maj_ytdlp.noter_faite()
            elif self.maj_ytdlp.a_faire():
                suivi.dire("Recherche d'une mise à jour de yt-dlp…")
                self.maj_ytdlp.chercher(ytdlp, arret)
        return ytdlp, ffmpeg

    def preparer_ffmpeg(self, suivi, arret):
        with self._outils_reserves(arret):
            return installer_outils(suivi.dire, arret, besoin_ytdlp=False)[1]

    def chercher_encodeurs(self, suivi, arret):
        ffmpeg = self.preparer_ffmpeg(suivi, arret)
        if self.encodeurs is None:
            suivi.dire("Recherche des encodeurs HEVC de ce PC…")
            self.encodeurs = encodeurs_disponibles(ffmpeg, arret)
        return self.encodeurs

    def _reglage(self, compression, suivi, arret):
        """(encodeur ou None pour le choix automatique, niveau) -> (encodeur, niveau). None : pas de compression."""
        if not compression:
            return None
        encodeurs = self.chercher_encodeurs(suivi, arret)
        if not encodeurs:
            raise RuntimeError("aucun encodeur HEVC ne marche sur ce PC : choisissez « Garder telle quelle ».")
        cle, niveau = compression
        return (cle if cle in encodeurs else encodeur_auto(encodeurs)), niveau

    # --- Analyse d'une adresse ---
    def _lire_page(self, ytdlp, url, arret, *options):
        nom_cx, args_cx = self.connexion
        code, lignes = executer_ytdlp(ytdlp, ["-J", "--no-warnings", *args_cx, *options, url], arret)
        texte = next((l for l in lignes if l.startswith("{")), None)
        if code != 0 or texte is None:
            raise RuntimeError(erreur_ytdlp(lignes, nom_cx))
        return json.loads(texte)

    def analyser_adresse(self, url, playlist, suivi, arret):
        """Réponse de yt-dlp pour une vidéo ou une playlist (« _type » les distingue)."""
        ytdlp, _ = self.preparer_outils(suivi, arret)
        suivi.dire("Lecture de la page…")
        # --flat-playlist : la liste sans ouvrir chaque vidéo. --write-auto-subs : sans lui, yt-dlp tait les
        # traductions automatiques des vraies pistes. Rien n'est écrit, -J ne télécharge rien.
        info = self._lire_page(ytdlp, url, arret, "--flat-playlist", "--write-auto-subs",
                               "--yes-playlist" if playlist else "--no-playlist")
        if info.get("_type") == "playlist" and not entrees_playlist(info):
            onglet = onglet_videos(info)        # une chaîne YouTube : ses entrées sont ses onglets
            if onglet:
                suivi.dire("Chaîne : lecture de son onglet « Vidéos »…")
                info = self._lire_page(ytdlp, onglet, arret, "--flat-playlist", "--yes-playlist")
            elif info.get("entries"):
                raise RuntimeError("cette page regroupe plusieurs playlists : ouvrez celle que vous voulez et "
                                   "collez son adresse.")
        return info

    # --- Téléchargement ---
    def telecharger(self, t, suivi, arret):
        """t : dict(url, dossier, audio_seul, hauteur, audios, codes, libelles_st, langues_st, integrer,
        compression, cle, marque, a_noter). audios à None : vidéo de playlist, ses pistes ne sont pas encore
        connues. Renvoie (fichier, SRT à côté, (taille avant, après) ou None, nombre de sous-titres intégrés)."""
        try:
            audios, codes, libelles = t["audios"], t["codes"], t["libelles_st"]
            if audios is None:
                ytdlp, _ = self.preparer_outils(suivi, arret)
                suivi.dire("Lecture de la page…")
                info = self._lire_page(ytdlp, t["url"], arret, "--no-playlist")
                if info.get("_type") == "playlist":
                    raise RuntimeError("c'est elle-même une playlist : ajoutez-la à part.")
                _, _, sous_titres, proposee = pistes_disponibles(info)
                audios = [proposee] if proposee else []
                codes = sous_titres_voulus(sous_titres, t["langues_st"])
                libelles = dict(sous_titres)
            if t["audio_seul"]:
                resultat = self._telecharger_audio_seul(t["url"], audios[:1], t["dossier"], arret, suivi), [], None, 0
            else:
                compression = self._reglage(t["compression"], suivi, arret)
                resultat = self._telecharger_video(t["url"], audios, t["hauteur"], codes, t["integrer"], t["dossier"],
                                                   compression, libelles, arret, suivi)
        except (Interrompu, requests.RequestException):
            raise
        except Exception:
            self.maj_ytdlp.noter_echec()        # un yt-dlp trop vieux est la première cause d'échec
            raise
        if t.get("a_noter"):                    # vidéo de playlist : ne sera plus cochée la prochaine fois
            with contextlib.suppress(OSError):
                noter_telecharge(t["dossier"], t["cle"], t.get("marque", ""))
        return resultat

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

    def _executer_telechargement(self, ytdlp, args, dossier, noms, suivi, arret):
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
                suivi.avancer(quoi, pc.strip(), vitesse.strip(), reste.strip())
            elif l.startswith("TAILLE "):
                # Deux fois la taille : à l'assemblage, les pistes séparées et le MKV sont là ensemble
                m = re.match(r"\d+", l[7:].strip())     # « NA » : le site ne la donne pas
                verifier_place(dossier, 2 * int(m.group()) if m else 0)
            elif l.startswith("ETAPE "):
                nom, _, etat = l[6:].partition("|")
                if etat.strip() == "started":
                    suivi.dire(self.ETAPES_YTDLP.get(nom.strip(), "Préparation du fichier…"))

        # yt-dlp relit la page avant le premier pourcentage : 5 à 30 s sur YouTube
        suivi.dire("Connexion au site…")
        code, lignes = telecharger_ytdlp(ytdlp, args, arret, ligne, suivi.dire)
        fichiers = [Path(l[8:].strip()) for l in lignes if l.startswith("FICHIER ")]
        if code != 0 or not fichiers or not fichiers[-1].exists():
            raise RuntimeError(erreur_ytdlp(lignes, self.connexion[0]))
        return fichiers[-1]

    def _telecharger_audio_seul(self, url, audios, dossier, arret, suivi):
        """(Thread) Le son seul, en MP3 : une chanson sans son clip. audios : la piste cochée (ou aucune :
        la meilleure du site). Rangé directement dans le dossier choisi, pas dans un dossier de film.
        Renvoie le fichier obtenu."""
        noms = {a.format_id: a.libelle for a in audios}
        ytdlp, ffmpeg = self.preparer_outils(suivi, arret)
        choix = f"{audios[0].format_id}/" if audios else ""
        chantier = creer_chantier(dossier)
        try:
            args = ["--ffmpeg-location", str(ffmpeg), "-o", modele_sortie(chantier), *ARGS_NOMS_FICHIERS,
                    "-f", f"{choix}ba/b",      # b : site sans piste audio séparée (on garde le son de la vidéo)
                    "-x", "--audio-format", "mp3", "--audio-quality", "0", *ARGS_INFOS_YTDLP,
                    "--embed-thumbnail", "--convert-thumbnails", "jpg", url]
            return sortir_du_chantier(self._executer_telechargement(ytdlp, args, chantier, noms, suivi, arret), dossier)
        finally:
            effacer_chantier(chantier)

    def _telecharger_video(self, url, audios, hauteur, codes, integrer, dossier, compression, libelles_st,
                           arret, suivi):
        """(Thread) La vidéo, ses pistes audio et ses sous-titres, assemblés (et compressés au besoin)
        dans un MKV rangé « Titre/Titre….mkv ». Renvoie (vidéo, SRT restés à côté, gain, nb intégrés).
        libelles_st : code -> nom de la piste de sous-titres dans le MKV."""
        ytdlp, ffmpeg = self.preparer_outils(suivi, arret)
        chantier = creer_chantier(dossier)
        try:
            return self._telecharger_dans(chantier, ytdlp, ffmpeg, url, audios, hauteur, codes, integrer, dossier,
                                          compression, libelles_st, arret, suivi)
        finally:
            effacer_chantier(chantier)

    def _telecharger_dans(self, chantier, ytdlp, ffmpeg, url, audios, hauteur, codes, integrer, dossier, compression,
                          libelles_st, arret, suivi):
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
            video = self._executer_telechargement(ytdlp, args + args_st + [url], chantier, noms, suivi, arret)
        except RuntimeError as e:
            # yt-dlp abandonne toute la vidéo quand un sous-titre est refusé : on la reprend sans eux
            if not codes or "subtitle" not in str(e).lower():
                raise
            suivi.dire("Sous-titres refusés par le site : nouvel essai sans eux…")
            video = self._executer_telechargement(ytdlp, args + [url], chantier, noms, suivi, arret)
        try:
            return self._finaliser_video(ffmpeg, video, audios, integrer, dossier, compression, libelles_st, arret, suivi)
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

    def _finaliser_video(self, ffmpeg, video, audios, integrer, dossier, compression, libelles_st, arret, suivi):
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
            suivi.dire("Compression HEVC…" if encodage
                    else "Finalisation du MKV (noms et langues des pistes)…")

            def avancement(fraction, vitesse, reste):
                suivi.avancer(etape[0], fraction * 100, vitesse, format_temps(reste)[:8] if reste is not None else "")

            def info(texte):    # compression sans gain : on finalise la vidéo d'origine
                etape[0] = "Finalisation du MKV"
                suivi.dire(texte)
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

    # --- Vidéo du disque ---
    def analyser_video(self, video, suivi, arret):
        return analyser_video_locale(self.preparer_ffmpeg(suivi, arret), video, arret)

    def assembler(self, video, srts, compression, suivi, arret):
        """Nouveau MKV à côté de `video`. srts : [(chemin, code, libellé)]. Renvoie (fichier ou None, texte)."""
        ffmpeg = self.preparer_ffmpeg(suivi, arret)
        infos = analyser_video_locale(ffmpeg, video, arret)
        reglage = self._reglage(compression, suivi, arret)
        encodage = ENCODEURS_HEVC[reglage[0]]["args"](reglage[1]) if reglage else None
        etape = ["Compression HEVC" if encodage else "Intégration des sous-titres"]
        suivi.dire(etape[0] + "…")

        def info(texte):        # compression sans gain : on intègre à la vidéo d'origine
            etape[0] = "Intégration des sous-titres"
            suivi.dire(texte)
        # Complets d'abord, le français en tête : c'est lui que les lecteurs affichent
        srts = sorted(srts, key=lambda s: (bool(s[1].partition("-")[2]),
                                           s[1].partition("-")[0].lower() != LANGUE_UTILISATEUR))
        sortie, garde = traiter_video_locale(
            ffmpeg, video, infos, srts, arret, encodage,
            lambda fraction, vitesse, reste: suivi.avancer(
                etape[0], fraction * 100, vitesse, format_temps(reste)[:8] if reste is not None else ""), info=info)
        if sortie is None:
            return None, "Compression inutile ici (gain trop faible) : aucun fichier créé."
        texte = f"Créé : {sortie.name}"
        if garde:
            avant, apres = Path(video).stat().st_size, sortie.stat().st_size
            texte += f" ({taille_lisible(avant)} → {taille_lisible(apres)})"
        elif encodage:
            texte += " (compression inutile ici, vidéo copiée telle quelle)"
        return sortie, texte

    def extraire_srt(self, video, rang, sortie, suivi, arret):
        """Ressort en SRT le sous-titre n° `rang` (0, 1…) contenu dans la vidéo. Ne remplace jamais un fichier."""
        ffmpeg = self.preparer_ffmpeg(suivi, arret)
        suivi.dire("Extraction du sous-titre…")
        sortie = Path(sortie)
        provisoire = sortie.with_name(sortie.stem + ".en-cours.srt")
        try:
            code, lignes = executer([ffmpeg / nom_outil("ffmpeg"), "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
                                     "-i", video, "-map", f"0:s:{rang}", "-c:s", "srt", provisoire], arret)
            if code != 0 or not provisoire.exists() or not len(lire_srt(provisoire)[0]):
                raise RuntimeError("ce sous-titre ne peut pas être extrait. " + (lignes[-1].strip() if lignes else ""))
            provisoire.rename(sortie)
        finally:
            provisoire.unlink(missing_ok=True)
        return sortie

    # --- Traduction ---
    def _traducteur(self, source, cible, hors_ligne, noms, suivi, arret, telechargement_permis=True):
        if not hors_ligne:
            return Traducteur(source, cible, arret, signaler=suivi.dire, cadence=self.cadence)
        modeles = chaine_modeles(source, cible, suivi.dire, arret, telechargement_permis=telechargement_permis)
        # Prénoms de remplacement compris : « Greta. » tout seul reste « Greta. »
        return Traducteur(source, cible, arret, signaler=suivi.dire, cadence=Cadence(0),
                          fonction=fonction_hors_ligne(modeles, [*noms, *TOUS_LES_SUBSTITUTS]))

    def traduire(self, t, suivi, arret):
        """t : dict(srt, source, cible, sortie, moteur, noms, genres). Écrit t["sortie"] ; renvoie un compte rendu."""
        subs = lire_srt(t["srt"])[0]
        secours = self.google_refuse and self._secours_possible(t)
        hors_ligne = t["moteur"] == MOTEUR_HORS_LIGNE or secours
        while True:     # au plus deux tours : Google, puis le hors ligne si Google bloque
            copie = copy.deepcopy(subs)
            try:
                trad = self._traducteur(t["source"], t["cible"], hors_ligne, t["noms"], suivi, arret, not secours)
                manquants = traduire_sous_titres(
                    copie, trad, lambda fait, total: suivi.avancer(f"{fait} sur {total} sous-titres",
                                                                   100 * fait / max(1, total)),
                    noms=t["noms"], genres=t["genres"])
                break
            except TropDeRequetes:
                self.google_refuse = True
                if hors_ligne or not self._secours_possible(t):
                    raise GoogleRefuse("Google refuse malgré les pauses. Réessayez plus tard, ou choisissez le moteur "
                                       "hors ligne.") from None
                hors_ligne = secours = True
                suivi.dire("Google refuse encore : passage au moteur hors ligne")
        # Une traduction est souvent plus longue que l'original : il faut plus de temps pour la lire
        lisibilite = corriger(copie).resume()
        copie.save(str(t["sortie"]), encoding="utf-8")
        texte = f"Créé : {Path(t['sortie']).name}" + (" (hors ligne, Google refusait)" if secours else "")
        if trad.erreurs:
            texte += f", {trad.erreurs} ligne{'s' if trad.erreurs > 1 else ''} non traduite{'s' if trad.erreurs > 1 else ''}"
        if manquants:
            texte += f" ({resume_noms_manquants(manquants)})"
        return f"{texte}. {lisibilite[0].upper()}{lisibilite[1:]}" if lisibilite else texte

    @staticmethod
    def _secours_possible(t):
        """Passé là tout seul, le moteur hors ligne ne sert qu'avec les modèles déjà installés."""
        return HORS_LIGNE_DISPONIBLE and t["source"] != "auto" and not modeles_manquants(t["source"], [t["cible"]])

    def apercu(self, subs, source, cible, moteur, noms, genres, suivi, arret):
        """Quelques sous-titres traduits, pour juger avant de lancer : [(original, traduit)]."""
        copie = copy.deepcopy(subs)
        trad = self._traducteur(source, cible, moteur == MOTEUR_HORS_LIGNE, noms, suivi, arret)
        traduire_sous_titres(copie, trad, None, noms=noms, genres=genres)
        return [(a.text, b.text) for a, b in zip(subs, copie)]

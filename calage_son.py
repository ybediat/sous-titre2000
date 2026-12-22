"""Début exact d'une réplique d'après le son : le passage net du calme à la voix, près d'une heure relevée
à la main. En cas de doute (musique, bruit de fond), on ne propose rien."""

import subprocess
import sys
import time
from array import array
from math import log10

from commun import nom_outil, normaliser, options_processus
from telechargement import PROCESSUS_EN_COURS, arreter_processus

RAYON = 1.0             # secondes : on cherche au plus à cette distance de l'heure relevée
CALME_AVANT = 0.4       # secondes de calme exigées juste avant la voix
VOIX_APRES = 0.3        # secondes sur lesquelles la voix doit tenir (un claquement de porte retombe avant)
SAUT_NET = 15.0         # décibels : écart exigé entre le calme et la voix
VOIX_MINIMALE = -50.0   # décibels : en dessous, c'est un souffle, pas une réplique
ECART_AMBIGU = 0.5      # secondes : deux débuts à peu près aussi proches, on ne choisit pas
DELAI = 15              # secondes laissées à ffmpeg en tout (disque réseau lent…)

FREQUENCE = 16000       # échantillons par seconde
TRANCHE = 0.01          # secondes : précision du repérage
SILENCE = -90.0         # décibels du silence numérique


def _lancer(commande, limite):
    """Sortie brute (octets) d'un outil. Lève RuntimeError s'il échoue ou s'il dépasse `limite`
    (time.monotonic())."""
    proc = subprocess.Popen([str(c) for c in commande], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, **options_processus())
    PROCESSUS_EN_COURS.add(proc)    # coupé si l'application se ferme
    try:
        sortie, erreurs = proc.communicate(timeout=max(0.1, limite - time.monotonic()))
    except subprocess.TimeoutExpired:
        arreter_processus(proc)
        try:
            proc.communicate(timeout=3)
        except subprocess.TimeoutExpired:
            pass        # même coupé, il attend le disque : on ne l'attend pas, lui
        raise RuntimeError("lecture du son trop longue")
    finally:
        PROCESSUS_EN_COURS.discard(proc)
    if proc.returncode != 0:
        raise RuntimeError(erreurs.decode("utf-8", "replace").strip() or "erreur de ffmpeg")
    return sortie


def _a_une_voie_centrale(ffmpeg, video, piste, limite):
    """Son 5.1 / 7.1 : les dialogues sont surtout sur la voie centrale, à part de la musique."""
    disposition = _lancer([ffmpeg / nom_outil("ffprobe"), "-v", "error", "-select_streams", f"a:{piste}",
                           "-show_entries", "stream=channel_layout", "-of", "default=nw=1:nk=1", video], limite)
    return normaliser(disposition.decode("utf-8", "replace")).startswith(("5.", "6.", "7."))


def _niveaux(ffmpeg, video, piste, debut, duree, centrale, limite):
    """Volume (décibels) de chaque TRANCHE du son à partir de `debut`, sans les graves (moteurs, vent)."""
    filtres = ["pan=mono|c0=FC"] if centrale else []
    # first_pts=0 : si la piste commence plus tard que l'image, le vide est rempli au lieu d'être sauté
    filtres += ["highpass=f=150", "aresample=async=1:first_pts=0"]
    octets = _lancer([ffmpeg / nom_outil("ffmpeg"), "-hide_banner", "-nostdin", "-loglevel", "error",
                      # seek_timestamp : heure absolue du fichier, la même que celle du lecteur
                      "-seek_timestamp", "1", "-ss", f"{debut:.3f}", "-i", video, "-map", f"0:a:{piste}", "-t", f"{duree:.3f}",
                      "-af", ",".join(filtres), "-ac", "1", "-ar", str(FREQUENCE), "-f", "s16le", "-"], limite)
    sons = array("h", octets[:len(octets) // 2 * 2])
    if sys.byteorder == "big":
        sons.byteswap()
    pas = round(FREQUENCE * TRANCHE)
    niveaux = []
    for k in range(0, len(sons) - pas + 1, pas):
        energie = sum(s * s for s in sons[k:k + pas]) / pas / 32768 ** 2
        niveaux.append(max(SILENCE, 10 * log10(energie)) if energie > 0 else SILENCE)
    return niveaux


def debuts_de_voix(niveaux):
    """Rangs des tranches où le son passe nettement du calme à la voix."""
    avant, apres = round(CALME_AVANT / TRANCHE), round(VOIX_APRES / TRANCHE)
    trouves = []
    k = avant
    while k <= len(niveaux) - apres:
        calme = sorted(niveaux[k - avant:k])
        fond = calme[len(calme) * 9 // 10]          # le plus fort du calme, à un petit bruit isolé près
        suite = sorted(niveaux[k:k + apres])
        voix = suite[len(suite) // 2]
        seuil = fond + SAUT_NET / 2
        # La montée commence exactement ici, et la voix tient ensuite (syllabes et petits creux compris)
        if (niveaux[k] > seuil and voix >= max(fond + SAUT_NET, VOIX_MINIMALE)
                and sum(n > seuil for n in suite) >= 0.6 * apres):
            trouves.append(k)
            k += avant
        else:
            k += 1
    return trouves


def trouver_debut(ffmpeg, video, t, piste=0, rayon=RAYON, origine=0.0):
    """Heure (secondes) où commence la réplique relevée à `t`, ou None en cas de doute.
    piste : rang de la piste audio écoutée ; rayon : écart maximal accepté ; origine : heure inscrite
    dans le fichier pour ce que le lecteur appelle zéro (les .ts, par exemple, ne partent pas de 0)."""
    limite = time.monotonic() + DELAI
    debut = max(0.0, t - RAYON - CALME_AVANT - 0.1)
    duree = t + RAYON + VOIX_APRES + 0.1 - debut
    centrale = _a_une_voie_centrale(ffmpeg, video, piste, limite)
    niveaux = _niveaux(ffmpeg, video, piste, origine + debut, duree, centrale, limite)
    if centrale and max(niveaux, default=SILENCE) < VOIX_MINIMALE:      # voie centrale vide : tout le son
        niveaux = _niveaux(ffmpeg, video, piste, origine + debut, duree, False, limite)
    heures = sorted((debut + k * TRANCHE for k in debuts_de_voix(niveaux)), key=lambda h: abs(h - t))
    heures = [h for h in heures if abs(h - t) <= min(rayon, RAYON)]
    if not heures or (len(heures) > 1 and abs(heures[1] - t) - abs(heures[0] - t) < ECART_AMBIGU):
        return None
    return round(heures[0], 3)

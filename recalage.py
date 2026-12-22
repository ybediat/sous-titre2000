"""Recalage des sous-titres : lecture des SRT, choix des points d'ancrage, calcul du
décalage et de l'étirement. Aucune interface ici : tout est testable à part."""

import re
from datetime import timedelta
from pathlib import Path

from commun import a_traduire, encodage_texte, secondes, video_du_srt
from fichier_srt import ouvrir_srt


DERIVE_MIN_DETECTABLE = 0.4  # secondes : en dessous, un étirement entre les ancres = imprécision de saisie


# =====================================================================
# Fonctions pures (sans interface) — testables à part
# =====================================================================
def vlc_time_to_timedelta(time_str):
    """Convertit un temps saisi en timedelta, ou None si le format est invalide.

    Formats acceptés : 01:23:45.678 · 01:23:45,678 · 83:12 · 1h20m5s · 4500 (secondes).
    """
    s = time_str.strip().replace(",", ".")
    if not s:
        return None
    m = re.fullmatch(r"(?:(\d+):)?(\d+):(\d+)(?:\.(\d{1,3}))?", s)
    if m:
        h, mi, se, ms = m.groups()
        # « .6 » veut dire 600 ms, pas 6 ms
        ms = int((ms or "0").ljust(3, "0"))
        return timedelta(hours=int(h or 0), minutes=int(mi), seconds=int(se), milliseconds=ms)
    m = re.fullmatch(r"(?:(\d+)\s*h)?\s*(?:(\d+)\s*m(?:in)?)?\s*(?:(\d+)\s*s)?", s, re.I)
    if m and any(m.groups()):
        h, mi, se = (int(x or 0) for x in m.groups())
        return timedelta(hours=h, minutes=mi, seconds=se)
    if re.fullmatch(r"\d+(?:\.\d+)?", s):
        return timedelta(seconds=float(s))
    return None


def format_temps(secondes):
    """Secondes -> « HH:MM:SS.mmm »."""
    ms = int(round(max(0.0, secondes) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def duree_lisible(sec):
    """75 -> « 1 min 15 s »."""
    m, s = divmod(int(sec), 60)
    return f"{m} min {s} s" if m else f"{s} s"


def lire_srt(chemin):
    """Ouvre un SRT quel que soit son encodage courant. Renvoie (subs, encodage)."""
    encodage = encodage_texte(Path(chemin).read_bytes())
    return ouvrir_srt(chemin, encodage), encodage


def calculer_recalage(points):
    """Régression linéaire nouveau = scale × ancien + offset sur des couples (ancien_s, nouveau_s).

    Renvoie (scale, offset, offset_simple). L'étirement est forcé à 1 seulement s'il ne se voit
    pas entre les ancres : s'il y décale de moins de DERIVE_MIN_DETECTABLE, c'est sans doute
    de l'imprécision de saisie. (Un seuil en % ne marche pas : 24 contre 23,976 im/s ne fait
    que 0,1 %, mais 7 s de dérive sur 2 h.)
    """
    n = len(points)
    if n == 1:
        return 1.0, points[0][1] - points[0][0], True
    sx = sum(p[0] for p in points)
    sy = sum(p[1] for p in points)
    sxy = sum(p[0] * p[1] for p in points)
    sxx = sum(p[0] * p[0] for p in points)
    denom = n * sxx - sx * sx
    if abs(denom) < 1e-9:
        return 1.0, (sy - sx) / n, True
    scale = (n * sxy - sx * sy) / denom
    offset = (sy - scale * sx) / n
    etendue = max(p[0] for p in points) - min(p[0] for p in points)
    if abs(scale - 1.0) * etendue < DERIVE_MIN_DETECTABLE:
        return 1.0, sum(p[1] - p[0] for p in points) / n, True
    return scale, offset, False


ERREUR_RELEVE = 0.3         # secondes : imprécision habituelle d'une heure relevée
DERIVE_GENANTE = 1.0        # secondes : décalage qu'on remarque à coup sûr en fin de film


def derive_possible(points, fin):
    """Décalage (secondes) que l'imprécision des relevés peut causer à `fin`, la fin du film. Plus les
    points sont proches, plus elle est grossie : une règle tenue par deux trous voisins pivote vite."""
    n = len(points)
    if n < 2:
        return 0.0
    moyenne = sum(a for a, _ in points) / n
    etalement = sum((a - moyenne) ** 2 for a, _ in points)
    if etalement < 1e-9:
        return float("inf")
    return ERREUR_RELEVE * (1 / n + (fin - moyenne) ** 2 / etalement) ** 0.5


def alerte_points_proches(points, fin, simple):
    """Texte d'avertissement si les points sont trop rapprochés pour la longueur du film, sinon None.
    simple : le recalage retenu est un pur décalage (aucune différence de vitesse vue)."""
    derive = derive_possible(points, fin)
    if derive <= DERIVE_GENANTE:
        return None
    ecart = max(a for a, _ in points) - min(a for a, _ in points)
    debut = f"⚠ Points trop proches ({duree_lisible(ecart)} entre le premier et le dernier) : "
    if simple:      # l'imprécision n'est pas grossie, mais une vraie dérive ne se verrait pas
        suite = "une différence de vitesse passerait inaperçue et décalerait la fin du film."
    else:
        suite = (f"une erreur de {ERREUR_RELEVE:.1f} s sur l'un d'eux peut décaler la fin du film "
                 f"d'environ {derive:.0f} s.").replace(".", ",", 1)
    return f"{debut}{suite} Relevez aussi un point plus éloigné."


NB_ANCRES = 4

CANDIDATS_PAR_ZONE = 8      # sous-titres proposés par « Changer de sous-titre » dans chaque zone

CONTEXTE = 3                # sous-titres affichés avant et après celui à recaler

RE_BALISES = re.compile(r"</?[A-Za-z][^<>]*>|\{[^}]*\}")


def texte_brut(texte):
    """Texte d'un sous-titre sur une ligne, sans balises <i> ni {\\an8}."""
    return " ".join(RE_BALISES.sub("", texte).split())


def note_ancre(subs, i):
    """Plus la note est haute, plus le début du sous-titre est facile à repérer dans la vidéo ;
    None = à éviter (musique, bruitage, vide). Un silence juste avant compte le plus : la
    réplique démarre alors nettement."""
    sub = subs[i]
    texte = texte_brut(sub.text)
    if not a_traduire(texte) or re.search(r"[♪♫#]", texte) or re.fullmatch(r"[\[(].*[\])]", texte):
        return None
    silence = secondes(sub.start) - secondes(subs[i - 1].end) if i > 0 else 4.0
    note = min(max(silence, 0.0), 4.0)
    note += min(len(texte), 40) / 40
    if len(texte) < 8:                                   # « Oui. », « Quoi ? » : trop fréquents
        note -= 1.5
    if secondes(sub.end) - secondes(sub.start) < 0.8:
        note -= 1.0
    if texte.startswith(("-", "–")):                     # deux personnes : qui parle en premier ?
        note -= 0.5
    if re.match(r"[\[(]", texte):                        # « [Homme] Bonjour » : voix souvent hors champ
        note -= 0.5
    return note


def choisir_ancres(subs, n=NB_ANCRES):
    """Découpe la zone [10e sous-titre, milieu du fichier] en n tranches et renvoie, pour chacune,
    les meilleurs candidats (du plus facile au moins facile à repérer). Jamais au-delà du milieu :
    pas de spoiler."""
    total = len(subs)
    debut = min(9, total - 1)
    fin = max(debut + 1, total // 2)
    if fin - debut < n:
        return [[i] for i in sorted({min(debut + k, total - 1) for k in range(n)})]
    zones = []
    for k in range(n):
        a = debut + round(k * (fin - debut) / n)
        b = debut + round((k + 1) * (fin - debut) / n)
        notes = [(note_ancre(subs, i), i) for i in range(a, b)]
        # À note égale, le plus proche du centre de la tranche : les ancres restent bien réparties
        bons = sorted(((nt, i) for nt, i in notes if nt is not None),
                      key=lambda x: (-x[0], abs(x[1] - (a + b) / 2)))
        candidats = [i for _, i in bons[:CANDIDATS_PAR_ZONE]] or [(a + b) // 2]
        zones.append(candidats)
    return zones


def choisir_validation(subs, ancres):
    """Sous-titre de vérification, jamais une ancre (sinon la vérification ne vérifie rien) :
    le plus facile à repérer entre les ancres 2 et 3, sinon entre deux autres, sinon juste après."""
    ancres = sorted(ancres)
    intervalles = list(zip(ancres, ancres[1:]))
    if len(intervalles) >= 2:
        intervalles.insert(0, intervalles.pop(1))
    for a, b in intervalles:
        notes = [(note_ancre(subs, i), i) for i in range(a + 1, b)]
        notes = [(nt, i) for nt, i in notes if nt is not None]
        if notes:
            return max(notes, key=lambda x: (x[0], -abs(x[1] - (a + b) / 2)))[1]
        if b - a >= 2:
            return (a + b) // 2
    if ancres and ancres[-1] + 1 < len(subs):
        return ancres[-1] + 1
    return None


def format_ecart(s, decimales=1):
    """-4.25 -> « −4,3 s » (virgule française, vrai signe moins)."""
    return f"{'−' if s < 0 else '+'}{abs(s):.{decimales}f}".replace(".", ",") + " s"


def deviner_video(srt):
    """film.en.srt -> film.mkv dans le même dossier ; None si rien ne correspond (voir commun.va_avec)."""
    return video_du_srt(srt)

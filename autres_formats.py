"""Lecture des sous-titres VTT (sites web) et ASS/SSA (animés), convertis en SRT (sans interface, sans ffmpeg).

Le SRT ne connaît que l'italique, le gras, le souligné et « en haut de l'image » ({\\an8}) : c'est ce qu'on garde.
Polices, couleurs, dessins et effets de karaoké sont perdus ; le fichier d'origine n'est jamais modifié."""

import html
import re
from pathlib import Path

from commun import decouper_srt, encodage_texte, normaliser
from fichier_srt import RE_FIN_LIGNE, FichierSrt, Heure, SousTitre
from lisibilite import corriger

EXTENSIONS_AUTRES = (".vtt", ".ass", ".ssa")
EXTENSIONS_SOUS_TITRES = (".srt", *EXTENSIONS_AUTRES)
EN_HAUT = r"{\an8}"


# =====================================================================
# VTT
# =====================================================================
_HEURE_VTT = r"(?:(\d+):)?(\d+):(\d+)[.,](\d{1,3})"
RE_HEURES_VTT = re.compile(rf"\s*{_HEURE_VTT}\s*-->\s*{_HEURE_VTT}(.*)")
RE_BALISE_VTT = re.compile(r"<(/?)([^<>\s.]*)[^<>]*>")
RE_HEURE_DANS_TEXTE = re.compile(r"<\d+:\d+[\d:.]*>")       # « <00:00:01.500> » : sous-titres qui défilent
RE_LIGNE_VTT = re.compile(r"\bline:(-?\d+(?:\.\d+)?)(%?)")


def _ms(h, m, s, fraction):
    # « .5 » et « .50 » : des dixièmes et des centièmes, contrairement au SRT
    return ((int(h or 0) * 60 + int(m)) * 60 + int(s)) * 1000 + int(fraction.ljust(3, "0")[:3])


def _texte_vtt(texte):
    """Garde <i>, <b> et <u> (sans leurs classes), retire le reste : <v Nom>, <c.jaune>, heures…"""
    texte = RE_BALISE_VTT.sub(lambda m: f"<{m[1]}{m[2].lower()}>" if m[2].lower() in ("i", "b", "u") else "", texte)
    return html.unescape(texte)


def _en_haut_vtt(reglages):
    m = RE_LIGNE_VTT.search(reglages)
    if not m:
        return False
    valeur = float(m[1])
    return valeur < 50 if m[2] else 0 <= valeur < 5         # en %, ou en lignes depuis le haut


def lire_vtt(contenu):
    lignes = RE_FIN_LIGNE.split(contenu.replace("\ufeff", ""))
    defile = bool(RE_HEURE_DANS_TEXTE.search(contenu))
    subs, avant, fin_avant = [], [], 0
    i = 0
    while i < len(lignes):
        m = RE_HEURES_VTT.match(lignes[i])
        i += 1
        if not m:
            continue        # en-tête, numéro, commentaire (NOTE), style
        texte = []
        # Une ligne vide termine le bloc. Chez YouTube, une ligne faite d'une seule espace n'est pas vide
        while (i < len(lignes) and (lignes[i].strip() or (defile and lignes[i]))
               and not RE_HEURES_VTT.match(lignes[i])):
            texte.append(lignes[i])
            i += 1
        g = m.groups()
        debut, fin = _ms(*g[:4]), _ms(*g[4:8])
        propres = [t for t in (_texte_vtt(l).strip() for l in texte) if t]
        if defile:
            # Texte qui défile (YouTube, automatique) : chaque bloc répète la fin du précédent au-dessus de la nouveauté
            entier = propres
            if debut - fin_avant < 1000:
                for n in range(min(len(avant), len(propres)), 0, -1):
                    if avant[-n:] == propres[:n]:
                        propres = propres[n:]
                        break
            avant, fin_avant = entier, fin
        if propres:
            haut = EN_HAUT if _en_haut_vtt(g[8]) else ""
            subs.append((debut, fin, haut + "\n".join(propres)))
    return subs


# =====================================================================
# ASS et SSA
# =====================================================================
RE_HEURE_ASS = re.compile(r"\s*(\d+):(\d+):(\d+)[.:,](\d{1,3})\s*")
RE_BLOC_ASS = re.compile(r"\{([^}]*)\}")
RE_COMMANDE = re.compile(r"\\(?:(p|an|a|i|b|u)(\d+)|(r)(?!nd)|(pos)\(\s*[-\d.]+\s*,\s*([-\d.]+)\s*\))")
CHAMPS_ASS = ["layer", "start", "end", "style", "name", "marginl", "marginr", "marginv", "effect", "text"]


def _section_ass(ligne):
    return normaliser(ligne).strip("[]") if ligne.strip().startswith("[") else None


def _nombre(texte, defaut=0.0):
    try:
        return float(texte)
    except (TypeError, ValueError):
        return defaut


def _texte_ass(texte, style, hauteur):
    """Texte SRT d'une réplique ASS. style : (italique, gras, souligné, en haut)."""
    etat = dict(zip("ibu", style[:3]))
    haut, dessin, position = style[3], False, None
    morceaux = []           # (texte, balises actives)

    def ajouter(t):
        if t and not dessin:    # un dessin vectoriel est écrit en clair : « m 0 0 l 100 0 »
            t = t.replace(r"\N", "\n").replace(r"\n", " ").replace(r"\h", " ")
            morceaux.append((t, "".join(b for b in "ibu" if etat[b])))
    fin = 0
    for m in RE_BLOC_ASS.finditer(texte):
        ajouter(texte[fin:m.start()])
        fin = m.end()
        for c in RE_COMMANDE.finditer(m[1]):
            nom, valeur = c[1], int(c[2] or 0)
            if nom == "p":
                dessin = valeur > 0
            elif nom == "an":
                haut = valeur >= 7
            elif nom == "a":            # ancienne numérotation : 5, 6 et 7 sont en haut
                haut = 5 <= valeur <= 7
            elif nom:
                etat[nom] = valeur == 1 or valeur >= 600       # « \b700 » : gras aussi
            elif c[3]:
                etat = dict(zip("ibu", style[:3]))
            elif c[4]:
                position = _nombre(c[5])
    ajouter(texte[fin:])
    if position is not None and hauteur:
        haut = position < hauteur / 2
    # Balises ouvertes et fermées autour de chaque morceau, sans enfermer les espaces ni les retours à la ligne
    sortie, actives = "", ""
    for t, balises in morceaux:
        if balises != actives and t.strip():
            sortie += "".join(f"</{b}>" for b in reversed(actives))
            blanc = t[:len(t) - len(t.lstrip())]
            sortie += blanc + "".join(f"<{b}>" for b in balises)
            t, actives = t.lstrip(), balises
        sortie += t
    corps = sortie.rstrip()
    corps += "".join(f"</{b}>" for b in reversed(actives))
    lignes = [re.sub(r"[ \t]+", " ", l).strip() for l in corps.split("\n")]      # les insécables restent
    corps = "\n".join(l for l in lignes if l)
    return (EN_HAUT if haut else "") + corps if re.sub(r"<[^>]*>", "", corps).strip() else ""


def lire_ass(contenu):
    section, champs, champs_style = "", CHAMPS_ASS, []
    styles, hauteur, subs = {}, 0, []
    for ligne in RE_FIN_LIGNE.split(contenu.replace("\ufeff", "")):
        nouvelle = _section_ass(ligne)
        if nouvelle is not None:
            section = nouvelle
            continue
        cle, deux_points, valeur = ligne.partition(":")
        if not deux_points:
            continue
        cle = normaliser(cle)
        if cle == "playresy":
            hauteur = _nombre(valeur.strip())
        elif "styles" in section and cle == "format":
            champs_style = [normaliser(c) for c in valeur.split(",")]
        elif "styles" in section and cle == "style":
            d = dict(zip(champs_style, (v.strip() for v in valeur.split(","))))
            place = int(_nombre(d.get("alignment"), 2))
            # Le gras d'un style est décoratif : ignoré. SSA (« V4 Styles ») a l'ancienne numérotation des places
            styles[normaliser(d.get("name")).lstrip("*")] = (
                _nombre(d.get("italic")) != 0, False, _nombre(d.get("underline")) != 0,
                5 <= place <= 7 if section == "v4 styles" else place >= 7)
        elif cle == "format":
            champs = [normaliser(c) for c in valeur.split(",")]
        elif cle == "dialogue":         # « Comment: » : notes de l'auteur, jamais affichées
            d = dict(zip(champs, valeur.split(",", len(champs) - 1)))
            debut, fin = (RE_HEURE_ASS.fullmatch(d.get(c, "")) for c in ("start", "end"))
            if not debut or not fin or normaliser(d.get("effect")) == "fx":     # karaoké découpé en syllabes
                continue
            style = styles.get(normaliser(d.get("style")).lstrip("*"), (False, False, False, False))
            texte = _texte_ass(d.get("text", ""), style, hauteur)
            if texte:
                subs.append((_ms(*debut.groups()), _ms(*fin.groups()), texte))
    return subs


# =====================================================================
# Vers le SRT
# =====================================================================
def _fusionner(subs):
    """Trie, et réunit les blocs au texte identique qui se touchent : calques d'un même panneau, ou animation
    enregistrée image par image."""
    resultat, derniers = [], {}
    for debut, fin, texte in sorted(subs, key=lambda s: s[:2]):
        deja = derniers.get(texte)
        if deja is not None and debut <= deja[1] + 10:
            deja[1] = max(deja[1], fin)
            continue
        derniers[texte] = bloc = [debut, fin, texte]
        resultat.append(bloc)
    return FichierSrt([SousTitre(n, Heure(d), Heure(f), t) for n, (d, f, t) in enumerate(resultat, 1)])


def lire_autre_format(chemin):
    """FichierSrt à partir d'un VTT, d'un ASS ou d'un SSA. Le contenu compte plus que l'extension."""
    donnees = Path(chemin).read_bytes()
    contenu = donnees.decode(encodage_texte(donnees), errors="replace")
    if contenu.lstrip("\ufeff \r\n").startswith("WEBVTT"):
        subs = lire_vtt(contenu)
    elif re.search(r"^\s*dialogue\s*:", contenu, re.I | re.M):
        subs = lire_ass(contenu)
    else:       # un SRT renommé, ou un VTT sans en-tête
        subs = [(s.start.ordinal, s.end.ordinal, s.text) for s in FichierSrt.lire(contenu) if s.text] or lire_vtt(contenu)
    if not subs:
        raise ValueError("aucun sous-titre trouvé dans ce fichier.")
    return _fusionner(subs)


def convertir_en_srt(chemin):
    """Écrit « X.en.srt » à côté de « X.en.ass », lisibilité corrigée. Renvoie (fichier, Bilan). Ne remplace jamais
    un fichier : un autre SRT de ce nom fait prendre un numéro, et une conversion déjà faite est réutilisée."""
    chemin = Path(chemin)
    subs = lire_autre_format(chemin)
    bilan = corriger(subs)
    contenu = subs.ecrire().encode("utf-8")
    base, langue, etiquettes = decouper_srt(chemin)
    debut = ".".join(m for m in (base, langue, *etiquettes) if m)
    n = 1
    while True:
        sortie = chemin.with_name(f"{debut}{'' if n == 1 else f'.{n}'}.srt")
        if not sortie.exists():
            sortie.write_bytes(contenu)
            return sortie, bilan
        if sortie.is_file() and sortie.read_bytes() == contenu:
            return sortie, bilan
        n += 1

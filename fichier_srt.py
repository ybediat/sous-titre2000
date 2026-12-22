"""Lecture et écriture des fichiers SRT (sans interface).

Un fichier SRT est une suite de blocs : un numéro, une ligne « début --> fin », le texte, une ligne
vide. Les fichiers trouvés sur internet sont souvent mal formés : on se repère donc aux lignes
d'heures, et le numéro ou la ligne vide peuvent manquer."""

import re
from collections import UserList
from dataclasses import dataclass, field
from pathlib import Path

# Toutes les fins de ligne possibles, y compris celles, rares, d'Unicode
RE_FIN_LIGNE = re.compile("\r\n|[\r\n\v\f\x85\u2028\u2029]")

# « 00:01:02,345 », et ses variantes : point au lieu de virgule, chiffres en moins, sans millisecondes
_HEURE = r"(-?)\s*(\d+)\s*:\s*(\d+)\s*:\s*(\d+)(?:\s*[,.:]\s*(\d+))?"
# Ce qui suit la 2e heure est la position à l'écran (« X1:10 X2:20 »), rare mais à garder
RE_LIGNE_HEURES = re.compile(rf"\s*{_HEURE}\s*-->\s*{_HEURE}(.*)")


@dataclass(frozen=True, order=True)
class Heure:
    """Une heure du film, en millisecondes. Les heures se comparent et se trient."""
    ordinal: int = 0

    def __str__(self):
        s, ms = divmod(self.ordinal, 1000)
        return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d},{ms:03d}"


@dataclass
class SousTitre:
    index: int = 0
    start: Heure = field(default_factory=Heure)
    end: Heure = field(default_factory=Heure)
    text: str = ""
    position: str = ""


def _heure(signe, h, m, s, ms):
    # « ,5 » vaut 5 ms et non 500 : c'est ainsi que les lecteurs vidéo le lisent
    if signe:       # avant le début du film
        return Heure(0)
    return Heure(((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int((ms or "0")[:3]))


class FichierSrt(UserList):
    """Liste des sous-titres d'un fichier, dans l'ordre du fichier."""

    def __init__(self, sous_titres=(), fin_ligne="\n"):
        super().__init__(sous_titres)
        self.fin_ligne = fin_ligne      # gardée à l'enregistrement : « \r\n » sous Windows, souvent

    @classmethod
    def lire(cls, contenu):
        """FichierSrt à partir du texte d'un fichier. Vide si aucune ligne d'heures n'y est trouvée."""
        fin_ligne = "\r\n" if "\r\n" in contenu else "\n"
        lignes = RE_FIN_LIGNE.split(contenu.replace("\ufeff", ""))
        heures = [(i, m) for i, m in enumerate(map(RE_LIGNE_HEURES.match, lignes)) if m]
        resultat = cls(fin_ligne=fin_ligne)
        for k, (i, m) in enumerate(heures):
            fin_bloc = len(lignes)
            if k + 1 < len(heures):
                fin_bloc = heures[k + 1][0]
                if cls._numero_au_dessus(lignes, fin_bloc, i + 1):
                    fin_bloc -= 1
            # Une ligne vide au milieu du texte couperait le bloc en deux dans les lecteurs : retirée
            texte = "\n".join(li.rstrip() for li in lignes[i + 1:fin_bloc] if li.strip())
            numero = lignes[i - 1].strip() if i and cls._numero_au_dessus(lignes, i, 0) else ""
            g = m.groups()
            resultat.append(SousTitre(int(numero) if numero.isdecimal() else k + 1,
                                      _heure(*g[:5]), _heure(*g[5:10]), texte, g[10].strip()))
        return resultat

    @staticmethod
    def _numero_au_dessus(lignes, i, debut):
        """Vrai si la ligne juste au-dessus de la ligne d'heures `i` est le numéro du bloc, et non la fin
        du texte précédent : un nombre, ou n'importe quoi d'isolé par une ligne vide."""
        if i - 1 < debut or not lignes[i - 1].strip():
            return False
        return lignes[i - 1].strip().isdecimal() or i - 1 == 0 or not lignes[i - 2].strip()

    def ecrire(self):
        """Texte du fichier, prêt à enregistrer."""
        blocs = []
        for s in self:
            position = f" {s.position}" if s.position else ""
            texte = f"{s.text}\n" if s.text else ""
            blocs.append(f"{s.index}\n{s.start} --> {s.end}{position}\n{texte}\n")
        return "".join(blocs).replace("\n", self.fin_ligne)

    def save(self, chemin, encoding="utf-8"):
        Path(chemin).write_bytes(self.ecrire().encode(encoding))


def ouvrir_srt(chemin, encodage):
    return FichierSrt.lire(Path(chemin).read_bytes().decode(encodage))

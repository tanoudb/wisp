"""Le lexique des champs : ce que veut dire un mot de la demande, et par quels indices une page le désigne.

Un seul tableau (`CONCEPTS`) sert à deux endroits, sans modèle de langue :
- `demande.comprendre` : un mot de la demande (« prix », « price », « tarif »…) donne un champ et son type ;
- `reperage` : les mots qu'un site écrit dans ses classes et ses attributs (`price_color`, `itemprop="author"`,
  `country-capital`) pour désigner ce champ, en français, en anglais, en allemand, en espagnol, en italien.

Les indices sont comparés par jeton, sans accents, au singulier (`prices` → `price`) : `price_color` donne `price` et
`color`, jamais « pri ». Un jeton qui écarte le champ (`old`, `barre`, `was`) compte contre lui.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .qualite import TypeChamp


@dataclass(frozen=True)
class Concept:
    nom: str  # le nom du champ dans la sortie
    type: TypeChamp
    mots: tuple[str, ...]  # ce que l'utilisateur écrit dans sa demande (comparés sans accents ni casse)
    indices: tuple[str, ...]  # jetons de classe, d'`id`, d'`itemprop`, de `data-*` qui désignent ce champ
    proches: tuple[str, ...] = ()  # jetons qui le suggèrent seulement (indice faible)
    contre: tuple[str, ...] = ()  # jetons qui l'écartent (« old price » n'est pas le prix)
    plusieurs: bool = False  # le champ est une liste (étiquettes) : une valeur par élément trouvé


def sans_accents(texte: str) -> str:
    return unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode()


def jeton(mot: str) -> str:
    """La forme de comparaison d'un jeton : sans accents, minuscules, singulier."""
    j = sans_accents(mot).lower()
    return j[:-1] if len(j) > 3 and j.endswith("s") else j


def jetons(valeur: str) -> list[str]:
    """`price_color` → price, color ; `countryCapital` → country, capital ; `col-md-4` → col, md, 4."""
    decoupe = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", valeur)
    return [jeton(m) for m in re.split(r"[^A-Za-z0-9À-ÿ]+", decoupe) if m]


_NEGATIFS_PRIX = (
    "old",
    "ancien",
    "barre",
    "strike",
    "was",
    "before",
    "original",
    "avant",
    "regular",
    "sale",
    "promo",
    "initial",
    "employee",
    "list",
    "full",
    "msrp",
    "rrp",
    "compare",
    "to",
    "max",
    "maximum",
    "upper",
    "end",
    "fin",
)

CONCEPTS: dict[str, Concept] = {
    c.nom: c
    for c in (
        Concept(
            "prix",
            "nombre",
            ("prix", "tarif", "tarifs", "montant", "cout", "price", "prices", "cost", "amount", "preis", "precio"),
            ("price", "prix", "preis", "precio", "prezzo", "amount", "tarif", "cost", "montant", "pricing", "cout"),
            ("money", "eur", "euro", "currency", "devise"),
            _NEGATIFS_PRIX,
        ),
        Concept(
            "loyer",
            "nombre",
            ("loyer", "rent"),
            ("loyer", "rent", "miete", "alquiler", "affitto"),
            ("price", "prix", "charges"),
            _NEGATIFS_PRIX,
        ),
        Concept(
            "surface",
            "nombre",
            ("surface", "superficie", "surface habitable", "m2", "area", "living area", "flache"),
            ("surface", "superficie", "area", "size", "sqm", "m2", "flache", "metraje", "sup", "habitable"),
        ),
        Concept(
            "ville",
            "texte",
            ("ville", "commune", "localite", "city", "town", "locality", "stadt", "ciudad"),
            ("ville", "city", "commune", "town", "locality", "localite", "stadt", "ciudad", "citta", "addresslocality"),
            ("location", "lieu", "localisation", "place", "address", "adresse", "venue"),
        ),
        Concept(
            "lieu",
            "texte",
            ("lieu", "salle", "endroit", "venue", "salle de spectacle", "lieu de spectacle", "salle de concert"),
            ("lieu", "venue", "salle", "hall", "endroit", "salle de spectacle", "salle de concert"),
            ("location", "localisation", "place", "address", "adresse"),
            # Un identifiant n'est pas le nom du lieu (Eventbrite, 17/12/2026 : `primary_venue_id` à « 297424707 »
            # lu à la place de `primary_venue.name`). Le jeton `id` écarte la clé ; l'objet `primary_venue`, lui,
            # se lit par sa sous-clé `name`.
            ("id", "uuid"),
        ),
        Concept(
            "lien",
            "lien",
            (
                "lien",
                "liens",
                "url",
                "href",
                "permalien",
                "link",
                "adresse web",
                "adresse internet",
                "adresse url",
                "lien de la fiche",
                "lien de l annonce",
                "lien web",
                "lien de la page",
                "page web",
            ),
            ("lien", "link", "url", "href", "permalink", "permalien", "detail", "details", "more"),
        ),
        Concept(
            "image",
            "lien",
            ("image", "photo", "visuel", "vignette", "miniature", "picture", "thumbnail", "img", "bild", "imagen"),
            ("image", "img", "photo", "picture", "thumbnail", "thumb", "vignette", "visuel", "bild", "imagen", "cover"),
            ("media", "figure"),
        ),
        Concept(
            "titre",
            "texte",
            ("titre", "intitule", "libelle", "title", "headline", "heading", "titel", "titulo"),
            ("title", "titre", "headline", "heading", "titel", "titulo", "libelle", "intitule", "label", "subject"),
            ("name", "nom", "product", "produit", "item", "article", "head", "copy", "content"),
        ),
        Concept(
            "nom",
            "texte",
            ("nom", "name", "denomination", "appellation"),
            ("name", "nom", "denomination", "appellation", "nombre"),
            ("title", "titre", "label", "libelle"),
        ),
        Concept(
            "description",
            "texte",
            ("description", "descriptif", "resume", "summary", "desc", "details", "beschreibung", "descripcion"),
            (
                "description",
                "descriptif",
                "desc",
                "summary",
                "resume",
                "excerpt",
                "snippet",
                "abstract",
                "chapo",
                "body",
            ),
            ("text", "texte", "intro", "content", "contenu", "teaser"),
        ),
        Concept(
            "reference",
            "texte",
            ("reference", "ref", "identifiant", "id", "sku", "numero de reference", "upc", "isbn"),
            ("reference", "ref", "sku", "id", "identifiant", "code", "upc", "isbn", "mpn", "gtin"),
        ),
        Concept(
            "pieces",
            "entier",
            ("pieces", "nombre de pieces", "nb de pieces", "nb pieces", "nombre de piece", "rooms", "zimmer"),
            ("pieces", "piece", "rooms", "room", "zimmer", "habitaciones", "locali"),
        ),
        Concept(
            "chambres",
            "entier",
            ("chambres", "nombre de chambres", "nb de chambres", "bedrooms", "schlafzimmer", "dormitorios"),
            ("chambres", "chambre", "bedrooms", "bedroom", "beds", "schlafzimmer", "dormitorios", "camere"),
        ),
        Concept(
            "date",
            "texte",
            ("date", "jour", "date de publication", "publie le", "published", "datum", "fecha", "posted"),
            ("date", "datum", "fecha", "published", "publication", "posted", "datetime", "time", "jour", "when"),
            ("created", "updated", "ago", "modifie", "mise"),
            # Un fuseau horaire n'est pas une date (`ianaTimeZone` de l'API Live Nation, 17/12/2026) : le jeton
            # `time` de `TimeZone` n'y désigne pas la date.
            ("zone", "timezone"),
        ),
        Concept(
            "annee",
            "entier",
            ("annee", "year", "jahr", "ano"),
            ("year", "annee", "jahr", "ano"),
        ),
        Concept(
            "note",
            "nombre",
            ("note", "evaluation", "notation", "rating", "score", "etoiles", "stars", "bewertung", "valoracion"),
            ("rating", "note", "star", "stars", "score", "etoile", "ratingvalue", "bewertung", "evaluation", "review"),
            ("avis", "grade"),
        ),
        Concept(
            "auteur",
            "texte",
            ("auteur", "autrice", "author", "ecrivain", "writer", "autor"),
            ("author", "auteur", "autor", "writer", "byline", "creator", "ecrivain", "autrice"),
            ("by", "par", "signature"),
        ),
        Concept(
            "categorie",
            "texte",
            ("categorie", "category", "rubrique", "genre", "kategorie", "categoria", "theme"),
            ("category", "categorie", "rubrique", "genre", "kategorie", "categoria", "section", "theme", "type"),
        ),
        Concept(
            "etiquettes",
            "texte",
            ("etiquettes", "etiquette", "tags", "tag", "mots cles", "mot cle", "labels", "keywords", "mots-cles"),
            ("tag", "etiquette", "keyword", "keywords", "label", "badge", "chip", "motcle"),
            plusieurs=True,
        ),
        Concept(
            "texte",
            "texte",
            ("texte", "text", "citation", "quote", "contenu", "content", "message", "phrase"),
            ("text", "texte", "quote", "citation", "content", "contenu", "message", "body", "phrase"),
        ),
        Concept(
            "capitale",
            "texte",
            ("capitale", "capital", "hauptstadt"),
            ("capital", "capitale", "hauptstadt"),
        ),
        Concept(
            "population",
            "entier",
            ("population", "habitants", "inhabitants", "einwohner", "poblacion"),
            ("population", "habitant", "inhabitant", "einwohner", "poblacion", "pop"),
        ),
        Concept(
            "pays",
            "texte",
            ("pays", "country", "land", "pais"),
            ("country", "pays", "land", "pais", "nation", "addresscountry"),
        ),
        Concept(
            "region",
            "texte",
            ("region", "departement", "state", "province", "bundesland"),
            ("region", "departement", "state", "province", "county", "bundesland"),
        ),
        Concept(
            "code_postal",
            "texte",
            ("code postal", "cp", "zip", "zipcode", "postal code", "plz"),
            ("postal", "postalcode", "zip", "zipcode", "cp", "plz", "codepostal"),
        ),
        Concept(
            "adresse_postale",
            "texte",
            ("adresse postale", "street address", "rue", "street"),
            ("address", "adresse", "street", "rue", "streetaddress", "anschrift"),
        ),
        Concept(
            "marque",
            "texte",
            ("marque", "brand", "brands", "fabricant", "manufacturer", "marke", "marca"),
            ("brand", "marque", "manufacturer", "fabricant", "marke", "marca", "maker", "vendor"),
        ),
        Concept(
            "devise",
            "texte",
            ("devise", "monnaie", "currency", "waehrung", "moneda"),
            ("currency", "devise", "pricecurrency", "monnaie", "waehrung", "moneda"),
        ),
        Concept(
            "ean",
            "texte",
            ("ean", "gtin", "code barre", "code barres", "code-barres", "barcode", "ean13", "gtin13"),
            ("ean", "gtin", "gtin13", "gtin12", "gtin8", "barcode", "ean13"),
        ),
        Concept(
            "couleur",
            "texte",
            ("couleur", "color", "colour", "farbe"),
            ("color", "colour", "couleur", "farbe"),
        ),
        Concept(
            "stock",
            "texte",
            ("stock", "disponibilite", "availability", "dispo", "verfugbarkeit", "disponibilidad"),
            ("stock", "availability", "disponibilite", "dispo", "instock", "verfugbarkeit"),
        ),
        Concept(
            "telephone",
            "texte",
            ("telephone", "tel", "phone", "telefon", "mobile", "portable"),
            ("phone", "tel", "telephone", "telefon", "mobile", "portable"),
        ),
        Concept(
            "email",
            "texte",
            ("email", "e-mail", "mail", "courriel", "adresse email", "adresse e-mail"),
            ("email", "mail", "courriel"),
        ),
    )
}

# Un mot de la demande → le concept qu'il désigne (le même mot ne désigne jamais deux concepts).
PAR_MOT: dict[str, Concept] = {}
for _c in CONCEPTS.values():
    for _m in _c.mots:
        _cle = " ".join(re.sub(r"[^a-z0-9]+", " ", sans_accents(_m.lower().replace("’", "'"))).split())
        PAR_MOT.setdefault(_cle, _c)


def concept_du_champ(nom: str) -> Concept | None:
    """Le concept d'un nom de champ de la sortie (`prix`, `auteur`…), ou None si le lexique ne connaît pas le mot."""
    return CONCEPTS.get(nom)

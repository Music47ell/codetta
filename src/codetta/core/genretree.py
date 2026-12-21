"""Genres as a family tree: Trap, Drill and Boom Bap under Hip-Hop; Shoegaze and Post-Punk under Rock.

Worked out from the genre names your files already have, never written to them. A genre joins a
family by its own name first (``EXACT``: the ones whose name alone wouldn't say, like Trip Hop or
Britpop), then by how its name ends ("Experimental Hip Hop", "Southern Rap", "Indie Rock", "Synth-Pop":
the last word usually says the family). A genre no rule knows stays on its own, as before.

Families, like genres, are found by ``genre_key`` (core/genres.py), so "Hip-Hop", "Hip Hop" and
"hiphop" are the same here too. A family's key is its name's key: "Hip-Hop" -> "hiphop", which is
also the key of the genre "Hip-Hop" itself, so songs tagged just "Hip-Hop" are in the family.
"""

from __future__ import annotations

from functools import lru_cache

from codetta.core.genres import genre_key

# The families, in the order they're thought of (the page sorts them by your songs).
FAMILIES = ("Hip-Hop", "R&B & Soul", "Pop", "Rock", "Metal", "Dance & Electronic", "Jazz", "Blues", "Country", "Folk",
            "Latin", "Reggae", "African", "Classical", "Soundtrack", "Gospel & Christian")

# A name's ending -> its family (checked longest first, on the genre's key: no spaces or punctuation).
ENDINGS = {
    "Hip-Hop": ("hiphop", "rap", "trap", "drill", "grime", "boombap", "crunk", "phonk", "horrorcore", "hyphy", "plugg", "rage",
                "jerk", "bounce", "chillhop", "gfunk"),
    "R&B & Soul": ("rb", "soul", "funk", "motown", "quietstorm", "newjackswing"),
    "Pop": ("pop",),
    "Rock": ("rock", "indie", "alternative", "grunge", "shoegaze", "postpunk", "punk", "emo", "newwave", "psychedelia",
             "psychedelic", "britpop", "prog", "noise"),
    "Metal": ("metal", "metalcore", "deathcore", "grindcore", "mathcore", "djent", "doom", "sludge", "thrash", "nu"),
    "Dance & Electronic": ("electronic", "electronica", "edm", "house", "techno", "trance", "step", "drumbass", "jungle",
                           "garage", "ambient", "idm", "breakbeat", "breaks", "electro", "synthwave", "vaporwave",
                           "downtempo", "triphop", "disco", "dance", "hardstyle", "footwork", "chillwave", "glitch"),
    "Jazz": ("jazz", "bebop", "hardbop", "bop", "swing", "bigband", "fusion"),
    "Blues": ("blues",),
    "Country": ("country", "bluegrass", "americana", "honkytonk", "outlaw"),
    "Folk": ("folk", "singersongwriter", "celtic"),
    "Latin": ("latin", "reggaeton", "salsa", "bachata", "cumbia", "merengue", "samba", "bossanova", "tango", "corridos",
              "regionalmexican", "banda", "norteno", "mariachi", "dembow", "urbanolatino", "latinurbano"),
    "Reggae": ("reggae", "dancehall", "dub", "ska", "rocksteady"),
    "African": ("afrobeats", "afrobeat", "afropop", "amapiano", "highlife", "gqom", "afroswing"),
    "Classical": ("classical", "baroque", "opera", "orchestral", "chambermusic", "symphony", "choral", "minimalism", "romantic"),
    "Soundtrack": ("soundtrack", "score", "filmscore", "videogamemusic", "musicals", "showtunes", "musical"),
    "Gospel & Christian": ("gospel", "christian", "worship", "ccm"),
}

# Names whose ending would put them in the wrong family (or that don't end in one at all).
EXACT = {
    "Trip Hop": "Dance & Electronic", "Britpop": "Rock", "Latin Trap": "Latin", "Latin Pop": "Latin", "Latin Rock": "Latin",
    "Country Pop": "Country", "Country Rock": "Country", "K-Pop": "Pop", "J-Pop": "Pop", "City Pop": "Pop",
    "Jazz Rap": "Hip-Hop", "Lo-Fi": "Hip-Hop", "Lo-Fi Hip Hop": "Hip-Hop", "Nu Metal": "Metal", "Post-Rock": "Rock",
    "Hardcore Punk": "Rock", "Hardcore Hip Hop": "Hip-Hop", "Hardcore": "Rock", "Soul Jazz": "Jazz", "Acid Jazz": "Jazz",
    "Jazz Funk": "Jazz", "Smooth Jazz": "Jazz", "Synthwave": "Dance & Electronic", "Disco": "Dance & Electronic",
    "Afro House": "Dance & Electronic", "Christian Rap": "Gospel & Christian", "Christian Rock": "Gospel & Christian",
    "New Age": "Dance & Electronic", "Neo-Psychedelia": "Rock", "Indie Pop": "Pop", "Dream Pop": "Pop",
    "Bedroom Pop": "Pop", "Art Pop": "Pop", "Musical Theatre": "Soundtrack", "Video Game": "Soundtrack",
    # Rap's own names that sound like other families'
    "New Jazz": "Hip-Hop", "Trap Metal": "Hip-Hop", "Chipmunk Soul": "Hip-Hop", "Ratchet": "Hip-Hop", "Jerk": "Hip-Hop",
    "2 Step": "Dance & Electronic", "Two Step": "Dance & Electronic", "Glitch Hop": "Dance & Electronic",
    "Regional Mexicano": "Latin", "Regional Mexican": "Latin", "NWOBHM": "Metal", "Industrial": "Rock",
}

_EXACT_KEYS = {genre_key(name): family for name, family in EXACT.items()}
_ENDINGS = sorted(((genre_key(end) or end, fam) for fam, ends in ENDINGS.items() for end in ends), key=lambda e: -len(e[0]))
FAMILY_KEYS = {genre_key(f): f for f in FAMILIES}
# Endings too vague to be a genre on their own ("Step" alone isn't dubstep, "Nu" isn't nu metal).
NOT_ALONE = {"step", "nu", "romantic", "noise", "bounce", "bop", "breaks", "score", "musical", "glitch"}


@lru_cache(maxsize=4096)
def family_of(name: str) -> str | None:
    """The family a genre belongs to ("Hip-Hop" for "Southern Trap"), or None: a genre of its own."""
    key = genre_key(name)
    if not key:
        return None
    if key in _EXACT_KEYS:
        return _EXACT_KEYS[key]
    if key in FAMILY_KEYS:
        return FAMILY_KEYS[key]
    for end, family in _ENDINGS:
        if (key == end and end not in NOT_ALONE) or (key.endswith(end) and len(key) - len(end) >= 2):
            return family
    return None


def family_key(family: str) -> str:
    return genre_key(family)

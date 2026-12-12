"""Published standard tariffs. Match the venue and its location before attaching a fare."""
from datetime import date
import unicodedata

from ..planning_models import Admission, Place

CHECKED = date(2026, 11, 28)
COLOSSEO = "https://colosseo.it/en/tickets/colosseum-roman-forum-palatine/"
COMBINED = "18 EUR / os. · bilet normalny 24 h, wspólny dla Koloseum, Forum i Palatynu"
VENUES = [
    (("Museu Nacional d'Art de Catalunya", "MNAC"), 41.3683, 2.1536, "museum",
     "12 EUR / os. · bilet normalny", "https://www.museunacional.cat/en/opening-hours-and-prices"),
    (("Sagrada Família", "Basílica de la Sagrada Família"), 41.4036, 2.1744, "monument",
     "26 EUR / os. · bilet podstawowy z audioprzewodnikiem", "https://sagradafamilia.org/en/sagrada-familia-ticket"),
    (("Koloseum", "Colosseo", "Colosseum"), 41.8902, 12.4922, "monument", COMBINED, COLOSSEO),
    (("Forum Romanum", "Foro Romano", "Roman Forum"), 41.8925, 12.4853, "monument", COMBINED, COLOSSEO),
]


def normalized(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if c.isalnum())


def enrich_venues(center, places):
    for names, lat, lon, category, terms, url in VENUES:
        if abs(center.lat - lat) > .10 or abs(center.lon - lon) > .12:
            continue
        keys = {normalized(name) for name in names}
        match = next((p for p in places if p.kind == "attraction" and normalized(p.name) in keys
                      and abs(p.lat-lat) < .008 and abs(p.lon-lon) < .008), None)
        if match is None:
            match = Place(id="venue:" + normalized(names[0]), name=names[0], lat=lat, lon=lon,
                          category=category, kind="attraction", source=url, indoor=category=="museum")
            places.append(match)
        match.admission = Admission(terms=terms, url=url, checked=CHECKED,
                                    amount_per_person=float(terms.split()[0]), currency="EUR",
                                    pass_id="colosseo-24h" if url == COLOSSEO else None)

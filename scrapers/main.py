"""Orchestrator: load config, discover races, run scrapers, geocode, output JSON.

Philosophy:
- Find ALL registrations of club members across ALL platforms
- Cache responses to avoid flooding APIs during development
- Cron runs nightly — performance is not critical, completeness is
- Be respectful: cache aggressively, moderate concurrency
"""

import json
import math
import os
import re
import shutil
import time
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from concurrent.futures import TimeoutError as FuturesTimeoutError
from dataclasses import asdict
from datetime import date, datetime, timezone, timedelta
from pathlib import Path

import requests
import yaml

from .base import Member, RaceResult, normalize_text, matches_known_member, canonical_member_name, pop_failures
from .geocoder import geocode, override
from .locate import event_key, find_location, found_this_run
from .chronometrage import ChronometrageScraper
from .chronometrage import discover_races as chronometrage_discover
from .chronostart import ChronoStartScraper
from .chronostart import discover_races as chronostart_discover
from .endurancechrono import EnduranceChronoScraper
from .endurancechrono import discover_races as endurancechrono_discover
from .espacecompetition import EspaceCompetitionScraper
from .espacecompetition import discover_races as espacecomp_discover
from .listino import ListinoScraper
from .listino import discover_races as listino_discover
from .klikego import KlikegoScraper
from .klikego import discover_races as klikego_discover
from .njuko import NjukoScraper
from .njuko import known_location as njuko_known_location
from .njuko import discover_races as njuko_discover
from .njuko import discover_utmb_races as utmb_discover
from .onsinscrit import OnSinscritScraper
from .onsinscrit import discover_races as onsinscrit_discover
from .protiming import ProtimingScraper
from .protiming import discover_races as protiming_discover
from .sportips import SportipsScraper
from .sportips import discover_races as sportips_discover
from .threewsport import ThreeWSportScraper
from .threewsport import discover_races as threewsport_discover
from .timepulse import TimePulseScraper
from .timepulse import discover_races as timepulse_discover
from .ipitos import IpitosScraper
from .ipitos import discover_races as ipitos_discover
from .runchrono import discover_races as runchrono_discover
from .sportsnconnect import SportsnConnectScraper
from .sportsnconnect import discover_races as sportsnconnect_discover
from .adeorun import AdeorunScraper
from .adeorun import discover_races as adeorun_discover

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.yml"
DATA_PATH = ROOT / "data" / "races.json"
DOCS_DATA_PATH = ROOT / "docs" / "data" / "races.json"
# Private full-names version (same public schema, but first_names = full names
# of every current member). Shipped in the private scraper-data artifact and
# served by the tailnet-only vhost courses.juulieen.fr — never by Pages.
PRIVATE_DATA_PATH = ROOT / "data" / "races_private.json"
# Public iCalendar feed (subscribe via webcal://) of races with members,
# past editions included (the calendar doubles as club history).
ICS_PATH = ROOT / "docs" / "data" / "races.ics"
SCRAPE_CACHE_PATH = ROOT / "data" / "scrape_cache.json"
# Persistent archive: accumulates every race ever found with members, so past
# races stay on the map after their participant list goes offline.
ARCHIVE_PATH = ROOT / "data" / "races_archive.json"

SCRAPERS = {
    "klikego": KlikegoScraper,
    "njuko": NjukoScraper,
    "onsinscrit": OnSinscritScraper,
    "protiming": ProtimingScraper,
    "chronometrage": ChronometrageScraper,
    "chronostart": ChronoStartScraper,
    "3wsport": ThreeWSportScraper,
    "espace-competition": EspaceCompetitionScraper,
    "sportips": SportipsScraper,
    "timepulse": TimePulseScraper,
    "endurancechrono": EnduranceChronoScraper,
    "listino": ListinoScraper,
    "ipitos": IpitosScraper,
    "sportsnconnect": SportsnConnectScraper,
    "adeorun": AdeorunScraper,
}

def _extract_first_name(member_name: str, known_members: list[str]) -> str:
    """Extract first name from a full name.

    Strategy:
    1. Match against known_members (format "NOM Prenom") to get reliable first name
    2. Fallback: in French race data, uppercase parts = last name, mixed-case = first name
    3. If all uppercase (e.g. "DUPONT JULIEN"), assume NOM PRENOM order, title-case the rest
    """
    # Try matching against known_members for reliable extraction
    name_parts = set(normalize_text(member_name).lower().split())
    if len(name_parts) >= 2:
        for km in known_members:
            km_parts_raw = km.split()
            km_parts_norm = set(normalize_text(km).lower().split())
            if len(km_parts_norm) < 2:
                continue
            shorter, longer = (
                (name_parts, km_parts_norm)
                if len(name_parts) <= len(km_parts_norm)
                else (km_parts_norm, name_parts)
            )
            if shorter.issubset(longer):
                # Found match — extract first name from config entry
                first_parts = [p for p in km_parts_raw if not p.isupper()]
                if first_parts:
                    return " ".join(first_parts)

    # Fallback: heuristic on the scraped name
    parts = member_name.split()
    first_parts = [p for p in parts if not p.isupper()]
    if first_parts:
        return " ".join(first_parts)

    # All uppercase: assume NOM PRENOM, take everything except first word
    if len(parts) >= 2:
        return " ".join(p.title() for p in parts[1:])
    return parts[0].title() if parts else ""


def _is_opted_in(member_name: str, display_optin: list[str]) -> bool:
    """Check if a member has opted in for first name display."""
    if not display_optin:
        return False
    return matches_known_member(member_name, display_optin)


def _build_display_names(optin: list[str], known_members: list[str]) -> dict[str, str]:
    """Build display names for opted-in members, disambiguating duplicate first names.

    E.g. if "FAITEAU Romain" and "RICHARD Romain" are both opted in,
    returns {"FAITEAU Romain": "Romain F.", "RICHARD Romain": "Romain R."}.
    """
    from collections import Counter

    # Extract raw first name for each optin entry
    raw = {entry: _extract_first_name(entry, known_members) for entry in optin}

    # Detect duplicates
    counts = Counter(raw.values())

    # Disambiguate with last name initial where needed
    display = {}
    for entry, first in raw.items():
        if counts[first] > 1:
            # First uppercase word in config entry = last name
            last_initial = entry.split()[0][0]
            display[entry] = f"{first} {last_initial}."
        else:
            display[entry] = first
    return display


MAX_WORKERS = 6

# Hard budget for the whole scraping phase. A single misbehaving site must never
# hang the run: once this is exceeded, stragglers are abandoned and the pipeline
# continues to geocoding/save with whatever was found. Overridable via env for
# cold/recovery runs (empty cache scrapes all ~3000 events). Normal cached runs
# finish well under this.
SCRAPE_BUDGET_S = int(os.environ.get("SCRAPE_BUDGET_S", 40 * 60))  # default 40 min
# Scraping also stops RUN_BUDGET_S after the start of the run (discovery
# included), so that geocoding, the cache save and the site build fit in the
# job's timeout-minutes: 50. On 8 Nov 2026, 12 min of discovery + 40 min of
# scraping hit the timeout: the job was killed and its cache was never saved.
RUN_BUDGET_S = int(os.environ.get("RUN_BUDGET_S", 38 * 60))

# Cache TTL: avoid re-scraping the same URL too often
CACHE_TTL_EMPTY = 48       # ~2 days for courses with 0 members (spread, see _ttl_hours)
CACHE_TTL_WITH_MEMBERS = 6  # 6h for courses with members (check for new registrations)


# --- Config & data ---

def load_config() -> dict:
    return yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))


def _helloasso_known_members(
    known_members: list[str],
) -> tuple[list[str], int, int | None, str | None]:
    """Add this season's HelloAsso members to ``known_members``.

    The club's HelloAsso organisation is the authoritative roster of the
    season (form « adhésion annuelle + licence »). config.yml keeps the rest:
    people who pay off HelloAsso (cash, cheque — the board's table), former
    members kept for past races. Additions only, never a removal: a late
    renewal must not make a member vanish from upcoming races. Names already
    listed in another spelling are not duplicated.

    Credentials are the ones of the birthday sync (``deploy/notify``):
    HELLOASSO_CLIENT_ID / HELLOASSO_CLIENT_SECRET / HELLOASSO_ORG. Without
    them, or when the API cannot be read, the config list is used as is — the
    scraper never fails for the roster. Returns (names, added, read, error):
    ``read`` is the roster size, ``None`` when HelloAsso is not configured.

    No name is printed: the repo and its CI logs are public.
    """
    try:
        from .anniversaires import (
            HELLOASSO_CLIENT_ID,
            HELLOASSO_CLIENT_SECRET,
            HELLOASSO_ORG,
            _helloasso_token,
            fetch_membership_items,
            name_key,
            season_cutoff,
        )

        if not (HELLOASSO_CLIENT_ID and HELLOASSO_CLIENT_SECRET and HELLOASSO_ORG):
            return known_members, 0, None, None
        items = fetch_membership_items(_helloasso_token(), season_cutoff(date.today()))
    except Exception as e:  # the roster must never break the run
        return known_members, 0, None, str(e)[:120]

    # Prénom et nom sont deux champs distincts chez HelloAsso : les prendre
    # séparément garde les noms composés (« Le Roux », « de la Fontaine »).
    roster: list[str] = []
    seen: set[str] = set()
    for item in items:
        user = item.get("user") or {}
        first = " ".join(str(user.get("firstName") or "").split())
        last = " ".join(str(user.get("lastName") or "").split())
        if not (first and last):
            continue
        name = f"{last.upper()} {first}"
        key = name_key(name)
        if key not in seen:
            seen.add(key)
            roster.append(name)

    merged = list(known_members)
    known_keys = {name_key(known) for known in merged}
    added = 0
    for name in roster:
        key = name_key(name)
        if key in known_keys or matches_known_member(name, merged):
            continue
        merged.append(name)
        known_keys.add(key)
        added += 1
    return merged, added, len(roster), None


def _detect_race_type(name: str, bibs: list[str]) -> str:
    """Detect race type from name and bib fields: trail, route, or other."""
    combined = (name + " " + " ".join(bibs)).lower()
    if re.search(r"\btrail\b", combined):
        return "trail"
    if re.search(
        r"\b(marathon|semi|foul[ée]es?|corrida|ekiden|\d+\s*km|\d+\s*miles|course|run\b|relais|endorun)",
        combined,
    ):
        return "route"
    if re.search(r"\b(marche|rando)", combined):
        return "marche"
    return "autre"


def _extract_distances(bibs: list[str]) -> list[float]:
    """Extract distances (in km) from bib/race names."""
    distances = set()
    for b in bibs:
        # Match "10KM", "21.1km", "27K", "45km", "80km"
        for m in re.finditer(r"(\d+(?:[.,]\d+)?)\s*(?:km|k)\b", b, re.IGNORECASE):
            distances.add(round(float(m.group(1).replace(",", ".")), 1))
        # "Marathon" -> 42km, "Semi-Marathon" -> 21km
        if re.search(r"\bmarathon\b", b, re.IGNORECASE) and not re.search(
            r"\bsemi", b, re.IGNORECASE
        ):
            distances.add(42.0)
        elif re.search(r"\bsemi", b, re.IGNORECASE):
            distances.add(21.0)
    return sorted(distances)


def _canonicalize_members(race: dict, known_members: list[str]) -> None:
    """Fold member names onto their config.yml spelling, in place.

    Platforms return the same runner under several spellings, so a race can
    end up listing "ROMAIN RICHARD" and "RICHARD Romain" as two people. Folding
    them keeps the runner count honest; identical names left over are merged,
    keeping every distinct bib.
    """
    merged: dict[str, dict] = {}
    bibs: dict[str, list[str]] = {}
    for member in race.get("members", []):
        name = canonical_member_name(member.get("name", ""), known_members)
        bib = member.get("bib", "")
        if name not in merged:
            merged[name] = {**member, "name": name}
            bibs[name] = [bib] if bib else []
            continue
        if bib and bib not in bibs[name]:
            bibs[name].append(bib)
        # One club-field match is enough to vouch for the runner.
        if not member.get("by_name"):
            merged[name]["by_name"] = False
    for name, entry in merged.items():
        entry["bib"] = " / ".join(bibs[name])
    race["members"] = list(merged.values())
    race["member_count"] = len(merged)


# Lieux corrigés à la main depuis la vue club (« lieu faux », notify.py serve),
# publiés sans aucun nom de membre : {"races": {race_id: {name, location, lat,
# lng}}}. Lus une fois par run ; indisponibles = aucune correction.
LIEUX_URL = os.environ.get("LIEUX_URL", "https://run.juulieen.fr/lieux.json")
_location_fixes: dict | None = None


def _load_location_fixes() -> dict:
    """Corrections de lieu de la vue club, une lecture par run.

    Un 404 est le cas normal tant que personne n'a utilisé « lieu faux ? » :
    le fichier n'est créé qu'à la première correction, ce n'est pas une panne
    (il a été annoncé « indisponible » à chaque run pendant des semaines pour
    cette seule raison). Une vraie panne réseau est retentée une fois : le
    serveur est chez Julien et la CI l'a manqué deux fois en dix jours.
    """
    global _location_fixes
    if _location_fixes is not None:
        return _location_fixes
    _location_fixes = {}
    error: Exception | None = None
    for attempt in (1, 2):
        try:
            resp = requests.get(LIEUX_URL, timeout=15)
        except requests.RequestException as e:
            error = e
        else:
            if resp.status_code == 404:
                return _location_fixes
            try:
                resp.raise_for_status()
                _location_fixes = resp.json().get("races") or {}
                return _location_fixes
            except (requests.RequestException, ValueError, AttributeError) as e:
                error = e
        if attempt == 1:
            time.sleep(3)
    print(f"  (corrections de lieu indisponibles : {error})")
    return _location_fixes


def _location_fix(race: dict) -> dict | None:
    """Correction de la vue club pour cette course : par id, sinon par nom
    d'événement (édition suivante) si la plateforme ne donne pas de lieu."""
    fixes = {
        rid: f for rid, f in _load_location_fixes().items()
        if isinstance(f, dict) and f.get("location")
        and isinstance(f.get("lat"), (int, float)) and isinstance(f.get("lng"), (int, float))
    }
    fix = fixes.get(race.get("id", ""))
    if fix or (race.get("location") and not race.get("location_auto")):
        return fix
    key = event_key(race.get("name", ""))
    return next((f for f in fixes.values() if key and event_key(f.get("name", "")) == key), None)


def geocode_race(race: dict, verbose: bool = False) -> bool:
    """Place a race in place (lat/lng, recomputed every time). True if placed.

    The platform's location goes through the strict geocoder. A race without
    one (Njuko) gets a manual OVERRIDES entry for its name, else a location
    found by a web search (locate.py), flagged `location_auto` so the map says
    so. The race name itself is never geocoded: BAN matched it to streets
    (« Loup Blanc » -> Rue du Blanc Loup, Vendeuil). Shared with cache_cli's
    archive repair so both paths place races the same way.
    """
    race.pop("lat", None)
    race.pop("lng", None)
    name = race.get("name", "")
    fix = _location_fix(race)
    if fix:
        race["location"], race["lat"], race["lng"] = fix["location"], fix["lat"], fix["lng"]
        race.pop("location_auto", None)
        return True
    if race.get("location_auto"):
        race["location"] = ""
        race.pop("location_auto")
    location = (race.get("location") or "").strip()

    if location:
        coords = geocode(location)
    else:
        coords = override(name)
        if coords is False:  # no manual fix for this name: search the web
            coords = None
            found = find_location(race) if name else None
            if found:
                race["location"], race["location_auto"] = found, True
                coords = geocode(found)
    if verbose and not coords:
        print(f"  Non placée : {name} ({race.get('location') or 'sans lieu'})")
    if coords:
        race["lat"], race["lng"] = coords
    return coords is not None


def _clean_text(value: str) -> str:
    """Strip and collapse whitespace (tabs/newlines leak from platform names)."""
    return re.sub(r"\s+", " ", (value or "").replace("\t", " ")).strip()


def _clean_location(location: str) -> str:
    """Normalize the place label to « Ville (86) ».

    Platforms mix « Ville, 86 », « Ville, Vienne », « Ville (86) » and bare
    names. A department given after a comma — as a code, as a code plus the
    name, or as the name alone — is folded back into the parenthesis form the
    map and the cards display everywhere.
    """
    location = _clean_text(location)
    match = re.match(r"^(.*?),\s*(\d{2,3})(?:\s*-\s*.*)?$", location)
    if match:
        return f"{match.group(1).strip()} ({match.group(2)})"
    match = re.match(r"^(.*?),\s*(.+?)$", location)
    if match:
        code = _DEPARTMENTS.get(normalize_text(match.group(2)).lower())
        if code:
            city = _clean_text(match.group(1))
            # « chatellerault » : la plateforme a perdu la casse, pas nous.
            if city.islower():
                city = city.title()
            return f"{city} ({code})"
    return location


# Départements : nom → code, pour ramener « Jarnac, Charente » à « Jarnac (16) ».
_DEPARTMENTS = {
    "ain": "01", "aisne": "02", "allier": "03",
    "alpes-de-haute-provence": "04", "hautes-alpes": "05",
    "alpes-maritimes": "06", "ardeche": "07", "ardennes": "08", "ariege": "09",
    "aube": "10", "aude": "11", "aveyron": "12", "bouches-du-rhone": "13",
    "calvados": "14", "cantal": "15", "charente": "16",
    "charente-maritime": "17", "cher": "18", "correze": "19",
    "corse-du-sud": "2A", "haute-corse": "2B", "cote-d-or": "21",
    "cotes-d-armor": "22", "creuse": "23", "dordogne": "24", "doubs": "25",
    "drome": "26", "eure": "27", "eure-et-loir": "28", "finistere": "29",
    "gard": "30", "haute-garonne": "31", "gers": "32", "gironde": "33",
    "herault": "34", "ille-et-vilaine": "35", "indre": "36",
    "indre-et-loire": "37", "isere": "38", "jura": "39", "landes": "40",
    "loir-et-cher": "41", "loire": "42", "haute-loire": "43",
    "loire-atlantique": "44", "loiret": "45", "lot": "46",
    "lot-et-garonne": "47", "lozere": "48", "maine-et-loire": "49",
    "manche": "50", "marne": "51", "haute-marne": "52", "mayenne": "53",
    "meurthe-et-moselle": "54", "meuse": "55", "morbihan": "56",
    "moselle": "57", "nievre": "58", "nord": "59", "oise": "60", "orne": "61",
    "pas-de-calais": "62", "puy-de-dome": "63", "pyrenees-atlantiques": "64",
    "hautes-pyrenees": "65", "pyrenees-orientales": "66", "bas-rhin": "67",
    "haut-rhin": "68", "rhone": "69", "haute-saone": "70",
    "saone-et-loire": "71", "sarthe": "72", "savoie": "73",
    "haute-savoie": "74", "paris": "75", "seine-maritime": "76",
    "seine-et-marne": "77", "yvelines": "78", "deux-sevres": "79",
    "somme": "80", "tarn": "81", "tarn-et-garonne": "82", "var": "83",
    "vaucluse": "84", "vendee": "85", "vienne": "86", "haute-vienne": "87",
    "vosges": "88", "yonne": "89", "territoire-de-belfort": "90",
    "essonne": "91", "hauts-de-seine": "92", "seine-saint-denis": "93",
    "val-de-marne": "94", "val-d-oise": "95", "guadeloupe": "971",
    "martinique": "972", "guyane": "973", "la-reunion": "974",
    "mayotte": "976",
}


# Multi-sport events: a registration there is not a club running result.
_NON_RUNNING_RE = re.compile(
    r"\b(triathlon|duathlon|aquathlon|v[eé]tathlon|swimrun|vtt|vae|"
    r"cyclo\w*|gravel|bike|cycling)\b",
    re.IGNORECASE,
)


def _is_non_running(race: dict) -> bool:
    return bool(_NON_RUNNING_RE.search(race.get("name") or ""))


# Épreuves dont le nom ne dit pas le type alors que la plateforme le donne
# pour un trail (SaintéLyon : 78 km, pas le mot « trail » dans le titre).
_TYPE_OVERRIDES = {
    "saintelyon": "trail",
}


def _enrich_race(race: dict, known_members: list[str] | None = None) -> dict:
    """Clean the text fields and add race_type / distances."""
    race["name"] = _clean_text(race.get("name") or "")
    if race.get("location"):
        race["location"] = _clean_location(race["location"])
    _canonicalize_members(race, known_members or [])
    bibs = [m.get("bib", "") for m in race.get("members", []) if m.get("bib")]
    # Use platform-provided race_type if already set, else detect from text.
    # « autre » (type inconnu, souvent hérité d'un ancien run) est re-détecté :
    # sans ça, une course dont le nom dit « trail » restait « autre » à vie.
    if not race.get("race_type") or race.get("race_type") == "autre":
        key = _event_name_key(race.get("name", "")).replace(" ", "")
        detected = next(
            (kind for frag, kind in _TYPE_OVERRIDES.items() if frag in key), ""
        ) or _detect_race_type(race.get("name", ""), bibs)
        race["race_type"] = detected or race.get("race_type") or "autre"
    # Merge platform-provided distances with bib-extracted ones
    existing = set(race.get("distances") or [])
    existing.update(_extract_distances(bibs))
    race["distances"] = sorted(existing)
    return race


def load_archive() -> dict:
    """Load the persistent race archive, keyed by race id."""
    if ARCHIVE_PATH.exists():
        try:
            data = json.loads(ARCHIVE_PATH.read_text(encoding="utf-8"))
            return {r["id"]: r for r in data.get("races", []) if r.get("id")}
        except Exception:
            pass
    return {}


def _event_name_key(name: str) -> str:
    """Comparable race name: accents, year and punctuation removed."""
    key = normalize_text(name or "").lower()
    key = re.sub(r"\b20\d\d\b", " ", key)
    return re.sub(r"[^a-z0-9]+", " ", key).strip()


def _haversine_km(a: dict, b: dict) -> float | None:
    """Distance between two races in km, or None when a point is missing."""
    if a.get("lat") is None or b.get("lat") is None:
        return None
    lat1, lon1, lat2, lon2 = map(
        math.radians, (a["lat"], a["lng"], b["lat"], b["lng"])
    )
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * 6371 * math.asin(math.sqrt(h))


# Mots qui ne disent rien du nom d'une épreuve (comparaison des titres).
_NAME_STOPWORDS = {
    "de", "du", "des", "la", "le", "les", "l", "d", "et", "en", "sur", "au",
    "aux", "a", "the", "of", "1er", "1ere", "2e", "3e",
}


def _name_tokens(name: str) -> set[str]:
    """Mots significatifs d'un nom de course (« Trail de la Cité » → trail, cite)."""
    return {
        word
        for word in _event_name_key(name).split()
        if len(word) > 1 and word not in _NAME_STOPWORDS
    }


def _similar_names(a: str, b: str) -> bool:
    """Les mots de l'un sont-ils tous dans l'autre ? (« Trail de la Cité » /
    « Trail Urbain Nocturne de la Cité de l'Écrit ») — un titre plus long d'une
    plateforme garde l'essentiel de l'autre."""
    ta, tb = _name_tokens(a), _name_tokens(b)
    if not ta or not tb:
        return False
    shorter, longer = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    return shorter <= longer


def _same_event(a: dict, b: dict) -> bool:
    """Deux fiches décrivent-elles la même épreuve, plateformes comprises ?

    Même date, même lieu (moins de 2 km, ou même libellé quand le point
    manque), et un nom qui se recoupe : identique, inclus l'un dans l'autre,
    ou dont les mots de l'un sont tous dans l'autre. Deux sous-domaines
    OnSinscrit suffisent alors, quel que soit le nombre de membres ; entre
    plateformes, il faut au moins un membre commun. Le nom seul ne suffit pas
    sans cette dernière condition (deux épreuves du même jour dans la même
    ville), et deux membres communs sans nom non plus (la randonnée qui double
    la corrida du même organisateur).
    """
    if a is b:
        return False
    if (a.get("date") or "")[:10] != (b.get("date") or "")[:10]:
        return False
    if not a.get("date"):
        return False

    distance = _haversine_km(a, b)
    if distance is None:
        same_place = bool(a.get("location")) and (
            _event_name_key(a.get("location")) == _event_name_key(b.get("location"))
        )
        if not same_place:
            return False
    elif distance > 2.0:
        return False

    name_a, name_b = _event_name_key(a.get("name")), _event_name_key(b.get("name"))
    same_name = bool(name_a) and bool(name_b) and (
        name_a == name_b
        or (len(name_a) > 12 and name_a in name_b)
        or (len(name_b) > 12 and name_b in name_a)
        or _similar_names(a.get("name"), b.get("name"))
    )
    members_a = {m.get("name", "").lower() for m in a.get("members") or [] if m.get("name")}
    members_b = {m.get("name", "").lower() for m in b.get("members") or [] if m.get("name")}
    common = len(members_a & members_b)
    same_platform = a.get("platform") == b.get("platform")

    if same_name and (common or same_platform):
        return True
    return False


def _drop_duplicate_events(races: dict) -> list[str]:
    """Retire les fiches en double d'un même événement, keyed by id.

    Deux causes : OnSinscrit sert parfois un événement sous deux sous-domaines
    (« trace-des-cagouilles-2026 » / « trace-de-cagouilles-2026 »), et un même
    événement s'inscrit sur deux plateformes (Semi-Marathon du Massif Forestier
    sur IPITOS et Njuko). La comparaison porte donc sur la date et le lieu,
    quel que soit la plateforme — voir `_same_event`. On garde la fiche dont
    le lieu porte un numéro de département, puis celle qui a le plus de
    membres, puis le plus petit id : un choix stable d'un run à l'autre, sinon
    la fiche retirée reviendrait comme « nouvelle ». Renvoie les ids retirés.
    """
    by_date: dict[str, list[dict]] = {}
    for race in races.values():
        if race.get("date"):
            by_date.setdefault(race["date"][:10], []).append(race)

    dropped: list[str] = []
    for day_races in by_date.values():
        if len(day_races) < 2:
            continue
        # Regroupement transitif (A≈B, B≈C => A, B, C).
        groups: list[list[dict]] = []
        for race in day_races:
            for group in groups:
                if any(_same_event(race, other) for other in group):
                    group.append(race)
                    break
            else:
                groups.append([race])

        for group in groups:
            if len(group) < 2:
                continue
            group.sort(key=lambda r: (
                not any(c.isdigit() for c in r.get("location") or ""),
                -int(r.get("member_count") or len(r.get("members") or [])),
                r.get("id") or "",
            ))
            for race in group[1:]:
                if race.get("id") in races:
                    dropped.append(race["id"])
                    del races[race["id"]]
    return dropped


def merge_archive(results: list[dict]) -> tuple[list[dict], list[dict]]:
    """Merge this run's races into the persistent archive.

    Past races no longer surfaced by discovery (participant list offline) are
    retained with their last-known members and coordinates. Races found again
    this run overwrite their archived version with fresh data.

    Returns (all_races, new_races) where new_races are ids never seen before
    (used to feed the WhatsApp notification queue).
    """
    archive = load_archive()
    known_ids = set(archive.keys())
    new_races = []
    for race in results:
        rid = race.get("id")
        if not rid:
            continue
        if rid not in known_ids:
            new_races.append(race)
        archive[rid] = race  # fresh data wins

    # Past Njuko races drop out of discovery, so they never get the town from
    # njuko._EVENT_LOCATIONS: fill it here. Then re-place every archived race:
    # a geocoder fix must reach past races too (cached, so nearly free).
    # Avant les doublons : `_same_event` compare les points quand ils existent.
    for race in archive.values():
        # Sportips names were read with the row's date and « Inscription »
        # glued on (fixed Nov 2026). Past races are no longer discovered, so
        # repair their archived copy here.
        m = re.match(r"(\d{2})/(\d{2})/(\d{4})(.+?)Inscription$", race.get("name", ""))
        if race.get("platform") == "sportips" and m:
            race["name"] = m.group(4).strip()
            race["date"] = race.get("date") or f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
        # The table also beats a town found by web search (location_auto).
        if race.get("platform") == "njuko" and (
            not race.get("location") or race.get("location_auto")
        ):
            town = njuko_known_location(race.get("name", ""))
            if town:
                race["location"] = town
                race.pop("location_auto", None)
        geocode_race(race)

    dropped = _drop_duplicate_events(archive)
    if dropped:
        print(f"  Doublons retirés: {', '.join(sorted(dropped))}")
    new_races = [r for r in new_races if r.get("id") in archive]

    ARCHIVE_PATH.parent.mkdir(parents=True, exist_ok=True)
    ARCHIVE_PATH.write_text(
        json.dumps(
            {
                "last_updated": datetime.now(timezone.utc).isoformat(),
                "races": list(archive.values()),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return list(archive.values()), new_races


def save_data(
    data: dict,
    known_members: list[str] | None = None,
    display_optin: list[str] | None = None,
) -> None:
    km = known_members or []
    optin = display_optin or []

    # Ne garder que les inscrits adhérents actuels (known_members) : une course
    # dont plus aucun inscrit détecté n'est au club disparaît des courses À
    # VENIR — carte, flux .ics, récap WhatsApp (qui lit le races.json complet).
    # Une course PASSÉE garde l'historique tel qu'il était : ses inscrits
    # étaient au club ce jour-là, même s'ils n'y sont plus aujourd'hui (44
    # courses archivées disparaissaient de « passées » pour cette raison).
    # L'archive brute (races_archive.json) n'est pas touchée : elle est écrite
    # avant, dans merge_archive, et conserve l'historique intégral.
    today = datetime.now(timezone.utc).date().isoformat()
    races = []
    dropped = []
    non_running = []
    for race in data.get("races", []):
        _enrich_race(race, km)  # canonicalise les noms AVANT le filtre
        # Triathlon, VTT, gravel… : une inscription là n'est pas une course à
        # pied du club (BIKE AND FOURME FESTIVAL, Triathlon de Gérardmer).
        # Filtré ici et pas dans l'archive : le nom d'une épreuve peut changer.
        if _is_non_running(race):
            non_running.append(race.get("name", "?"))
            continue
        date = (race.get("date") or "")[:10]
        if date and date < today:
            races.append({**race, "member_count": len(race.get("members") or [])})
            continue
        current = [
            m
            for m in race.get("members", [])
            if matches_known_member(m.get("name", ""), km)
        ]
        if not current:
            dropped.append(race.get("name", "?"))
            continue
        races.append({**race, "members": current, "member_count": len(current)})
    if non_running:
        print(f"  {len(non_running)} course(s) hors course à pied écartée(s) :")
        for name in sorted(non_running):
            print(f"    - {name}")
    if dropped:
        print(f"  {len(dropped)} course(s) sans membre actuel masquée(s) :")
        for name in sorted(dropped):
            print(f"    - {name}")
    data = {**data, "races": races}

    # Full version with member names (local only, gitignored)
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    DATA_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    # Public version for GitHub Pages: first names only (no last names)
    # Deployed via GitHub Actions artifact — never committed to Git.
    # Only members who explicitly opted in have their first name shown.
    display_names = _build_display_names(optin, km)

    def public_name(name: str) -> str | None:
        """Name shown on the public site: the opt-in display name, or None."""
        if not name or not _is_opted_in(name, optin):
            return None
        for entry in optin:
            if matches_known_member(name, [entry]):
                return display_names[entry]
        return None

    public_races = []
    for race in races:
        public_race = {k: v for k, v in race.items() if k != "members"}
        # Build first_names list — only for members who consented (opt-in)
        public_race["first_names"] = [
            shown
            for member in race.get("members", [])
            if (shown := public_name(
                member.get("name", "") if isinstance(member, dict) else member.name
            ))
        ]
        public_races.append(public_race)

    public_data = {
        "last_updated": data["last_updated"],
        "races": public_races,
    }
    DOCS_DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    DOCS_DATA_PATH.write_text(
        json.dumps(public_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # Private full-names version: same public schema, but first_names carries
    # the FULL names of every (current) member. Written next to the full
    # races.json so it lands in the private scraper-data artifact — the
    # tailnet-only vhost serves it, GitHub Pages never sees it.
    private_races = []
    for race in races:
        private_race = {k: v for k, v in race.items() if k != "members"}
        private_race["first_names"] = [
            m.get("name", "") for m in race.get("members", []) if m.get("name")
        ]
        # Found by name only (club field empty or different): where homonyms
        # come from. The club view marks them so Julien can check at a glance.
        private_race["by_name"] = [
            m["name"] for m in race.get("members", [])
            if m.get("name") and m.get("by_name")
        ]
        # Full name → public display name (opt-in only). Lets the exclusion
        # service publish an exclusion without ever writing a full name to the
        # public exclusions.json (anonymous members map to nothing).
        private_race["public_names"] = {
            m["name"]: shown for m in race.get("members", [])
            if m.get("name") and (shown := public_name(m["name"]))
        }
        private_races.append(private_race)
    PRIVATE_DATA_PATH.write_text(
        json.dumps(
            {"last_updated": data["last_updated"], "races": private_races},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    # Public calendar feed (subscribe via webcal://) — full history included,
    # so subscribers see past editions too (2026-09-26, demande Julien)
    generate_ics(public_races)


# --- iCalendar feed ---

def _ics_escape(text: str) -> str:
    """Escape a text value per RFC 5545 (backslash, comma, semicolon, newline)."""
    return (
        (text or "")
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def _ics_fold(line: str) -> str:
    """Fold a content line to <=75 octets with CRLF + space continuation."""
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return line
    out, chunk = [], b""
    for ch in line:
        b = ch.encode("utf-8")
        # First line caps at 75 octets, continuations at 74 (leading space)
        cap = 75 if not out else 74
        if len(chunk) + len(b) > cap:
            out.append(chunk.decode("utf-8"))
            chunk = b
        else:
            chunk += b
    out.append(chunk.decode("utf-8"))
    return "\r\n ".join(out)


def generate_ics(public_races: list[dict]) -> None:
    """Write docs/data/races.ics: one all-day VEVENT per race, past included.

    Uses the same public, opted-in data as the public JSON (first names only).
    Designed to be subscribed to via webcal:// so phones refresh it automatically.
    Past races stay in the feed (archive) so the calendar doubles as history.
    """
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//RunEvent86//Ou court le club//FR",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:Courses Run Event 86",
        "NAME:Courses Run Event 86",
        "X-WR-TIMEZONE:Europe/Paris",
        "REFRESH-INTERVAL;VALUE=DURATION:PT12H",
        "X-PUBLISHED-TTL:PT12H",
    ]

    count = 0
    for race in public_races:
        date = (race.get("date") or "")[:10]
        if not date:
            continue
        try:
            d = datetime.strptime(date, "%Y-%m-%d")
        except ValueError:
            continue

        dtstart = d.strftime("%Y%m%d")
        dtend = (d + timedelta(days=1)).strftime("%Y%m%d")
        name = race.get("name", "Course")
        mc = race.get("member_count", 0)
        names = race.get("first_names") or []
        location = race.get("location") or ""
        url = race.get("url") or ""
        uid = race.get("id") or f"{dtstart}-{name}"

        summary = f"🏃 {name} ({mc} RunEvent)"
        first_line = f"{mc} membre(s) du club inscrit(s)"
        if names:
            first_line += " : " + ", ".join(names)
        desc = first_line + (f"\n{url}" if url else "")

        ev = [
            "BEGIN:VEVENT",
            f"UID:{_ics_escape(uid)}@runevent86",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{dtstart}",
            f"DTEND;VALUE=DATE:{dtend}",
            f"SUMMARY:{_ics_escape(summary)}",
            f"DESCRIPTION:{_ics_escape(desc)}",
        ]
        if location:
            ev.append(f"LOCATION:{_ics_escape(location)}")
        if url:
            ev.append(f"URL:{url}")
        ev.append("END:VEVENT")
        lines.extend(ev)
        count += 1

    lines.append("END:VCALENDAR")

    ICS_PATH.parent.mkdir(parents=True, exist_ok=True)
    ICS_PATH.write_text("\r\n".join(_ics_fold(ln) for ln in lines) + "\r\n", encoding="utf-8")
    print(f"  Calendrier .ics: {count} course(s) → {ICS_PATH.name}")


# --- Scrape cache ---

def load_scrape_cache() -> dict:
    cache = {}
    if SCRAPE_CACHE_PATH.exists():
        try:
            cache = json.loads(SCRAPE_CACHE_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    # Manual races have no URL: they all shared the "" entry, so the cached
    # data of one (members, town) was served for the others and the discovery
    # location of the last one overwrote it (14/12: Marathon de la Côte
    # d'Amour placed in Aulus-les-Bains). They are rebuilt from config on
    # every run instead; drop the old shared entry.
    cache.pop("", None)
    return cache


def save_scrape_cache(cache: dict) -> None:
    SCRAPE_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    SCRAPE_CACHE_PATH.write_text(
        json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def should_scrape(url: str, cache: dict) -> bool:
    entry = cache.get(url)
    if not entry:
        return True
    last = entry.get("last_scraped", "")
    if not last:
        return True
    try:
        last_dt = datetime.fromisoformat(last)
    except (ValueError, TypeError):
        return True
    member_count = entry.get("member_count", 0)
    ttl = CACHE_TTL_WITH_MEMBERS if member_count > 0 else _ttl_hours(url)
    return datetime.now(timezone.utc) - last_dt > timedelta(hours=ttl)


def _ttl_hours(url: str) -> int:
    """CACHE_TTL_EMPTY ± 12 h, fixed per URL.

    With a single TTL, races scraped by the same run all expire on the same
    day: after a fresh run (5 Nov 2026, 3033 races), the run 48 h later had
    3406 races to scrape and could not finish. A per-URL offset spreads them
    over a day."""
    return CACHE_TTL_EMPTY - 12 + zlib.crc32(url.encode()) % 25


# --- Scraping ---

def process_manual_race(race_config: dict) -> RaceResult:
    members_raw = race_config.get("members", [])
    members = []
    for m in members_raw:
        if isinstance(m, dict):
            members.append(Member(name=m.get("name", ""), bib=m.get("bib", "")))
        elif isinstance(m, str):
            members.append(Member(name=m))
    name = race_config.get("name", "Course manuelle")
    date = race_config.get("date", "")
    return RaceResult(
        id=f"manual-{name.lower().replace(' ', '-')}-{date}",
        name=name, date=date,
        location=race_config.get("location", ""),
        platform="manual", members=members,
        member_count=len(members),
        last_scraped=datetime.now(timezone.utc).isoformat(),
    )


def scrape_race(rc: dict, patterns: list[str], known_members: list[str]) -> dict | None:
    """Scrape a single race. Returns data dict or None.

    A scraper exception (ScrapeError or a bug) propagates: the caller must
    tell "unreadable" from "no club member" (see the scraping loop)."""
    platform = rc.get("platform", "")

    if platform == "manual":
        race = process_manual_race(rc)
    elif platform in SCRAPERS:
        cls = SCRAPERS[platform]
        scraper = cls(patterns, known_members=known_members)
        race = scraper.scrape(rc)
    else:
        return None

    if race:
        data = asdict(race)
        # Forward structured metadata from discovery (e.g. race_type from
        # chronometrage.com tourism_category) so _enrich_race can use it.
        if rc.get("race_type") and not data.get("race_type"):
            data["race_type"] = rc["race_type"]
        if rc.get("distances"):
            data.setdefault("distances", [])
            existing = set(data["distances"])
            for d in rc["distances"]:
                if d not in existing:
                    data["distances"].append(d)
                    existing.add(d)
        return data
    return None


def _elapsed(start: float) -> str:
    """Format elapsed time since start."""
    import time
    secs = time.time() - start
    if secs < 60:
        return f"{secs:.0f}s"
    return f"{int(secs // 60)}m{int(secs % 60):02d}s"


def _warn(title: str, message: str, items: list[str], run_warnings: list[str]) -> None:
    """Log a run warning, surface it in the CI summary, and keep its items
    (one per platform / race) for the end-of-run ntfy diff."""
    print(f"  ⚠️  {message}")
    if os.environ.get("GITHUB_ACTIONS"):
        # A line buried in 4000 lines of log is exactly what nobody read while
        # Protiming was dead — put it in the run summary.
        print(f"::warning title={title}::{message}")
    run_warnings.extend(f"{title} : {item}" for item in items)


def _notify_warning_changes(run_warnings: list[str]) -> None:
    """Ping ntfy (ALERT_URL) when this run's warnings differ from the last
    run's: new ones and resolved ones. Same topic as the notify container.

    The previous set is read from the full data/races.json (key "warnings"),
    already cached in CI: adding a new path to actions/cache would change the
    cache version and drop the cached races_archive.json — every past race.
    Call BEFORE save_data() overwrites the file."""
    try:
        previous = set(json.loads(DATA_PATH.read_text(encoding="utf-8")).get("warnings", []))
    except (OSError, ValueError):
        previous = set()
    current = set(run_warnings)
    new, resolved = sorted(current - previous), sorted(previous - current)
    url = os.environ.get("ALERT_URL", "")
    if not url or not (new or resolved):
        return
    lines = [f"⚠️ {w}" for w in new] + [f"✅ résolu — {w}" for w in resolved]
    try:
        requests.post(
            url,
            data="\n".join(lines).encode("utf-8"),
            headers={"Title": "RunEvent86 scrape", "Tags": "warning" if new else "white_check_mark"},
            timeout=10,
        )
    except requests.RequestException as e:
        print(f"  (alerte ntfy non délivrée : {e})")


SITE_URL = "https://juulieen.github.io/ou-court-le-club/"


def _notify_found_locations() -> None:
    """Ping ntfy (ALERT_URL) with the towns found by web search this run:
    each one is a guess to check, and the club view's « lieu faux » button
    corrects it in one click (link opens the race)."""
    url = os.environ.get("ALERT_URL", "")
    if not url or not found_this_run:
        return
    lines = [f"📍 {name} → {town}\n{SITE_URL}#race/{rid}" for rid, name, town in found_this_run]
    try:
        requests.post(
            url,
            data="\n".join(lines).encode("utf-8"),
            headers={"Title": "Lieux trouvés automatiquement : à vérifier", "Tags": "round_pushpin"},
            timeout=10,
        )
    except requests.RequestException as e:
        print(f"  (alerte ntfy non délivrée : {e})")


def run():
    import time
    run_start = time.time()
    run_warnings: list[str] = []

    config = load_config()
    club = config.get("club", {})
    patterns = club.get("patterns", [])
    known_members = club.get("known_members") or []
    races_config = list(config.get("races") or [])
    scrape_cache = load_scrape_cache()

    print(f"{'='*60}")
    print(f"  RunEvent86 — Scraper Pipeline")
    print(f"  {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"  {len(patterns)} club patterns, {len(known_members)} known members")
    print(f"{'='*60}")

    known_members, helloasso_added, helloasso_read, helloasso_error = (
        _helloasso_known_members(known_members)
    )
    if helloasso_read is not None:
        line = f"  HelloAsso : {helloasso_read} adhérent(s) de la saison"
        if helloasso_added:
            line += f", +{helloasso_added} ajouté(s)"
        print(line)
    if helloasso_error:
        _warn(
            "Adhérents HelloAsso",
            "adhérents de la saison non lus — liste de config.yml seule",
            [helloasso_error],
            run_warnings,
        )

    # --- Auto-discovery (all platforms, national) ---
    discoveries = [
        ("Klikego", klikego_discover),
        ("Protiming", protiming_discover),
        ("OnSinscrit", onsinscrit_discover),
        ("Njuko", njuko_discover),
        ("UTMB (Njuko)", utmb_discover),
        ("Chronometrage.com", chronometrage_discover),
        ("Chrono-Start", chronostart_discover),
        ("3wsport", threewsport_discover),
        ("Espace-Competition", espacecomp_discover),
        ("Sportips", sportips_discover),
        ("TimePulse", timepulse_discover),
        ("Endurance Chrono", endurancechrono_discover),
        ("Listino", listino_discover),
        ("IPITOS", ipitos_discover),
        ("RunChrono (local 86)", runchrono_discover),
        ("SportsnConnect", sportsnconnect_discover),
        ("Adeorun", adeorun_discover),
    ]

    discovered = []
    print(f"\n{'─'*60}")
    print(f"  PHASE 1/4 — Decouverte ({len(discoveries)} plateformes)")
    print(f"{'─'*60}")
    discovery_start = time.time()
    silent = []
    for i, (label, discover_fn) in enumerate(discoveries, 1):
        print(f"  [{i:2d}/{len(discoveries)}] {label:25s}", end="", flush=True)
        try:
            found = discover_fn()
            discovered.extend(found)
            print(f" -> {len(found):5d} courses ({_elapsed(discovery_start)})")
        except Exception as e:
            found = []
            print(f" -> ERREUR: {e}")
        if not found:
            silent.append(label)
    print(f"  Total: {len(discovered)} courses decouvertes ({_elapsed(discovery_start)})")
    if silent:
        # A redesigned platform returns HTTP 200 with no matching selector, so
        # discovery yields 0 without raising and the run stays green. Protiming
        # went unnoticed that way for days — say it out loud instead.
        _warn(
            "Découverte muette",
            f"{len(silent)} plateforme(s) sans aucune course, "
            f"scraper à vérifier: {', '.join(silent)}",
            silent,
            run_warnings,
        )
    for platform, items in sorted(pop_failures().items()):
        # Pages a discovery skipped after retries: the platform is not silent,
        # but the races behind them are missing from this run.
        _warn(
            "Découverte incomplète",
            f"{platform}: {len(items)} page(s) illisible(s) pendant la découverte "
            f"(ex. {items[0]})",
            [platform],
            run_warnings,
        )

    # Merge: config takes priority, then discovered (deduplicated by URL)
    config_urls = {rc.get("url", "").rstrip("/") for rc in races_config}
    for disc in discovered:
        disc_url = disc.get("url", "").rstrip("/")
        if disc_url and disc_url not in config_urls:
            races_config.append(disc)
            config_urls.add(disc_url)

    # --- Split: cached vs to-scrape ---
    to_scrape = []
    cached_results = []
    for rc in races_config:
        url = rc.get("url", "")
        # No URL = manual race (built from config, no network): never cached,
        # otherwise every manual race shares the same "" entry.
        if not url or should_scrape(url, scrape_cache):
            to_scrape.append(rc)
        else:
            entry = scrape_cache.get(url, {})
            if entry.get("member_count", 0) > 0 and entry.get("data"):
                data = entry["data"]
                # Forward structured metadata from discovery (e.g. race_type)
                if rc.get("race_type") and not data.get("race_type"):
                    data["race_type"] = rc["race_type"]
                # Discovery is the source of truth for the location on every
                # platform that provides one, so a fresh run repairs entries
                # cached by a buggy parser instead of waiting out their TTL.
                # Platforms whose scraper derives a better location (IPITOS
                # reads the town from the .clax) return "" here and are left
                # alone.
                if rc.get("location") and rc["location"] != data.get("location"):
                    data["location"] = rc["location"]
                cached_results.append(data)

    total = len(races_config)
    cached = total - len(to_scrape)
    print(f"\n{'─'*60}")
    print(f"  PHASE 2/4 — Scraping ({len(to_scrape)} courses, {cached} en cache)")
    print(f"{'─'*60}")
    scrape_start = time.time()
    budget_s = max(5 * 60, min(SCRAPE_BUDGET_S, RUN_BUDGET_S - (scrape_start - run_start)))

    # --- Scrape concurrently ---
    results: list[dict] = list(cached_results)
    found_count = len(cached_results)

    # Bounded by budget_s: a misbehaving site must never hang the run.
    # We don't use the context manager (its __exit__ would block on stragglers);
    # on budget overrun we abandon unfinished tasks and continue to save.
    executor = ThreadPoolExecutor(max_workers=MAX_WORKERS)
    future_to_rc = {
        executor.submit(scrape_race, rc, patterns, known_members): rc
        for rc in to_scrape
    }
    done = 0
    attempts: dict[str, int] = {}
    failures: dict[str, list[str]] = {}
    kept = 0
    try:
        for future in as_completed(future_to_rc, timeout=budget_s):
            done += 1
            rc = future_to_rc[future]
            platform = rc.get("platform", "")
            name = rc.get("name", "?")
            url = rc.get("url", "")
            attempts[platform] = attempts.get(platform, 0) + 1

            try:
                data = future.result()
            except Exception as e:
                # Unreadable is not empty: writing "0 member" over a race with
                # members would drop it off the map for two days
                # (CACHE_TTL_EMPTY) without a word. Keep its last good entry
                # untouched, so it stays on the map and is tried again next
                # run. A race that had no member is cached as before: retrying
                # hundreds of them every run would eat the scrape budget.
                failures.setdefault(platform, []).append(f"{name[:45]} ({e})"[:160])
                previous = scrape_cache.get(url, {})
                if previous.get("member_count", 0) > 0 and previous.get("data"):
                    results.append(previous["data"])
                    found_count += 1
                    kept += 1
                    print(f"  ✗ [{platform}] {name[:45]} -> illisible, "
                          f"{previous['member_count']} membre(s) du dernier scrape gardé(s)")
                    continue
                data = None

            member_count = data.get("member_count", 0) if data else 0
            # Store data without lat/lng — geocoding is done separately
            # and coords must come from the (correctable) geocache, not
            # from a stale scrape cache entry.
            cache_data = None
            if data and member_count > 0:
                cache_data = {k: v for k, v in data.items() if k not in ("lat", "lng")}
            if url:  # manual races (no URL) are never cached
                scrape_cache[url] = {
                    "last_scraped": datetime.now(timezone.utc).isoformat(),
                    "member_count": member_count,
                    "data": cache_data,
                }

            if data and member_count > 0:
                results.append(data)
                found_count += 1
                print(f"  ✓ [{platform}] {name[:45]} -> {member_count} membre(s) !")

            if done % 200 == 0:
                pct = done * 100 // len(to_scrape) if to_scrape else 100
                print(f"  ... {done}/{len(to_scrape)} ({pct}%) — {found_count} avec membres ({_elapsed(scrape_start)})")
    except FuturesTimeoutError:
        unfinished = sum(1 for f in future_to_rc if not f.done())
        print(
            f"  ⚠️ Budget scraping ({budget_s // 60:.0f} min) dépassé — "
            f"{unfinished} course(s) abandonnée(s), on continue avec {found_count} trouvée(s)"
        )
    finally:
        # Don't wait on stragglers; pending (not-yet-started) tasks are cancelled.
        executor.shutdown(wait=False, cancel_futures=True)

    print(f"  ... {done}/{len(to_scrape)} traitées — {found_count} avec membres ({_elapsed(scrape_start)})")
    save_scrape_cache(scrape_cache)
    if failures:
        summary = ", ".join(
            f"{p} {len(f)}/{attempts[p]}" for p, f in sorted(failures.items())
        )
        examples = "; ".join(f[0] for _, f in sorted(failures.items()))
        _warn(
            "Scrape en échec",
            f"pages illisibles: {summary} — {kept} course(s) gardée(s) du "
            f"dernier scrape. Ex.: {examples}",
            sorted(failures),
            run_warnings,
        )

    # --- Geocode ---
    print(f"\n{'─'*60}")
    print(f"  PHASE 3/4 — Geocoding ({len(results)} courses avec membres)")
    print(f"{'─'*60}")
    geo_start = time.time()
    geo_count = 0
    for race in results:
        if geocode_race(race, verbose=True):
            geo_count += 1

    no_coords = sum(1 for r in results if r.get("lat") is None)
    print(f"  {geo_count} geocodes, {no_coords} sans coordonnees ({_elapsed(geo_start)})")
    # No point is better than a wrong one: these stay off the map until their
    # town is known (njuko._EVENT_LOCATIONS, or OVERRIDES in geocoder.py).
    unplaced = sorted(
        f"{r.get('name', '?')} ({r.get('platform', '?')}, "
        f"{(r.get('location') or '').strip() or 'sans lieu'})"
        for r in results
        if r.get("lat") is None
    )
    if unplaced:
        _warn(
            "Courses non placées",
            f"{len(unplaced)} course(s) avec membres absentes de la carte, "
            f"lieu inconnu ou introuvable: {', '.join(unplaced)}",
            unplaced,
            run_warnings,
        )

    # --- Save ---
    print(f"\n{'─'*60}")
    print(f"  PHASE 4/4 — Sauvegarde & enrichissement")
    print(f"{'─'*60}")
    # Enrich fresh races before archiving so the archive stores complete data
    for race in results:
        _enrich_race(race, known_members)

    # Merge into the persistent archive: past races stay on the map, and we get
    # the list of races detected for the first time (for WhatsApp notifications).
    fresh_count = len(results)
    all_races, new_races = merge_archive(results)
    archived_count = len(all_races) - fresh_count
    print(
        f"  Archive: {fresh_count} course(s) ce run, "
        f"{archived_count} archivée(s) conservée(s), {len(new_races)} nouvelle(s)"
    )

    display_optin = club.get("display_optin", [])
    _notify_warning_changes(run_warnings)
    _notify_found_locations()
    output = {
        "last_updated": datetime.now(timezone.utc).isoformat(),
        "races": all_races,
        # Full file only (never published): baseline for the next run's diff.
        "warnings": sorted(set(run_warnings)),
    }
    save_data(output, known_members=known_members, display_optin=display_optin)

    # --- Summary ---
    from collections import Counter
    plat_counts = Counter(r.get("platform", "?") for r in results)
    type_counts = Counter(r.get("race_type", "?") for r in results)
    total_members = sum(r.get("member_count", 0) for r in results)

    print(f"\n{'='*60}")
    print(f"  TERMINE — {_elapsed(run_start)}")
    print(f"{'='*60}")
    print(f"  Courses decouvertes:  {total}")
    print(f"  Courses avec membres: {len(results)}")
    print(f"  Inscriptions club:    {total_members}")
    print(f"  Sans coordonnees:     {no_coords}")
    print(f"\n  Par plateforme:")
    for p, c in plat_counts.most_common():
        print(f"    {p:20s} {c:3d} courses")
    print(f"\n  Par type:")
    for t, c in type_counts.most_common():
        print(f"    {t:10s} {c:3d}")
    print(f"{'='*60}")


if __name__ == "__main__":
    run()

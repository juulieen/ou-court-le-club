"""Scraper for Sports'N Connect (sportsnconnect.com).

The site is a Next.js app; its data comes from a public JSON API
(https://api.sportsnconnect.com/api), no auth needed.

- Discovery: POST /editions/search?itemsPerPage=100&page=N with a
  {"startDate": "{today}T00:00:00.000Z"} body (~195 upcoming editions, 100 per
  page), then the SPORT_RUNNING ones. Reading only the SSR page returned the
  first 10 editions — 95 % of the platform was invisible (Dec 2026).
- Participants: GET /editions/{uuid}/public-participants-list?page=N&itemsPerPage=100
  (hydra pagination). The SSR page no longer embeds `participants` at all.
  Each participant carries `firstName`, `lastName`, `club` (public again) and
  `trial` — so both club-field and name matching work.
- The event page's `pageProps.editionUuid` gives the API uuid from the public
  uuidV3 URL, which keeps existing race ids and cache entries stable.
"""

import json
import re
import unicodedata
from datetime import date, datetime, timezone

import requests
from bs4 import BeautifulSoup

from .base import (
    BaseScraper,
    Member,
    RaceResult,
    ScrapeError,
    matches_club,
    matches_known_member,
)

DISCOVERY_URL = "https://new.sportsnconnect.com/fr/client/events"
EVENT_BASE = "https://new.sportsnconnect.com/fr/client/events"
API_BASE = "https://api.sportsnconnect.com/api"
RUNNING_SPORT = "SPORT_RUNNING"
PAGE_SIZE = 100
MAX_PAGES = 30  # 195 editions today; a guard against a runaway loop
# Past this many participants, bulk download is impolite (Salon-de-Provence:
# 5571) — switch to one name search per known member.
BIG_EVENT_THRESHOLD = 1500

# Editions that are not races (gift cards, memberships) but are tagged running.
_JUNK_NAME = re.compile(r"\b(carte cadeau|adh[ée]sion|abonnement)\b", re.IGNORECASE)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "fr-FR,fr;q=0.9",
}
_API_HEADERS = {
    **_HEADERS,
    "Origin": "https://new.sportsnconnect.com",
    "Referer": "https://new.sportsnconnect.com/",
    "Content-Type": "application/json",
}


def _slugify(text: str) -> str:
    """Convert a title to a URL-safe slug (lowercase, accents stripped)."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-")


def _fetch_next_data(url: str, timeout: int = 30) -> dict | None:
    """Fetch a Next.js page and extract its embedded __NEXT_DATA__ JSON."""
    try:
        resp = requests.get(url, headers=_HEADERS, timeout=timeout)
        resp.raise_for_status()
    except requests.RequestException:
        return None

    soup = BeautifulSoup(resp.text, "html.parser")
    script = soup.select_one("script#__NEXT_DATA__")
    if not script:
        return None
    try:
        return json.loads(script.string)
    except (json.JSONDecodeError, TypeError):
        return None


def _api_search(page: int, start: str) -> dict:
    resp = requests.post(
        f"{API_BASE}/editions/search",
        headers=_API_HEADERS,
        params={"itemsPerPage": PAGE_SIZE, "page": page},
        json={"startDate": f"{start}T00:00:00.000Z"},
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()


def discover_races() -> list[dict]:
    """Return upcoming running events on Sports'N Connect."""
    today = date.today().isoformat()
    races: list[dict] = []
    page = 1
    while page <= MAX_PAGES:
        try:
            body = _api_search(page, today)
        except requests.RequestException as exc:
            print(f"  [sportsnconnect] Recherche page {page} illisible: {exc}")
            break
        items = body.get("hydra:member") or body.get("member") or []
        total = body.get("hydra:totalItems") or body.get("totalItems") or 0
        if not items:
            break

        for edition in items:
            if RUNNING_SPORT not in (edition.get("sports") or []):
                continue
            content = edition.get("editionContent") or {}
            start = (content.get("startDate") or content.get("startsAt") or "")[:10]
            if not start or start < today:
                continue
            name = (edition.get("name") or "").strip()
            if not name or _JUNK_NAME.search(name):
                continue
            uuid = edition.get("uuidV3") or edition.get("uuid")
            if not uuid:
                continue
            slug = edition.get("slug") or _slugify(name)
            loc = edition.get("editionLocalization") or {}
            city = (loc.get("city") or "").strip()
            dept = (loc.get("department") or "").strip()
            location = f"{city}, {dept}" if city and dept else city or dept

            races.append({
                "platform": "sportsnconnect",
                "url": f"{EVENT_BASE}/{uuid}-{slug}",
                "name": name,
                "date": start,
                "location": location,
            })

        if page * PAGE_SIZE >= total:
            break
        page += 1

    print(f"  [sportsnconnect] {len(races)} course(s) decouverte(s)")
    return races


class SportsnConnectScraper(BaseScraper):
    """Scrape participants from the Sports'N Connect public API."""

    def scrape(self, race_config: dict) -> RaceResult | None:
        url = race_config.get("url", "")
        name = race_config.get("name", "Course inconnue")
        date = race_config.get("date", "")
        location = race_config.get("location", "")

        # The public page carries the API uuid (`ed_…`) next to the uuidV3 used
        # in its URL. Without a readable page there is nothing to scrape.
        data = _fetch_next_data(url, timeout=60)
        if not data:
            raise ScrapeError(f"Page d'épreuve illisible: {url}")
        page_props = (data.get("props") or {}).get("pageProps") or {}
        edition = page_props.get("initialEdition") or {}
        edition_uuid = page_props.get("editionUuid") or edition.get("uuid")
        if not edition_uuid:
            raise ScrapeError(f"Épreuve sans identifiant API: {url}")

        participants, hidden = self._participants(edition_uuid)
        if hidden:
            print(f"  [sportsnconnect] Liste des inscrits masquée ({name[:40]})")

        members = []
        seen: set[str] = set()
        for p in participants:
            found = self._match(p)
            if found and found.name not in seen:
                seen.add(found.name)
                members.append(found)

        return RaceResult(
            id=f"sportsnconnect-{self._slug_from_url(url) or edition_uuid}",
            name=name,
            date=date,
            location=location,
            platform="sportsnconnect",
            url=url,
            members=members,
            member_count=len(members),
            last_scraped=datetime.now(timezone.utc).isoformat(),
        )

    # --- helpers ---

    @staticmethod
    def _slug_from_url(url: str) -> str:
        match = re.search(r"/events/([^/?]+)", url)
        return match.group(1).split("-")[0] if match else ""

    def _list_url(self, edition_uuid: str) -> str:
        return f"{API_BASE}/editions/{edition_uuid}/public-participants-list"

    def _participants(self, edition_uuid: str) -> tuple[list[dict], bool]:
        """All public participants, or a per-name search on huge events.

        Returns (participants, hidden) where `hidden` means the organiser set
        the list private (the API answers no name for anyone).
        """
        url = self._list_url(edition_uuid)
        try:
            first = self._get(url, {"page": 1, "itemsPerPage": PAGE_SIZE})
        except requests.HTTPError as exc:
            # An organiser who hid the list gets 403 with an explicit body
            # (« The participant list is not public. »), for everyone — not a
            # broken page. Anything else is a real failure and must be retried.
            if self._is_private_list(exc):
                return [], True
            raise
        total = first.get("hydra:totalItems") or 0
        items = first.get("hydra:member") or []
        if total and not items:
            # Catalogue answered but no name: private list (anonymised).
            return [], True
        if total > BIG_EVENT_THRESHOLD:
            return self._search_by_names(url), False

        out = list(items)
        page = 2
        while len(out) < total and page <= MAX_PAGES:
            body = self._get(url, {"page": page, "itemsPerPage": PAGE_SIZE})
            more = body.get("hydra:member") or []
            if not more:
                break
            out.extend(more)
            page += 1
        return out, False

    def _search_by_names(self, url: str) -> list[dict]:
        """One search per known member's last name (large events)."""
        out: list[dict] = []
        for full_name in self.known_members or []:
            parts = full_name.strip().split()
            if not parts:
                continue
            last_name = parts[0] if parts[0].isupper() else parts[-1]
            try:
                body = self._get(url, {"page": 1, "itemsPerPage": PAGE_SIZE, "search": last_name})
            except requests.HTTPError as exc:
                if self._is_private_list(exc):
                    return []
                continue
            except (requests.RequestException, ValueError):
                continue
            out.extend(body.get("hydra:member") or [])
        return out

    @staticmethod
    def _is_private_list(exc: requests.HTTPError) -> bool:
        """True when the 403 is the organiser hiding the list (« not public »)."""
        response = exc.response
        if response is None or response.status_code != 403:
            return False
        return "not public" in (response.text or "")

    @staticmethod
    def _get(url: str, params: dict) -> dict:
        resp = requests.get(url, headers=_API_HEADERS, params=params, timeout=30)
        resp.raise_for_status()
        return resp.json()

    def _match(self, participant: dict) -> Member | None:
        if participant.get("anonymizedOnPublicLists"):
            return None
        firstname = (participant.get("firstName") or "").strip()
        lastname = (participant.get("lastName") or "").strip()
        full_name = f"{firstname} {lastname}".strip()
        if not full_name:
            return None
        club = (participant.get("club") or "").strip()

        is_club = bool(club) and matches_club(club, self.patterns)
        is_name = matches_known_member(full_name, self.known_members)
        if not is_club and not is_name:
            return None

        trial = (participant.get("trial") or {}).get("name") or ""
        return Member(name=full_name, bib=trial, by_name=not is_club)

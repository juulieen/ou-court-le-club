# RunEvent86

Interactive map showing races where "Run Event 86" club members are registered across France. The frontend is a static MapLibre GL map built with Astro 7 and TypeScript, hosted via GitHub Pages. Data is produced by a Python scraper pipeline that discovers races on 19 registration platforms (including 4 Njuko white-labels), checks each for club members via dual matching (club name + known member names), geocodes results, and outputs a GDPR-compliant JSON file containing first names only for opted-in members.

## Architecture

```
config.yml              -- club patterns (4 regex), known members (35), map settings, display_optin
scrapers/
  __init__.py
  main.py               -- orchestrator: discover -> scrape -> geocode -> JSON
  base.py               -- BaseScraper ABC, Member/RaceResult dataclasses,
                           matches_club(), matches_known_member(), normalize_text()
  geocoder.py            -- strict geocoding: location -> existing commune (BAN),
                           Nominatim for hamlets/abroad, cache data/geocache.json
  locate.py              -- town of races without location (Njuko): Exa search +
                           free OpenRouter model, cache data/lieux_auto.json
  klikego.py             -- Klikego platform scraper
  njuko.py               -- Njuko platform scraper
  onsinscrit.py          -- OnSinscrit platform scraper
  protiming.py           -- Protiming platform scraper
  chronometrage.py       -- Chronometrage.com platform scraper
  chronostart.py         -- Chrono-Start platform scraper
  threewsport.py         -- 3wsport platform scraper
  espacecompetition.py   -- Espace-Competition platform scraper
  sportips.py            -- Sportips platform scraper
  timepulse.py           -- TimePulse platform scraper
  endurancechrono.py     -- Endurance Chrono platform scraper
  listino.py             -- Listino platform scraper
  runchrono.py           -- RunChrono discovery-only module (produces onsinscrit entries)
  ipitos.py              -- IPITOS platform scraper (live.ipitos.com, .clax XML)
  helloasso.py           -- HelloAsso discovery-only (participants are private;
                           the members' roster itself comes from the association's
                           API, see Dual Matching)
  notify.py              -- monthly WhatsApp recap via Beeper Desktop API (Docker cron on the
                           home server, deploy/notify/)
  anniversaires.py       -- members' birthdays → message in the board's WhatsApp group;
                           list synced from HelloAsso memberships (API), kept in the
                           container volume only (never in the repo)
data/
  races.json             -- final private output JSON (full member names)
  scrape_cache.json      -- per-URL scrape cache with TTL
  geocache.json          -- persistent geocoding cache
  lieux_auto.json        -- towns found by web search, per event (locate.py)
  njuko_slugs.json       -- persistent Njuko slug cache
  chronostart_seen.json  -- Chrono-Start event pages without listing (not reopened daily)
docs/
  data/races.json        -- intermediate public version with first names only (gitignored)
frontend/                -- Astro static frontend project
  package.json           -- Astro build & runtime config
  src/
    layouts/Base.astro   -- main site shell layout
    pages/index.astro    -- landing page structure & legal modals
    scripts/app.ts       # core TypeScript client logic (MapLibre GL, filters, bottom sheet)
    scripts/mapfx.ts     # map effects: globe intro, club→race arcs, reveal cascade,
                         #   season-film layers (feature-state)
    scripts/markers.ts   # canvas-drawn race icons (trail/route/autre) and cluster icons
    scripts/basemap.ts   # basemap: juulieen style + Protomaps tiles from map.juulieen.fr,
                         #   pmtiles protocol, landing-view prefetch kept in memory
    scripts/season.ts    # « Rejouer la saison » film (Sept → Aug seasons)
    scripts/tour.ts      # « Découvrir la carte » guided tour
    styles/global.css    # vanilla CSS stylesheet for all screen modes
```

## Scraper Platforms

Each platform module exports a `discover_races()` function and a `*Scraper(BaseScraper)` class. Discovery finds all upcoming events nationally; the scraper then checks each event's registration list for club members using dual matching.

The `SCRAPERS` dict in `main.py` maps platform names to scraper classes (15 active scrapers). RunChrono is discovery-only (produces `onsinscrit` platform entries). Njuko also handles 4 white-label platforms (UTMB, Sporkrono, Sports107, timeto.com) via the same API.

| Platform | File | Discovery method | Scraping method | Notes |
|---|---|---|---|---|
| **Klikego** | `klikego.py` | Per-department iteration: `GET /v8/evenements/search.jsp?geo={dept}&sport=running` over all depts (01–95, 97, 98) | v8: `GET /inscrits/{slug}/{ref}?heat={heatId}&city={club}` — **iterate every heat** (distance, from `el-select[name=heat]`), server-side club filter per heat, 0-indexed pagination. Falls back to v6 POST `findInInscrits.jsp` | Discovery reads the town from **leaf `div`s only**: `select("div")` yields parents first and a badged card (« Dernière minute », « Annulé ») concatenates badge + date + event name + town into a string that matches the `City, Department (XX)` pattern just as well. Name-based server search is broken (500), so **club-field matching only** (name-only members with empty club are missed — downloading all registrants of ~436 events blows the scrape budget). Unfiltered discovery caps at ~120 nearest events & ignores `page` → iterate `geo` per dept (~436 events). A v8 event page renders only its FIRST heat unless `heat` is passed |
| **Njuko** | `njuko.py` | Persistent slug cache (`njuko_slugs.json`) seeded from **Common Crawl CDX index** (every run, free, no key) + Wayback CDX fallback + `_SEED_SLUGS`; validates each slug via API, except those in `dead` (rejected recently, see Cache Files) | REST API: `/edition/url/{slug}` then **`POST /registrations/{id}`** (paginated, `criteria:null` for bulk; some editions reject bulk with **403 "Criteria are required"** → per-name search fallback). **Club field removed from public API → name-matching only** (`known_members`). Large events (> `BIG_EVENT_THRESHOLD`) use per-name search instead of bulk | Also handles 4 white-labels: UTMB (`register-utmb.world`), Sporkrono (`sporkrono-inscriptions.fr`), Sports107 (`sports107.com`), timeto (`timeto.com`). Old GET `/_search/{}` endpoint is now **410 Gone** |
| **OnSinscrit** | `onsinscrit.py` | National directory at `search.onsinscrit.com/evenements.php?p={page}`; extracts subdomain slug from flyer image filename (includes year) | HTML table at `{slug}.onsinscrit.com/listeinscrits.php?tous=1&dossards=1` | Also receives entries from RunChrono discovery. Event name from `h5.event-title`, URL slug from `/images/affiches/{slug}.jpg` — **the copy suffix is stripped** (`…-v1620377354.jpg` → `corrida-des-tanneurs-2026`) |
| **Protiming** | `protiming.py` | `/events?page={N}` — 14 cards/page, links `/events/{id}-{slug}`; stop when a page yields no new event. Card fields read **by shape** (see below) | `/events/{id}-{slug}/runners` — server-rendered table, 50 rows/page, columns located **by header** (Épreuve, Nom/Prénom, Catégorie, Club, D. médical…) | Server-side `?club=` filter (case-insensitive **substring**: `rtv` matches `RTV28`) means members are found without downloading full lists, and **without being in `known_members`**. Search terms are derived from `club.patterns`, keeping only the shortest of each substring family (2 requests). `?q=` searches by name/bib (unused: 35 members × 242 events blows the budget). Cards show date ranges (`12–13 septembre 2026`) → keep the first day. Behind Cloudflare since Nov 2026 (403 to the default `python-requests` User-Agent from GitHub Actions): every request goes through a shared `requests.Session` with one fixed, recent Chrome User-Agent (`_get()`) |
| **Chronometrage** | `chronometrage.py` | Paginated `/events` page, data in `__NEXT_DATA__` JSON | `__NEXT_DATA__` on `/eventSubscription/{slug}`, club in `observations.infoPersonne.club` | Next.js app; all data embedded in page JSON |
| **Chrono-Start** | `chronostart.py` | WP REST API `/wp-json/wp/v2/mec-events` (~630 events), then each event page for its `/listing/c/{id}` (~30 have one). A page without a listing is not reopened for 5–7 days (`data/chronostart_seen.json`, own CI cache `chronostart-seen-*`); 2 threads (`DISCOVERY_WORKERS`: past ~3 the site answers 503) | HTML table `#table_listing`; the Club column moves (Dossard, Justificatif optional), found by header; relay courses have « Equipe » instead | Cloudflare-protected: shared session with a fixed Chrome User-Agent (`_fetch()`, 3 attempts). An unreadable page raises `ScrapeError`; the only legit empty pages are « Ce lien n'est pas valide » and « Aucune Inscription n'a été effectuée » (`EMPTY_LISTING_MARKERS`) |
| **3wsport** | `threewsport.py` | `/courses#allraces` filtered by department | HTML table at `/competitor/list/{eventToken}`, Club at column index 7 | Discovery filters by department for relevance |
| **Espace-Competition** | `espacecompetition.py` | Agenda page `/index.php?module=accueil&action=agenda` | HTML table at `/index.php?module=sportif&action=inscrits&comp={id}`, paginated (100/page) | Server-side pagination; must loop through all pages |
| **Sportips** | `sportips.py` | Scrape homepage for event codes; each row `a[href*=/inscription/]` has 3 cells: date (`.content-module-date-home`, DD/MM/YYYY), name (`.bold`), « Inscription » — never take the link text | New API: `inscription.sportips.fr/api/v2/.../inscriptions/get.php?id_module={id}` with name search; old format: HTML at `sportips.fr/{CODE}/inscrits.php` | Uses `load.php` to get `id_module`, then searches by known member names via `get.php?search=` |
| **TimePulse** | `timepulse.py` | `/calendrier` page | HTML table at `/evenements/liste-epreuve/{id}/{slug}` | |
| **Endurance Chrono** | `endurancechrono.py` | Main page lists upcoming events | HTML table at `/fr/{slug}?list=part&order=club` | `order=club` URL param sorts by club for easier parsing |
| **Listino** | `listino.py` | Paginated search at `/recherche/evenement` (11 per page) | HTML table at `/slug/inscrits/{race_id}/0`, Club column | |
| **RunChrono** | `runchrono.py` | Local (dept 86) calendar at `runchrono.fr/inscription.php`; extracts OnSinscrit links from event divs | Discovery only -- produces `onsinscrit` platform entries that are scraped by `OnSinscritScraper` | No scraper class; only `discover_races()` function |
| **IPITOS** | `ipitos.py` | Index page at `live.ipitos.com/` lists events with names in `div.name` and dates in `div.date` | Wiclax `.clax` XML files extracted from iframe `?f=` param; `<E>` elements with `n`(name), `c`(club), `p`(parcours), `d`(dossard) | Uses `live.ipitos.com` (no WAF); requires browser User-Agent header; `www.ipitos.com` is blocked by Sucuri. The root `<Epreuve>` element is the authoritative source of event metadata (see below) |
| **HelloAsso** | `helloasso.py` | Directory search via website (no auth needed) | N/A -- participants are private by design | `discover_races()` exists but returns `platform: manual`; members must be added manually in `config.yml` |
| **SportsnConnect** | `sportsnconnect.py` | JSON API `POST api.sportsnconnect.com/api/editions/search?itemsPerPage=100&page={N}` with `{"startDate": "<today>T00:00:00.000Z"}` (~195 upcoming editions), keeping `sports: ["SPORT_RUNNING"]` — gift cards and memberships dropped by name | `GET api.sportsnconnect.com/api/editions/{uuid}/public-participants-list?page={N}&itemsPerPage=100` (hydra pagination): `firstName`, `lastName`, `club` (public again), `trial.name` | No auth. The event page (SSR `__NEXT_DATA__.props.pageProps.editionUuid`) still gives the API uuid from its public `uuidV3` URL, so race ids stay stable. Events over 1500 participants are not bulk-downloaded: one `search=<last name>` request per known member |
| **Adeorun** | `adeorun.py` | `calendrier.adeorun.com/api/public/calendar2?page={N}` (20/page, upcoming only); filter `tags[].title` ∈ running set; `zip_city` = "VILLE (DEPT)" | Get `eventId` from `{sub}.adeorun.com/participants` `__NEXT_DATA__`, then `{sub}.adeorun.com/api/public/participants2?eventId={id}&page={N}&limit=20`; `name` + `team` (public club field) | No auth, no WAF. **Full dual matching** (club field `team` + name). `pCount` unreliable (use `total_hits`); `limit` hard-capped at 20; big events (> 800) use per-name search. Strong dept 86 coverage (Vienne/Deux-Sèvres/Charente) |

## Dual Matching

Club member detection uses two complementary strategies:

1. **Club matching** -- Regex patterns from `config.yml` (`club.patterns`, currently 4 patterns) are tested against the club field in each registration list. The function `matches_club()` in `base.py` normalizes accents and does case-insensitive regex matching. This catches anyone who registered under a variant of "Run Event 86".

2. **Name matching** -- A list of known member names from `config.yml` (`club.known_members`, currently 35 members) is checked against participant names. The function `matches_known_member()` in `base.py` does order-independent, accent-insensitive matching (e.g., "Jean Dupont" matches "DUPONT Jean"). This catches members who left the club field empty or filled it incorrectly.

Before scraping, `_helloasso_known_members()` (`main.py`) adds the season's HelloAsso memberships to that list: the club's organisation is the authoritative roster, refreshed every run through the API used by the birthday sync (`HELLOASSO_CLIENT_ID` / `_CLIENT_SECRET` as repository secrets, `_ORG` as a repository variable, wired into the « Run scrapers » step; token in `/tmp`). The season starts on 1 July (until 1 November, the previous one still counts for late renewals), so a membership paid earlier is not read — that is what the config base is for. Additions only — someone missing from HelloAsso (cash payment, late renewal) stays listed — and names already listed under another spelling (hyphens included) are not duplicated. A new member is therefore matched from the next run on, without touching `config.yml` or the `CONFIG_YML` secret. Nothing is logged name-wise (repo and CI logs are public); without the keys, or when the API fails, the config list is used alone and the run is warned.

Both strategies run on every platform. The `BaseScraper.find_club_members()` method handles club matching. Some platforms (Klikego, Protiming) use name matching as a fallback after club search yields 0 results; others check both simultaneously.

Members who neither fill the club field correctly NOR appear in the `known_members` list are invisible to the system.

Every match site sets `Member.by_name = not is_club` (Njuko: always `True`). It reaches only the private feed (`races_private.json` → `by_name: [names]`), where the club view marks those names « (?) » as possible homonyms — never filtered automatically, and never in the public JSON. The club view's « ✕ pas un membre » button posts to `notify.py serve` (see `deploy/notify/README.md`): exclusions are stored with full names on the tailnet only and republished on `run.juulieen.fr/exclusions.json` with the public display name (`public_names` in `races_private.json`) or `null` — never a full name. The club view's « lieu faux ? » (same service, `POST /api/lieux`) stores `run.juulieen.fr/lieux.json` (`{races: {id: {name, location, lat, lng}}}`, no member name), applied by the map on load and by `geocode_race()` every run (`_location_fix`: by race id, or by event name for a race without platform location) — it beats every other source. `lieux.json` only exists once someone has submitted a correction: a 404 from `_load_location_fixes()` is the normal empty case, not an outage (a real network failure is retried once and warned).

## Config File Format (`config.yml`)

```yaml
club:
  patterns:            # Regex patterns to match club name in registration lists
    - "run\\s*'?\\s*event\\s*86"
    - "runevent\\s*86"
    - "runevent"
    - "run\\s*'?\\s*event"

  known_members:       # Known member names for name-based matching
    - "NOM Prenom"
    - "DUPONT Jean"
    # ... (format: "LASTNAME Firstname")
    # Les adhésions de la saison lues sur l'API HelloAsso de l'association
    # s'ajoutent automatiquement à chaque run : inutile d'y recopier un
    # nouvel adhérent. Rien n'est jamais retiré (paiement hors HelloAsso,
    # renouvellement tardif) : gardez la base à la main.

  display_optin: []    # Members who consented to first name display (GDPR)
    # - "NOM Prenom"

races:                 # Manual race entries (optional, overrides auto-discovery)
  # All platforms use auto-discovery (national).
  # Add manual entries here for races not found automatically,
  # especially HelloAsso races (participants not accessible by scraping).
  #
  # Example:
  # - platform: manual
  #   name: "Tic Tac Trail 2026"
  #   date: "2026-05-02"
  #   location: "Smarves, Vienne"
  #   members:
  #     - name: "NOM Prenom"
  #       bib: "7.5km"

settings:
  map_center: [46.58, 0.34]   # Leaflet map default center (lat, lng)
  map_zoom: 9                   # Leaflet map default zoom
```

## Data Flow

1. **Discovery** -- Each platform's `discover_races()` is called and returns a list of `{platform, url, name, date, location}` dicts for all upcoming events found nationally. Typically ~4800 courses discovered across all platforms. Platforms that returned nothing are listed together at the end of the phase: a redesigned site answers HTTP 200 without matching any selector, so discovery yields 0 without raising and the run stays green — that is how a dead Protiming went unnoticed for days. Under GitHub Actions the same message is also emitted as a `::warning::` annotation, so it shows in the run summary instead of being buried in the log.
2. **Cache check** -- `scrape_cache.json` stores `{url: {last_scraped, member_count, data}}`. Races with no members are skipped for 36–60h (`CACHE_TTL_EMPTY` ± 12 h, fixed per URL by `_ttl_hours()`, so that races scraped by one run do not all expire the same day); races with members are re-checked every 6h (`CACHE_TTL_WITH_MEMBERS`). Races with **no URL** (manual entries) are never cached — they used to share one `""` entry, which served one manual race's data for the others and let the last one's town overwrite it — and are rebuilt from `config.yml` every run. Cached data does NOT include lat/lng (geocoding is always redone from geocache). The `location` coming from discovery **overwrites** the cached one, so a fresh run repairs entries written by a buggy parser instead of waiting out the TTL; platforms whose scraper derives a better location (IPITOS reads the town from the `.clax` header) return `""` from discovery and are left untouched.
3. **Scraping** -- Up to 6 concurrent threads (`ThreadPoolExecutor`, `MAX_WORKERS = 6`). Stops at `SCRAPE_BUDGET_S` (40 min) or `RUN_BUDGET_S` (38 min after the scraper started, discovery included), whichever comes first: unfinished races are dropped from this run and retried next time, so the cache save and the build always fit in the job's 50 min. Each scraper fetches the registration list and filters for club members using dual matching: `matches_club()` (regex on club name) and `matches_known_member()` (known member name matching).
4. **Enrichment** -- Each race is enriched with `race_type` (trail/route/autre) and `distances` extracted from bib fields and platform-specific structured data (e.g., Chronometrage `tourism_category.type`). The name is whitespace-cleaned and the location normalized to « Ville (16) » (a department code or name after a comma is folded back into parentheses; `_DEPARTMENTS` maps names to codes). `_TYPE_OVERRIDES` types a handful of events whose title hides the discipline (SaintéLyon → trail). Triathlon, VTT, gravel, cyclo… are **not running races**: `_is_non_running()` drops them from every output (the archive keeps them, so a regex mistake is reversible).
5. **Geocoding** -- `geocode_race()` recomputes every race's coordinates each run, archive included. A platform location goes through the strict geocoder (see Geocoding Gotchas). A race without one gets an `OVERRIDES` entry for its name, else a town found by `locate.py` (flagged `location_auto: true`, shown « lieu trouvé automatiquement » on the map; each new one is pinged on ntfy with the race link, to check). **The race name is never geocoded** (BAN matched names to streets). No answer = no point on the map, and the run warns (`::warning title=Courses non placées::`).
6. **Output** -- Two versions: `data/races.json` (full, with member names, gitignored) and `docs/data/races.json` (first names only for opted-in members, gitignored, deployed via GitHub Actions Pages artifact — never committed to Git). Only members in `config.yml`'s `display_optin` list have their first name shown; duplicate first names are disambiguated with last name initial (e.g., "Romain F.", "Romain R."). An **upcoming** race keeps only its current members (`known_members`) and disappears when none remain; a **past** race keeps its members as they were (its registrants were club members back then), so archived races stay in « passées » instead of vanishing with their member. Typically ~70 races with members found.

**Unreadable is not empty.** A scraper that cannot read a page (network, HTTP error, unknown layout) raises `ScrapeError` (`base.py`) instead of returning `None` or no member. In the scraping loop, a race that had members keeps its last good cache entry untouched: it stays on the map and is tried again next run. A race that had none is cached as empty as before (retrying hundreds every run would eat the budget). Failures are counted per platform and warned (`::warning title=Scrape en échec::`). Pages a discovery skips after retries are recorded with `record_failure()` and warned too (`Découverte incomplète`). Warnings feed the ntfy diff (`_notify_warning_changes`), one item per platform, so a recurring failure pings once, and again when it is resolved. Chrono-Start follows this contract; the other scrapers still return `None` on most errors.

## Cache Files (in `data/`)

| File | Purpose |
|---|---|
| `scrape_cache.json` | Avoids re-scraping unchanged events. Keyed by URL. TTL: 36–60h, spread per URL (no members) / 6h (has members). Stores full race data for cached results with members. |
| `geocache.json` | Persistent geocoding cache. Keyed by `strict1|` + lowercase location string (prefix bumped when the rules change). Values: `{lat, lng}` or `null` (no commune). Network errors are not cached. |
| `lieux_auto.json` | Towns found by web search (`locate.py`). Keyed by normalized race name without year (next edition is free). `{location: "Commune (dd)" \| null, tried}`; failures retried after 30 days. `{results, tried}` = search paid, model not answered yet: the next run asks again without searching. Own CI cache (`lieux-auto-*`), saved even when the run fails. |
| `njuko_slugs.json` | Persistent Njuko event slug cache. Seeded from Common Crawl CDX index (every run) with Wayback Machine CDX as fallback; grows over time. Format: `{slugs: ["slug1", ...], dead: {slug: "YYYY-MM-DD"}}`. `dead` = slugs the API rejected, not asked again before that date: 404 → ~60 days (`DEAD_ABSENT_DAYS`), answered but not OPEN/CLOSED/FULL (draft, finished…) → ~7 days (`DEAD_STATUS_DAYS`), spread per slug. Network errors and rate limits are not recorded. About half the slugs are dead: validating all of them took 9 min of every run. |
| `chronostart_seen.json` | Chrono-Start event pages without a registration list: `{url: "YYYY-MM-DD"}`, not reopened before that date (5–7 days). Own CI cache (`chronostart-seen-*`): adding a path to `scraper-data` would change that cache's version and lose it. |
| `races.json` | Final output: `{last_updated, races: [...]}`. Each race has `id, name, date, location, platform, url, lat, lng, members[], member_count`. |

## How to Run Locally

### Scrapers (Backend)
```bash
# Install Python dependencies
pip install -r requirements.txt

# Run the scraper pipeline
python -m scrapers.main
# Output: data/races.json (private, full names) + docs/data/races.json (public, first names)
```

### Map (Frontend)
```bash
# Move to frontend directory
cd frontend

# Install packages
npm install

# Start local Astro development server
npm run dev

# Build static production version (dest: frontend/dist)
npm run build
```

The full pipeline takes several minutes due to the number of platforms and rate limiting.

## Key Data Structures (in `base.py`)

- **`Member`** -- dataclass: `name: str`, `bib: str` (race/category)
- **`RaceResult`** -- dataclass: `id, name, date, location, platform, url, lat, lng, members: list[Member], member_count, last_scraped`
- **`BaseScraper`** -- ABC with `__init__(patterns, known_members)` and abstract `scrape(race_config) -> RaceResult | None`. Also provides `find_club_members(registrants) -> list[Member]` for club-field matching.
- **`matches_club(club_name, patterns)`** -- regex match against normalized club name
- **`matches_known_member(name, known_members)`** -- order-independent, accent-insensitive name matching
- **`normalize_text(text)`** -- strips accents (NFD decomposition) and whitespace
- **`_extract_first_name(member_name, known_members)`** -- extracts first name, cross-referencing with known_members for reliable extraction
- **`_build_display_names(optin, known_members)`** -- builds display names with automatic disambiguation of duplicate first names (e.g., "Romain F." vs "Romain R.")
- **`_is_opted_in(member_name, display_optin)`** -- checks if a member consented to first name display

## How to Add a New Scraper

1. Create `scrapers/<platform>.py` with:
   - A `discover_races() -> list[dict]` function that returns `{platform, url, name, date, location}` dicts
   - A `*Scraper(BaseScraper)` class implementing `scrape(race_config) -> RaceResult | None`
   - Use `matches_club(club_name, self.patterns)` from `base.py` to check club membership
   - Use `matches_known_member(name, self.known_members)` for name-based matching
2. In `scrapers/main.py`:
   - Import the scraper class and discover function
   - Add the scraper class to the `SCRAPERS` dict (keyed by platform name string)
   - Add a `discover_races()` call in `run()` alongside the others
3. All scrapers receive `known_members` via `__init__` -- dual matching is the default for all platforms.

## Known Limitations

- **IPITOS** uses `live.ipitos.com` to bypass the Sucuri WAF on `www.ipitos.com`. Requires browser User-Agent header. If the live subdomain structure changes, discovery and scraping will break.
- **IPITOS metadata comes from the `.clax` header, not from discovery.** The root
  `<Epreuve>` element carries `nom` (clean event name), `organisateur` (host town,
  used as `location`), `dt1` (ISO date; older editions only have the French
  `dates` label), `ids` (`CAP_route`/`CAP_trail` → `race_type`) and
  `<PropCourses><C crs="10 Km">` (→ `distances`). `_parse_meta()` reads them and
  they take priority over what discovery guessed.
- **HelloAsso** participants are private by design; no scraper possible. `helloasso.py` has a `discover_races()` function but participants must be added manually in `config.yml`.
- **Njuko has no address in its public API** (no `address`, venue or geo field on `/edition/url/{slug}`). The town comes from `_EVENT_LOCATIONS` in `njuko.py` (normalized name fragment, without year → "Ville (dép.)"); unknown events get their town from a web search (`locate.py`, see Geocoding Gotchas); if it finds nothing, the race stays off the map and the run warns (`::warning title=Courses non placées::`) — add it to the table. **Njuko dates are local midnight in UTC** (`startDate: 2026-11-07T23:00Z` = 8 Nov): `_edition_date()` converts to Europe/Paris and keeps the edition day if a competition starts that day (multi-day events: Poitiers-Futuroscope = Sunday marathon, not the Friday 10 km), else the earliest competition day — never slice the first 10 characters. Past races: `repair-archive --all --platform njuko` (CI: `gh workflow run scrape.yml -f repair_archive=true -f repair_platform=njuko`).
- **Sports'N Connect private lists** -- an organiser who hides the participant list gets a 403 with an explicit body (« The participant list is not public. », 19 of 96 events in Dec 2026): treated as an empty list (logged « Liste des inscrits masquée », cached like any empty race), not as a scrape failure. Any other 403 raises `ScrapeError` and is retried next run.
- **Njuko private participant lists** -- some editions (Marathon de la Côte d'Amour 2026) reject bulk search (403) and answer name searches with a `totalCount` but an empty `results` list: the organiser hid the names. Members are undetectable there (log: `Liste des inscrits masquée`) and must be added manually in `config.yml`.
- **Duplicate events** -- one event can be served twice: OnSinscrit under two subdomains (`trace-des-cagouilles-2026` / `trace-de-cagouilles-2026`), or the same race registered on two platforms (Semi-Marathon du Massif Forestier on IPITOS *and* Njuko). `_drop_duplicate_events()` in `main.py` now compares **every platform** (`_same_event`) : même date, même lieu (moins de 2 km, ou même libellé quand le point manque) et un nom qui se recoupe (identique, contenu, ou dont les mots de l'un sont tous dans l'autre — `_similar_names`, mots vides retirés). Deux sous-domaines d'une même plateforme suffisent alors ; entre plateformes il faut en plus au moins un membre commun. Sans nom qui se recoupe, deux fiches ne sont jamais fusionnées (la randonnée qui double la corrida du même organisateur garde sa ligne). Il garde la fiche dont le lieu porte un département, puis celle qui a le plus de membres, puis le plus petit id (choix stable d'un run à l'autre).
- **Njuko** discovery depends on a persistent slug cache (`njuko_slugs.json`), seeded every run from the Common Crawl CDX index (`index.commoncrawl.org`, latest 2 crawls, free, no key) — covering `in.njuko.com`, `www.njuko.net` and the white-label registration hosts (`in.register-utmb.world`, `in.sporkrono-inscriptions.fr`, `in.sports107.com`, `in.timeto.com`; cache entries prefixed `domain/slug`, validated against each platform's own `front-api.*`). Wayback Machine CDX remains as a fallback when the cache is nearly empty (< 50 slugs). Club-relevant slugs can be added to `_SEED_SLUGS` in `njuko.py`. UTMB also has its own discovery (French events only).
- **Large events** (50k+ participants like Marathon de Paris on timeto.com) -- bulk registration fetch times out; falls back to per-name search of known members. This means club-field-only matches (members not in `known_members`) are missed on very large events.
- **Name matching false positives** -- On large events, common names in `known_members` may match unrelated people (homonymes). They are flagged `by_name`, shown « (?) » with a « (dont N à confirmer) » count, never counted as certain (stat « Coureurs », message WhatsApp), and removed per race with the club view's « ✕ pas un membre » (exclusions).
- **Past events** -- Discovery only finds upcoming events. Once a race passes and the platform disables its participant list, the race stays in the archive with its last-known members and coordinates (`merge_archive`), and a past race keeps its members in the output (the current-membership filter only applies to upcoming races). A race never scraped with a member is invisible unless added manually in `config.yml`.
- **Chrono-Start** and **Protiming** are behind Cloudflare, which challenges GitHub Actions on the User-Agent: both send one fixed, recent Chrome User-Agent. **Not `cloudscraper`**: it draws a random User-Agent per session, and 60 % of its draws (old Chrome builds) were blocked — Protiming came back empty on 17–19 Nov 2026 after a week of lucky draws. If Cloudflare ever blocks datacenter IPs outright, the self-hosted ASUS runner (home IP, already used by `deploy-private`) gets 200.
- **Klikego** name-based POST search is broken (server returns 500 errors). Club search via "ville" field works but members who don't fill the club field are missed unless in `known_members`.
- **Invisible members** -- Members who neither fill the club field correctly NOR appear in the `known_members` list in `config.yml` are completely invisible to the system.
- **Geocoding** -- a location the strict geocoder cannot tie to a commune leaves the race off the map (warned). Fix it with `OVERRIDES` in `geocoder.py`. A town found by web search can be wrong on point-to-point races (placed at the start) or homonyms (bench: 2 / 146).
- **No incremental updates** -- each run re-discovers all events nationally. The scrape cache mitigates this but discovery itself still runs every time.
- **Date handling** -- Klikego dates assume the current year (no year in the source data), which may be incorrect near year boundaries.
- **OnSinscrit** -- Discovery extracts subdomain slugs from flyer image filenames (`/images/affiches/{slug}.jpg`). The filename carries a copy version (`…-v1620377354.jpg`) whose subdomain answers an **empty** registration list while the bare one still serves the real list, so the suffix is stripped. Events without a flyer image (~4 out of ~60) fall back to the `onsinscr.it` short slug which may not match the actual subdomain (missing year suffix). These events will fail to scrape.

## Dev Workflow (Local vs CI)

**Always test locally first** before pushing to CI. Use the cache CLI:

```bash
# Sync CI cache to local
python -m scrapers.cache_cli sync pull

# Clear specific entries and re-test
python -m scrapers.cache_cli clear -u "marathon-paris"
python -m scrapers.main

# When satisfied, push to CI
python -m scrapers.cache_cli ci run --fresh
```

Key commands:
- `python -m scrapers.cache_cli stats` — overview of local cache
- `python -m scrapers.cache_cli list -m` — races with members
- `python -m scrapers.cache_cli clear -p <platform>` — clear platform cache
- `python -m scrapers.cache_cli sync diff` — compare local vs CI
- `python -m scrapers.cache_cli repair-archive [--dry-run]` — re-scrape the event
  metadata of archived races missing a date or coordinates. Past races drop out of
  platform discovery, so a scraper fix never reaches them otherwise; members are
  left untouched. **Repairs the local archive only** — `races_archive.json` has no
  upload path (`sync push` uploads nothing; it offers `ci clear --all` + a fresh
  run, which *deletes* the CI archive and loses every past race). To repair the CI
  archive, run the workflow with the `repair_archive` input:
  `gh workflow run scrape.yml -f repair_archive=true --repo juulieen/ou-court-le-club`
- `python -m scrapers.cache_cli ci run --fresh` — clear CI cache + trigger run

**Important:** Local and CI caches are independent. Code-level fixes (OVERRIDES in geocoder.py, _SEED_SLUGS in njuko.py) propagate automatically. Cache-level fixes (scrape_cache entries) do NOT sync — use `ci run --fresh` to rebuild CI cache.

### Vérification avant `git push`

A Claude Code `PreToolUse` hook (`scripts/verify-before-push.sh`, wired in `.claude/settings.json`) gates every `git push`: it blocks and asks the running agent to launch the dedicated **`pre-push-verifier`** agent (`.claude/agents/pre-push-verifier.md`), which runs the project checklist (`docs-internal/verify-checklist.md`: RGPD/secrets, code review, `/simplify`, build, doc, deploy consistency, guardrails) and returns `VERDICT: PASS/FAIL`. On PASS, mark the verified SHA (`git rev-parse HEAD > .claude/.verify-ok`) then push. Bypass a trivial push with `SKIP_VERIFY=1 git push …`. The hook loads live; custom agents register on session start.

## Njuko White-Labels

Several platforms are Njuko white-labels sharing the same API structure. Supported via `_API_BASES` dict and `_extract_slug()` in `njuko.py`:

| Domain | API Base | Events |
|---|---|---|
| `njuko.com` (default) | `front-api.njuko.com` | Most races |
| `register-utmb.world` | `front-api.njuko.com` | UTMB World Series |
| `sporkrono-inscriptions.fr` | `front-api.sporkrono-inscriptions.fr` | L'Épopée Royale |
| `sports107.com` | `front-api.sports107.com` | SaintéLyon |
| `timeto.com` | `front-api.timeto.com` | Marathon de Paris (ASO) |

To add a new white-label: add domain to `_API_BASES`, `_extract_slug()`, and optionally `_SEED_SLUGS`.

**Registrations API (changed Jun 2026):** the old GET `/registrations/{id}/_search/{}` is now **410 Gone**. The new endpoint is **`POST /registrations/{id}`** with a search body (headers: `x-context: default`, `Origin/Referer: in.njuko.com`); `criteria:null` returns everyone, paginated (`limit`/`page`). **The public response no longer includes the club field**, so njuko matching is **name-only** (`known_members`) — members who only filled the club field are now missed on njuko.

**Large events:** events with `totalCount > BIG_EVENT_THRESHOLD` (1500) are not bulk-downloaded (politeness); `_search_by_names()` does one keyword search per known member instead. Bulk pagination is also capped at `MAX_BULK_PAGES` (3000 registrants).

## Geocoding Gotchas

- **Strict geocoder** (`geocode()`): OVERRIDES (on the full location, else on the bare town — a department suffix such as « (86) » or «, Vienne » must not hide it) > geocache > town part of the location (before `,` `(` ` - `, postcode removed) must be a BAN commune (`type=municipality`) with the same name in the announced department (`parse_dept`: `(86)`, `, 86`, postcode, or a department name **after a separator** — « Chalonnes sur Loire » is not in the Loire); else BAN's best commune of that department if score ≥ 0.6; without a department, only a name unique in France. Then Nominatim (`featureType=settlement`): in France the place must have that exact name and be in the department (Boyardville, merged communes like Saint-Georges-des-Gardes), or be unique; abroad, its first result. Before (Nov 2026) the first BAN hit of any type won: streets and hamlets of the same name elsewhere (Grenoble near Paris, Landas in Corsica).
- **Races without location** (`locate.py`): Exa search `"{name} {year} course lieu"` (8 results, highlights, ~0.007 $), then a free OpenRouter model (`MODELS`, `models` fallback list) names the start commune from the results only; kept only if `resolve_commune()` finds it. At most `MAX_SEARCHES` = 20 per run; needs `EXA_API_KEY` + `OPENROUTER_API_KEY` (GitHub secrets; the OpenRouter key has a 0 $ limit = free models only, 1000 requests/day). Benchmark and method comparison: branch `bench/geo`.
- **BAN API matches race names to street names** (e.g., "marathon" → "Rue de Marathon" in Rennes): that is why names are no longer geocoded. Name-keyed `OVERRIDES` still place races without location by hand.
- **Scrape cache does NOT store lat/lng** — geocoding is always redone from geocache to allow corrections.
- **Cache bust:** Increment `?v=N` in `docs/index.html` CSS/JS links after frontend changes (currently `?v=6`).

## Frontend UX

### Mobile Bottom Sheet
On mobile (`max-width: 768px`), the sidebar is a draggable bottom sheet with 3 snap positions:
- **Peek** (~70px visible) — just the header/drag handle, map fills the screen
- **Half** (55% viewport) — default, shows header + stats + 2-3 race cards
- **Full** (92vh) — almost full screen, for scrolling the race list

Touch drag is handled in `setupSidebar()` in `app.js` with `touchstart/touchmove/touchend` events. Fast swipes snap by velocity; slow drags snap to nearest position.

### Stats Bar
Three stats computed in `updateStats()`:
- **À venir** — upcoming races with club members
- **Ce mois** — races this calendar month (creates urgency)
- **Coureurs** — unique runners registered for upcoming races (distinct `first_names` + estimated anonymous count)

### Filters
- **Default filter: "À venir"** — users see upcoming races first
- **"Récentes"** — past 3 months only (not full history)
- **"Toutes"** — complete history
- On mobile, filters are hidden behind a collapsible "Filtres" button with active filter count badge
- Type/Distance/Membre on one compact row; date filters behind a secondary "+ Dates" toggle
- **Member filter** — dropdown dynamically populated from `first_names` across all races + "Autres membres" entry (matches races where `member_count > first_names.length`)

### First Name Display
- Truncated to 3 names + "+N" in sidebar cards and popups (e.g., "Lucas, Xavier, Florian +4")
- Full list shown in popup on click
- Duplicate first names disambiguated with last name initial (e.g., "Romain F.", "Romain R.")
- **Homonymes (« à confirmer »)** — un inscrit trouvé par le nom seul (`by_name` dans le flux club) n'est pas une certitude : la vue club le suffixe « (?) » et les compteurs disent « 10 membres (dont 2 à confirmer) ». `memberPhrase()` et `confirmedCount()` dans `app.ts` ne comptent que les membres certains dans la stat « Coureurs » et dans le message WhatsApp ; le récap du notifieur fait de même (`_confirmed_count()` dans `notify.py`). Le flux public n'a pas de `by_name` : rien n'y est démarqué.

### WhatsApp Share
- Green share button on sidebar cards and map popups using `wa.me/?text=...` deep link
- `buildWhatsAppUrl()` in `app.ts` generates pre-filled message with race name, date, confirmed member count (unconfirmed name matches are not announced)
- `onclick="event.stopPropagation()"` on the button to prevent card click handler from firing

### Countdown Badge
- Red pulsing "J-N" / "Demain" / "Aujourd'hui" badge on races within 7 days
- `getCountdownLabel()` in `app.js` computes the label from date string
- Only shown in sidebar cards (not popups — redundant with full date display)

### Chargement carte / données (découplés)
`init()` lance `loadData()` immédiatement, sans attendre la carte. Seul
`setupMapLayers()` (qui appelle `addSource`/`addLayer`, lesquels exigent un style
chargé) est différé via `whenMapReady()`. Conséquence : si le fond de carte ne
répond pas (map.juulieen.fr injoignable), la liste, les stats et les filtres
restent utilisables — avant, tout était accroché à `map.on("load")` et le site
entier restait vide.

### Fond de carte (`basemap.ts`)
Auto-hébergé depuis novembre 2026, sans clé ni quota (MapTiler avant) : style
`https://map.juulieen.fr/styles/juulieen.json` (thème « juulieen », dépôt
public `juulieen/map`, généré par son `src/build-style.mjs`), tuiles Protomaps
lues par plages d'octets dans `map.juulieen.fr/france.pmtiles` (protocole
`pmtiles://`, paquet npm `pmtiles`), relief Mapterhorn dans
`map.juulieen.fr/relief.pmtiles` (codage Terrarium, webp 512 px : France
jusqu'au zoom 15, ~1,7 m par point ; reste de l'Europe de l'Ouest jusqu'au 12,
~13 m ; planète jusqu'au 6). **Tuile de relief absente** (hors de France
au-delà du zoom 12) : pmtiles répond `data: null` et MapLibre la laisse vide
pour de bon, sans reprendre la tuile parente ; le protocole de `setupBasemap`
agrandit donc la plus proche tuile ancêtre (`overzoomRelief`, interpolation
bicubique des altitudes, ~15 ms par tuile). Même code dans
`juulieen/map` (`site/overzoom.js`). Les deux fichiers vivent sur l'ASUS
(`~/server/asus-1/tiles/`, partagés avec 4g-dans-le-train ; régénération :
`asus-1/tiles-regen.sh AAAAMMJJ` et `asus-1/relief-regen.sh` du dépôt homelab,
planète du zoom 0 au 6 + Europe de l'Ouest au-delà). Polices disponibles : Noto Sans
Regular / Medium / Italic → les étiquettes du site utilisent `LABEL_FONT`
(Medium), jamais Bold (absente, le symbole entier ne s'afficherait pas).
Changer le rendu du fond = modifier `juulieen/map`, puis republier son
`site/` sur l'ASUS : le site du club n'est pas à redéployer.

### Legend
Map overlay (not in sidebar) — positioned bottom-left on desktop, top-left on mobile. Semi-transparent background with backdrop blur. Colours = date (cette semaine / ce mois / à venir / passées), shapes = type (Trail / Route).

### Marqueurs
Icônes dessinées sur canvas une fois, puis `map.addImage` (`markers.ts`) :
`mk-{trail|route|autre}-{couleur}`, la forme dit le type, la couleur la date.
Les regroupements (`mk-cluster-{trail|route|mixed}-{couleur}`) superposent deux
formes, avec le nombre de courses dans une pastille étirable (`mk-pill-*`,
`icon-text-fit`). Les `clusterProperties` (`n_trail`, `n_route`,
`max_urgency`) choisissent la forme et la couleur.

### Intro, arcs, cascade
- Intro à chaque chargement (jamais sur un lien `#race/…` ni avec « réduire
  les animations » ; `?intro` la force). Globe (projection interpolée globe → mercator entre les zooms
  2 et 4 : en globe, le fond se dessine trop lentement), vol vers les
  courses, puis cascade. Plein écran pendant le globe et le vol
  (`setImmersive`) ; le panneau revient à l'atterrissage, et le vol est
  déjà cadré pour lui (`fitBounds(…, asIfShown)`).
- Logo d'ouverture (`#splash` dans `index.astro`) : il couvre le globe tant
  que ses tuiles arrivent (`hideSplashWhenReady` : au moins une tuile reçue,
  plus aucune en attente) **et** que celles de la vue d'arrivée du vol sont
  téléchargées (`prefetchLanding`, barre de chargement sous le logo, en
  octets transférés : `DownloadProgress`), entre
  1,2 s et 25 s, puis s'efface en grossissant. `prefetchLanding` refait le
  cadrage de `fitBounds(shownRaces(), …, true)` en Mercator (la carte est
  encore en globe) et demande les mêmes tuiles que MapLibre à l'arrivée (zoom
  arrondi en dessous pour le vectoriel, au plus proche pour le relief, tuiles
  de 512 px). Fond et relief sont des fichiers PMTiles : `basemap.prefetchTile`
  lit leurs tuiles et garde les octets en mémoire, rendus à la carte quand elle
  demande la même plage du même fichier (le cache HTTP ne ressert pas des
  lectures par plages). La vue France pèse environ 0,5 Mo de fond + le relief.
  Le tour de globe de 1,5 s compte à partir de là. La règle « intro ou pas »
  est dans le script en ligne qui le précède (classe `intro` sur `<html>`,
  lue par `shouldPlayIntro`), pour qu'il s'affiche avant le premier rendu.
  MapLibre est chargé en `defer` pour ne pas retarder cet affichage.
- Arcs club → courses à venir (source `arcs`, `line-gradient`) qui poussent
  pendant la cascade ; un éclat les parcourt 3 fois puis la carte redevient
  immobile (redessiner en continu faisait saccader le fond). Le halo
  du club est un marqueur HTML animé en CSS, pour la même raison.
- Cascade : `reveal_at` (rang de distance au club) piloté par des expressions
  `setPaintProperty`. **Ne convient qu'à caméra fixe** : changer à chaque image
  une propriété data-driven fait recharger les tuiles de la source.
- `fadeDuration: 0` sur la carte : avec un fondu, les symboles restaient
  invisibles tant que la caméra bougeait.

### Cadrage (viewPadding / centerOffset)
`viewPadding()` donne les marges de la carte réellement visible : le panneau à
gauche sur ordinateur ; sur mobile, la légende en haut et le panneau du bas
(position cible lue dans son `transform`). `fitBounds` l'utilise. Pour viser
un point (`flyTo`, `easeTo`), on passe `offset: centerOffset()` et jamais
`padding` : MapLibre garde ce `padding` sur la carte et l'ajoute ensuite aux
marges de chaque `fitBounds`.

### Rejouer la saison (`season.ts`)
Bouton « Saison 26-27 » sous le zoom. Saisons au calendrier scolaire
(septembre → août, désignées par leur année de départ), saison en cours par
défaut, « ‹ 25-26 » / bilan « Revoir la saison … » pour la précédente
(saisons d'au moins 3 courses). Carte immobile, plein écran ; les courses du
mois arrivent en grand (arc, onde, flash, nom dans le bandeau) puis, le mois
fini (`focus_end`), deviennent de petits points. Tout se déduit de la position
`tm` dans le film : pause, ×2 et barre de temps. Couches dédiées
`season-dots/ring/flash/points` (source `season-fx`, sans regroupement)
animées par **feature-state** ; les couches habituelles sont masquées pendant
le film. À la fin, la carte normale revient avec le bilan. Un filtre ou
l'ouverture d'une fiche interrompt le film.

### Visite guidée (`tour.ts`)
« Découvrir la carte » : légende, fiche de course, partage WhatsApp, filtres,
agenda, film. Éclaire un élément à la fois (étapes sautées si l'élément n'est
pas visible). Bouton « ? » sous les contrôles, bouton au bilan du film, et
proposition unique après l'intro (`localStorage` `rev86-tour-seen`).

## Privacy & GDPR

- **First names only** -- The public site (`docs/data/races.json`) shows first names of members, never last names. Full names remain in `data/races.json` (gitignored, never published).
- **No Git history exposure** -- `docs/data/races.json` is in `.gitignore` and deployed via GitHub Actions Pages artifact (`actions/upload-pages-artifact` + `actions/deploy-pages`). First names never appear in Git commits or history.
- **GitHub Pages source** must be set to **"GitHub Actions"** (not "Deploy from a branch") in repo Settings > Pages.
- **Consent-based (opt-in)** -- Base légale: consentement des membres (art. 6.1.a RGPD). Only members listed in `display_optin` in `config.yml` have their first name shown.
- **Opt-in** -- Only members listed in `config.yml`'s `club.display_optin` have their first name in `first_names` in the public JSON. All others are still counted in `member_count` but remain anonymous.
- **First name extraction** -- `_extract_first_name()` in `main.py` uses known_members (format "NOM Prenom") for reliable extraction, with a heuristic fallback (uppercase parts = last name, mixed-case = first name).

## Deployment

GitHub Pages is deployed via **GitHub Actions** (not from a branch). The workflow:
1. Runs the scraper pipeline, generating `docs/data/races.json` (with first names only).
2. Copies `docs/data/races.json` into the `frontend/public/data/` and `frontend/src/data/` directories.
3. Installs frontend dependencies and builds the Astro application.
4. Uploads the built static frontend (`frontend/dist`) as a Pages artifact.
5. Deploys to GitHub Pages via `actions/deploy-pages`.
6. The JSON with first names is **never committed** to the repository.

**IMPORTANT:** In GitHub repo Settings > Pages, the source must be set to "GitHub Actions".

### Deploy to production

```bash
# 1. Commit and push to main
git push origin <branch>:main
# 2. Update config secret if config.yml changed
cd /home/julien/devs/RunEvent86 && gh secret set CONFIG_YML < config.yml
# 3. Trigger workflow
gh workflow run scrape.yml --repo juulieen/ou-court-le-club
# 4. Watch progress
gh run watch <run-id> --repo juulieen/ou-court-le-club --exit-status
```

## Scraper Maintenance

Platform websites get redesigned periodically, breaking discovery and/or scraping. Diagnosis workflow:
1. Run `python -m scrapers.main` and check Phase 1 output — any platform with 0 discoveries is likely broken
2. Use Chrome DevTools MCP (`mcp__chrome-devtools__*`) to inspect the live site structure
3. Compare HTML/API structure with the scraper's selectors/parsers
4. Common breakage patterns: CSS class renames, pagination changes (HTML → AJAX), API restructuring (nested data)

Known redesign history:
- **Klikego** (Apr 2026): v8 Tailwind redesign, `.card-evenement` → AJAX API `/v8/evenements/search.jsp`
- **Klikego** (Jul 2026): unfiltered `search.jsp` caps at ~120 nearest events & ignores `page` (no server-side pagination; "En découvrir plus" is client-only) → discovery now iterates `geo={dept}` over all departments for full coverage (~436 events vs 115)
- **Listino** (Apr 2026): `/recherche/evenement` removed, now `/evenements/inscriptions`
- **Chronometrage** (Apr 2026): `__NEXT_DATA__` structure changed, `initialData` now list of race objects with embedded subscriptions
- **OnSinscrit** (Apr 2026): subdomain URLs need year suffix from flyer image filename
- **Protiming** (Sep 2026): Tailwind SPA rebuild — `/Runnings/liste/…` **redirects** to `/events`, `#lstParticipants` and `searchclub:` are gone. Discovery returned 0 silently for days (HTTP 200, no exception, run still green) because `div.panel-container` no longer exists. New routes: `/events?page={N}` and `/events/{id}-{slug}/runners`, with `?club=` / `?q=` query filters
- **Protiming** (Nov 2026, 24 Nov →): second Tailwind pass. The event card lost its `<h3>` (the name is now a plain `span.font-heading`), the date became a `<time datetime="2026-12-04">` split into `04` / `déc` spans, and the town moved into a `title="Gallardon (28)"` attribute — discovery read none of it and returned 0 for six runs. The runners table lost its Dossard column and now starts with Épreuve (Nom at index 1, Club at 3), so the positional parser put the category in the name and « à déposer » in the club: **no member was matched** even when the list loaded. Both now read by shape/header (`_parse_event_card`, `_header_columns`)
- **Njuko** (Jun 2026): GET `/registrations/{id}/_search/{}` → **410 Gone**; new `POST /registrations/{id}` (paginated), **club field dropped from public response** → name-only matching. Old code reacted to the 410 by per-name-searching every member against the dead endpoint → full runs hung for hours (fixed: gate fallback on timeout, new API, global scrape budget + `timeout-minutes`)

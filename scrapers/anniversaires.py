"""Anniversaires des adhérents : message du jour dans le groupe du bureau.

Demande du bureau du club (08/12/2026) : le matin d'un anniversaire, un
message dans le groupe WhatsApp du bureau, qui souhaite ensuite l'anniversaire
sur le groupe général. Même chemin d'envoi que le récap mensuel (`notify.py`) :
API Beeper Desktop, jeton stocké, alertes hors Beeper.

La liste vit dans BIRTHDAYS_PATH (`/data/anniversaires.json` dans le
conteneur), JAMAIS dans le dépôt, qui est public. On n'y garde que le jour et
le mois, pas l'année de naissance :

    {"updated": "2026-12-09",
     "people": [{"name": "Jean Dupont", "day": 20, "month": 12,
                 "source": "helloasso"}]}

``source`` : « helloasso » (remplacé à chaque synchro) ou « manuel » (coachs,
absents de HelloAsso : gardé tel quel).

CLI :
    python -m scrapers.anniversaires today [--live] [--date JJ/MM]
        message du jour (dry-run par défaut). --date simule un autre jour :
        c'est un test, qui part en « Note to self » (jamais au groupe),
        préfixé 🧪, sans rien marquer.
    python -m scrapers.anniversaires sync [--dry-run]
        relit les adhésions HelloAsso de la saison et réécrit la liste.
    python -m scrapers.anniversaires list [--days N]
        anniversaires des N prochains jours (30 par défaut, 0 = aujourd'hui).
    python -m scrapers.anniversaires add "Prénom Nom" JJ/MM
    python -m scrapers.anniversaires remove "Prénom Nom"
        entrées manuelles (coachs…).

Env : BIRTHDAYS_PATH, BIRTHDAY_CHAT_ID (groupe cible ; vide = pas d'envoi),
BIRTHDAY_LAST_HOUR (heure du dernier essai du cron : si rien n'est parti,
alerte), HELLOASSO_CLIENT_ID, HELLOASSO_CLIENT_SECRET, HELLOASSO_ORG (slug de
l'association dans les URL HelloAsso), HELLOASSO_TOKEN_PATH,
HELLOASSO_BIRTHDATE_FIELD (morceau du libellé du champ « date de naissance »
du formulaire d'adhésion, sans accent ni majuscule : « naissance »).
"""

import json
import os
import sys
import time
import unicodedata
import urllib.parse
from datetime import date, datetime, timedelta
from pathlib import Path

try:
    from scrapers import notify
except ImportError:  # conteneur : fichiers à plat dans /app
    import notify

BIRTHDAYS_PATH = Path(
    os.environ.get("BIRTHDAYS_PATH") or notify.ROOT / "data" / "anniversaires.json"
)
BIRTHDAY_CHAT_ID = os.environ.get("BIRTHDAY_CHAT_ID", "")
# Le cron essaie chaque heure jusqu'à celle-ci (le T14 peut dormir le matin) ;
# l'essai de cette heure-là alerte si le message n'est toujours pas parti.
LAST_HOUR = int(os.environ.get("BIRTHDAY_LAST_HOUR", "21"))
SENT_KEY = "birthday_sent"

HELLOASSO_API = os.environ.get("HELLOASSO_API", "https://api.helloasso.com").rstrip("/")
HELLOASSO_CLIENT_ID = os.environ.get("HELLOASSO_CLIENT_ID", "")
HELLOASSO_CLIENT_SECRET = os.environ.get("HELLOASSO_CLIENT_SECRET", "")
HELLOASSO_ORG = os.environ.get("HELLOASSO_ORG", "")
HELLOASSO_TOKEN_PATH = Path(
    os.environ.get("HELLOASSO_TOKEN_PATH")
    or notify.ROOT / "data" / "helloasso_token.json"
)
BIRTHDATE_FIELD = os.environ.get("HELLOASSO_BIRTHDATE_FIELD", "naissance")
# Cloudflare, devant l'API HelloAsso, refuse l'agent par défaut de urllib
# (« Python-urllib/3.x » → 403, error code 1010), jeton compris.
USER_AGENT = "RunEvent86-anniversaires/1.0"

_MONTHS = notify._MONTHS_FR
_WEEKDAYS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]


# --------------------------------------------------------------------------
# Noms et dates
# --------------------------------------------------------------------------


def _plain(text: str) -> str:
    """Minuscules sans accents, pour comparer."""
    text = unicodedata.normalize("NFD", text)
    return "".join(c for c in text if unicodedata.category(c) != "Mn").lower()


def name_key(name: str) -> str:
    """Clé d'une personne, quel que soit l'ordre ou la casse :
    « DUPONT Jean » et « Jean Dupont » donnent la même."""
    return " ".join(sorted(_plain(name).replace("-", " ").split()))


def _cap(word: str) -> str:
    return "-".join(
        "'".join(s[:1].upper() + s[1:] for s in part.split("'"))
        for part in word.split("-")
    )


def nice_name(text: str) -> str:
    """« jean DUPONT » → « Jean Dupont ». Un mot déjà en casse mixte
    (« McLeod », « DeVries ») est gardé tel quel ; « de », « du », « des »
    restent en minuscules après le premier mot."""
    out = []
    for i, word in enumerate(text.split()):
        low = word.lower()
        if i and low in ("de", "du", "des"):
            out.append(low)
        elif word in (low, word.upper()):
            out.append(_cap(low))
        else:
            out.append(word)
    return " ".join(out)


def parse_day_month(text: str) -> tuple[int, int] | None:
    """Jour et mois d'une date « 17/04/1990 », « 17/04 », « 1990-04-17 » ou
    « 1990-04-17T00:00:00+02:00 ». None si la date est illisible.

    Une date-heure est arrondie au minuit le plus proche, sans conversion :
    le minuit de Paris arrive parfois écrit en temps universel
    (« 1990-04-16T22:00:00Z » = 17 avril, le piège déjà vu chez Njuko), et
    convertir vers Paris donnerait la veille pour un été d'avant 1976 (pas
    d'heure d'été alors) écrit avec le décalage d'aujourd'hui."""
    text = (text or "").strip()
    try:
        if "-" in text[:10] and text[:4].isdigit():
            if len(text) > 10:
                moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
                d = moment.date() + timedelta(days=1 if moment.hour >= 12 else 0)
                return d.day, d.month
            d = date.fromisoformat(text)
            return d.day, d.month
        parts = text.replace(".", "/").split("/")
        day, month = int(parts[0]), int(parts[1])
        date(2000, month, day)  # 2000 est bissextile : le 29/02 passe
        return day, month
    except (ValueError, IndexError):
        return None


def birthdays_on(people: list[dict], d: date) -> list[dict]:
    """Personnes fêtées le jour ``d``. Un 29 février est fêté le 28 les
    années non bissextiles."""
    days = {(d.day, d.month)}
    if (d.day, d.month) == (28, 2) and (date(d.year, 3, 1) - timedelta(days=1)).day == 28:
        days.add((29, 2))
    return [p for p in people if (p["day"], p["month"]) in days]


def _of(name: str) -> str:
    """« de Jean Dupont », « d'Alice Martin », « d'Hélène », « d'Yves »,
    mais « de Yoann » : le y devant une voyelle se prononce comme une
    consonne."""
    plain = _plain(name)
    first, second = plain[:1], plain[1:2]
    vowel = first in tuple("aeiouh") or (first == "y" and second not in tuple("aeiou"))
    return ("d'" if plain and vowel else "de ") + name


def build_message(names: list[str], d: date) -> str:
    who = (
        _of(names[0])
        if len(names) == 1
        else ", ".join(_of(n) for n in names[:-1]) + " et " + _of(names[-1])
    )
    day = "1er" if d.day == 1 else str(d.day)
    them = "lui" if len(names) == 1 else "leur"
    return (
        f"🎂 Ce {_WEEKDAYS[d.weekday()]} {day} {_MONTHS[d.month]}, "
        f"c'est l'anniversaire {who} ! "
        f"Pensez à {them} souhaiter une belle journée sur le groupe du club 🎉"
    )


# --------------------------------------------------------------------------
# Fichier des anniversaires
# --------------------------------------------------------------------------


def load_people() -> list[dict]:
    return notify._read_json(BIRTHDAYS_PATH, {}).get("people", [])


def save_people(people: list[dict]) -> None:
    people = sorted(people, key=lambda p: (p["month"], p["day"], p["name"]))
    notify._write_json_atomic(
        BIRTHDAYS_PATH, {"updated": date.today().isoformat(), "people": people}
    )


def merge(previous: list[dict], synced: list[dict]) -> list[dict]:
    """Les entrées HelloAsso sont remplacées par la synchro ; les entrées
    manuelles sont gardées, sauf si la personne est maintenant dans HelloAsso."""
    synced_keys = {name_key(p["name"]) for p in synced}
    manual = [
        p
        for p in previous
        if p.get("source") != "helloasso" and name_key(p["name"]) not in synced_keys
    ]
    return synced + manual


# --------------------------------------------------------------------------
# HelloAsso
# --------------------------------------------------------------------------


class HelloAssoError(Exception):
    pass


def season_cutoff(today: date) -> date:
    """Date à partir de laquelle une adhésion compte pour la saison en cours.

    Les saisons vont de septembre à août ; un renouvellement payé dès juillet
    vaut pour la saison qui commence. Jusqu'au 1er novembre, la saison passée
    compte encore : les renouvellements arrivent au fil de la rentrée, et un
    adhérent ne doit pas disparaître de la liste en attendant le sien.
    """
    start_year = today.year if today.month >= 9 else today.year - 1
    if today < date(start_year, 11, 1):
        start_year -= 1
    return date(start_year, 7, 1)


def _oauth(form: dict) -> str | None:
    st, body = notify._http(
        "POST",
        f"{HELLOASSO_API}/oauth2/token",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": USER_AGENT,
        },
        data=urllib.parse.urlencode(form).encode(),
    )
    if st != 200:
        print(f"   (jeton HelloAsso refusé : {st} {body[:120]})", file=sys.stderr)
        return None
    tok = json.loads(body)
    now = int(time.time())
    notify._write_json_atomic(
        HELLOASSO_TOKEN_PATH,
        {
            "access_token": tok["access_token"],
            "expires_at": now + int(tok.get("expires_in", 1800)),
            "refresh_token": tok.get("refresh_token", ""),
            # Le jeton de rafraîchissement vit 30 jours : marge d'un jour.
            "refresh_expires_at": now + 29 * 86400,
        },
    )
    os.chmod(HELLOASSO_TOKEN_PATH, 0o600)
    return tok["access_token"]


def _helloasso_token() -> str:
    """Jeton d'accès : celui en cours s'il vit encore, sinon rafraîchi (ce que
    recommande HelloAsso), sinon un nouveau avec l'identifiant et le secret."""
    stored = notify._read_json(HELLOASSO_TOKEN_PATH, {})
    now = time.time()
    if stored.get("access_token") and stored.get("expires_at", 0) > now + 60:
        return stored["access_token"]
    if stored.get("refresh_token") and stored.get("refresh_expires_at", 0) > now:
        token = _oauth(
            {"grant_type": "refresh_token", "refresh_token": stored["refresh_token"]}
        )
        if token:
            return token
    token = _oauth(
        {
            "grant_type": "client_credentials",
            "client_id": HELLOASSO_CLIENT_ID,
            "client_secret": HELLOASSO_CLIENT_SECRET,
        }
    )
    if not token:
        raise HelloAssoError("jeton HelloAsso impossible à obtenir")
    return token


def _get(token: str, path: str, params: dict) -> dict:
    # Les paramètres-listes (itemStates…) partent en clés répétées.
    url = f"{HELLOASSO_API}/v5{path}?{urllib.parse.urlencode(params, doseq=True)}"
    st, body = notify._http(
        "GET",
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        },
        timeout=30,
    )
    if st != 200:
        raise HelloAssoError(f"GET {path} : {st} {body[:150]}")
    return json.loads(body)


MAX_PAGES = 50


def fetch_membership_items(token: str, since: date) -> list[dict]:
    """Adhésions valides de l'association depuis ``since`` (payées en ligne,
    ou saisies à la main par le bureau : état « Registered »), avec les champs
    complémentaires du formulaire (date de naissance)."""
    org = urllib.parse.quote(HELLOASSO_ORG, safe="")
    params = {
        "from": f"{since.isoformat()}T00:00:00",
        "tierTypes": ["Membership"],
        "itemStates": ["Processed", "Registered"],
        "withDetails": "true",
        "pageSize": 100,
    }
    items = []
    for _ in range(MAX_PAGES):
        data = _get(token, f"/organizations/{org}/items", params)
        batch = data.get("data") or []
        # Fin des données = page vide : totalPages vaut souvent -1 et le jeton
        # de continuation reste présent après la dernière page.
        token_next = (data.get("pagination") or {}).get("continuationToken")
        if not batch or not token_next:
            return items + batch
        items += batch
        params["continuationToken"] = token_next
    raise HelloAssoError(f"plus de {MAX_PAGES} pages d'adhésions : arrêt par prudence")


def parse_member(item: dict) -> dict | None:
    """{name, born: (jour, mois) | None, paid: "AAAA-MM-JJ"} d'une adhésion.
    La date de naissance vient du champ du formulaire ; à défaut, de celle du
    payeur quand c'est l'adhérent lui-même qui a payé."""
    user = item.get("user") or {}
    full = f"{user.get('firstName') or ''} {user.get('lastName') or ''}".strip()
    if not full:
        return None
    born = None
    for field in item.get("customFields") or []:
        if BIRTHDATE_FIELD in _plain(field.get("name") or ""):
            born = parse_day_month(str(field.get("answer") or ""))
            if born:
                break
    payer = item.get("payer") or {}
    payer_name = f"{payer.get('firstName') or ''} {payer.get('lastName') or ''}"
    if not born and payer.get("dateOfBirth") and name_key(payer_name) == name_key(full):
        born = parse_day_month(str(payer["dateOfBirth"]))
    paid = str((item.get("order") or {}).get("date") or "")[:10]
    return {"name": nice_name(full), "born": born, "paid": paid}


def members_from_items(items: list[dict]) -> tuple[list[dict], list[str]]:
    """(personnes avec date de naissance, noms sans date). Une personne
    inscrite deux fois (renouvellement, deux formules) ne compte qu'une fois :
    nom de l'adhésion la plus récente, date de naissance de n'importe laquelle."""
    by_key: dict[str, dict] = {}
    for m in filter(None, map(parse_member, items)):
        key = name_key(m["name"])
        prev = by_key.get(key)
        if prev is None:
            by_key[key] = m
            continue
        newer, older = (m, prev) if m["paid"] >= prev["paid"] else (prev, m)
        by_key[key] = {**newer, "born": newer["born"] or older["born"]}
    people = [
        {"name": m["name"], "day": m["born"][0], "month": m["born"][1], "source": "helloasso"}
        for m in by_key.values()
        if m["born"]
    ]
    missing = sorted(m["name"] for m in by_key.values() if not m["born"])
    return people, missing


def _note_to_self(text: str, fallback: str) -> None:
    """Message privé (Note to self) ; sans Beeper, alerte ntfy SANS nom : le
    topic ntfy est public."""
    stored = notify._load_stored_token()
    if stored and notify.REMINDER_CHAT_ID:
        ok, _ = notify._post_message(stored["access_token"], notify.REMINDER_CHAT_ID, text)
        if ok:
            return
    notify._alert(fallback)


# --------------------------------------------------------------------------
# Commandes
# --------------------------------------------------------------------------


def _simulated_day(argv: list[str]) -> date | None:
    """Jour passé par ``--date JJ/MM`` (cette année ; un 29/02 tombe en 2028
    si l'année n'est pas bissextile). Lève ValueError si illisible."""
    i = argv.index("--date") + 1
    dm = parse_day_month(argv[i]) if i < len(argv) else None
    if not dm:
        raise ValueError("--date attend JJ/MM")
    try:
        return date(date.today().year, dm[1], dm[0])
    except ValueError:
        return date(2028, dm[1], dm[0])


def cmd_today(argv: list[str]) -> int:
    """Message du jour vers le groupe du bureau. Avec ``--date``, c'est un
    test : il part en « Note to self » (jamais au groupe), préfixé 🧪, et
    rien n'est marqué."""
    live = "--live" in argv
    try:
        simulated = _simulated_day(argv) if "--date" in argv else None
    except ValueError as e:
        print(f"❌ {e}", file=sys.stderr)
        return 2
    d = simulated or date.today()
    target = notify.REMINDER_CHAT_ID if simulated else BIRTHDAY_CHAT_ID

    names = sorted(p["name"] for p in birthdays_on(load_people(), d))
    if not names:
        print(f"Pas d'anniversaire le {d.strftime('%d/%m')}.")
        return 0
    if not simulated and notify._done_today(SENT_KEY):
        print("Message d'anniversaire déjà envoyé aujourd'hui.")
        return 0

    msg = ("🧪 TEST — " if simulated else "") + build_message(names, d)
    print(
        f"# cible: {target or '(aucune)'} | "
        f"mode: {'LIVE' if live else 'DRY-RUN'}"
        f"{' | test (Note to self), rien ne sera marqué' if simulated else ''}\n{msg}"
    )
    if not live:
        print("\n(DRY-RUN) rien n'est parti. Ajoute --live pour envoyer.")
        return 0
    if not target:
        missing = "BEEPER_REMINDER_CHAT_ID" if simulated else "BIRTHDAY_CHAT_ID"
        print(f"❌ {missing} vide : pas de conversation cible.", file=sys.stderr)
        return 1

    stored = notify._load_stored_token()
    ok, body = (
        notify._post_message(stored["access_token"], target, msg)
        if stored
        else (False, "jeton Beeper absent ou expiré")
    )
    if ok:
        if not simulated:
            notify._mark_today(SENT_KEY)
        print("\n✅ Envoyé.")
        return 0
    print(f"\n❌ Échec : {body[:150]}", file=sys.stderr)
    if not simulated and datetime.now().hour >= LAST_HOUR:
        # Ni nom ni réponse de Beeper ici : le topic ntfy est public.
        notify._alert(
            "Le message d'anniversaire du jour n'est pas parti (T14 éteint ou "
            "jeton Beeper expiré ?). À souhaiter à la main dans le groupe du "
            "bureau ; qui : docker exec runevent86-notify "
            "python /app/anniversaires.py list --days 0"
        )
    return 1


def cmd_sync(argv: list[str]) -> int:
    dry = "--dry-run" in argv
    if not (HELLOASSO_CLIENT_ID and HELLOASSO_CLIENT_SECRET and HELLOASSO_ORG):
        print("HelloAsso non configuré (HELLOASSO_CLIENT_ID/SECRET/ORG) : rien à faire.")
        return 0

    since = season_cutoff(date.today())
    try:
        items = fetch_membership_items(_helloasso_token(), since)
    except (HelloAssoError, ValueError, KeyError) as e:
        notify._alert(f"Synchro HelloAsso des anniversaires en échec : {str(e)[:150]}")
        return 1

    synced, missing = members_from_items(items)
    print(f"# {len(items)} adhésion(s) depuis le {since:%d/%m/%Y} → "
          f"{len(synced)} personne(s) avec date de naissance, {len(missing)} sans.")
    for name in missing:
        print(f"   sans date de naissance : {name}")
    if not synced:
        # Champ mal nommé, formulaire changé… : ne pas vider la liste.
        notify._alert(
            f"Synchro HelloAsso : {len(items)} adhésion(s) lues mais aucune date "
            f"de naissance trouvée (champ « {BIRTHDATE_FIELD} »). Liste gardée."
        )
        return 1

    previous = load_people()
    before = {name_key(p["name"]): p["name"] for p in previous if p.get("source") == "helloasso"}
    after = {name_key(p["name"]): p["name"] for p in synced}
    arrived = sorted(after[k] for k in after.keys() - before.keys())
    left = sorted(before[k] for k in before.keys() - after.keys())
    for name in arrived:
        print(f"   + {name}")
    for name in left:
        print(f"   - {name}")

    if dry:
        print("\n(DRY-RUN) liste non réécrite.")
        return 0
    save_people(merge(previous, synced))
    print(f"✅ {BIRTHDAYS_PATH} réécrit.")
    # Première synchro (aucune entrée HelloAsso avant) : tout le monde serait
    # « nouveau », on n'annonce rien.
    if arrived and before:
        _note_to_self(
            "🆕 Nouvel adhérent sur HelloAsso : " + ", ".join(arrived)
            + ". Son anniversaire est pris en compte ; le scraper le "
            "reconnaîtra dès son prochain run (les adhésions HelloAsso de la "
            "saison sont fusionnées dans les membres connus).",
            f"{len(arrived)} nouvel(s) adhérent(s) sur HelloAsso, déjà pris en "
            "compte par le scraper. Noms : docker logs runevent86-notify",
        )
    return 0


def cmd_list(argv: list[str]) -> int:
    try:
        days = int(argv[argv.index("--days") + 1]) if "--days" in argv else 30
    except (IndexError, ValueError):
        print("Usage : list [--days N]", file=sys.stderr)
        return 2
    people = load_people()
    print(f"# {len(people)} personne(s) dans {BIRTHDAYS_PATH}")
    for offset in range(days + 1):
        d = date.today() + timedelta(days=offset)
        names = sorted(p["name"] for p in birthdays_on(people, d))
        if names:
            print(f"{d:%d/%m} {_WEEKDAYS[d.weekday()][:3]}. : {', '.join(names)}")
    return 0


def cmd_add(argv: list[str]) -> int:
    dm = parse_day_month(argv[1]) if len(argv) == 2 else None
    if not dm:
        print('Usage : add "Prénom Nom" JJ/MM', file=sys.stderr)
        return 2
    name = nice_name(argv[0])
    people = [p for p in load_people() if name_key(p["name"]) != name_key(name)]
    people.append({"name": name, "day": dm[0], "month": dm[1], "source": "manuel"})
    save_people(people)
    print(f"✅ {name} : {dm[0]:02d}/{dm[1]:02d}")
    return 0


def cmd_remove(argv: list[str]) -> int:
    if len(argv) != 1:
        print('Usage : remove "Prénom Nom"', file=sys.stderr)
        return 2
    people = load_people()
    kept = [p for p in people if name_key(p["name"]) != name_key(argv[0])]
    if len(kept) == len(people):
        print(f"❌ {argv[0]} absent de la liste.", file=sys.stderr)
        return 1
    save_people(kept)
    print(f"✅ {argv[0]} retiré. (Une adhésion HelloAsso le remettra à la prochaine synchro.)")
    return 0


COMMANDS = {
    "today": cmd_today,
    "sync": cmd_sync,
    "list": cmd_list,
    "add": cmd_add,
    "remove": cmd_remove,
}


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in COMMANDS:
        print(__doc__)
        return 2
    return COMMANDS[argv[0]](argv[1:])


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

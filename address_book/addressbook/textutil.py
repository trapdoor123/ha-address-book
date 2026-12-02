"""Text helpers: UK postcodes, counties, countries and people's names."""
from __future__ import annotations

import re
import unicodedata

# ---------------------------------------------------------------- postcodes
POSTCODE_RE = re.compile(
    r"\b(GIR ?0AA|[A-PR-UWYZ][A-HK-Y]?\d[A-Z\d]? ?\d[ABD-HJLNP-UW-Z]{2})\b", re.IGNORECASE
)
POSTCODE_FULL_RE = re.compile(r"^\s*" + POSTCODE_RE.pattern[2:-2] + r"\s*$", re.IGNORECASE)


def normalise_postcode(text: str) -> str:
    compact = re.sub(r"\s+", "", text or "").upper()
    if len(compact) < 5:
        return compact
    return f"{compact[:-3]} {compact[-3:]}"


def is_uk_postcode(text: str) -> bool:
    return bool(POSTCODE_FULL_RE.match(re.sub(r"\s+", " ", (text or "").strip())))


def find_postcode(text: str) -> tuple[str, str] | None:
    """Return (postcode, remaining text) if a UK postcode ends the text."""
    if not text:
        return None
    text = re.sub(r"\s+", " ", text.strip())
    m = re.search(POSTCODE_RE.pattern + r"\s*$", text, re.IGNORECASE)
    if not m:
        return None
    rest = text[: m.start()].strip(" ,")
    return normalise_postcode(m.group(1)), rest


# ----------------------------------------------------------------- counties
UK_COUNTIES = {
    c.lower() for c in """
Bedfordshire Beds Berkshire Berks Buckinghamshire Bucks Cambridgeshire Cambs Cheshire Cornwall
Cumbria Cumberland Derbyshire Devon Dorset Durham Essex Gloucestershire Glos Hampshire Hants
Herefordshire Hertfordshire Herts Huntingdonshire Kent Lancashire Lancs Leicestershire Leics
Lincolnshire Lincs Middlesex Norfolk Northamptonshire Northants Northumberland Nottinghamshire
Notts Oxfordshire Oxon Rutland Shropshire Salop Somerset Staffordshire Staffs Suffolk Surrey
Sussex Warwickshire Warks Wiltshire Wilts Worcestershire Worcs Yorkshire Yorks Merseyside
Anglesey Cardiganshire Carmarthenshire Ceredigion Clwyd Denbighshire Dyfed Flintshire Glamorgan
Gwent Gwynedd Monmouthshire Pembrokeshire Powys Aberdeenshire Angus Argyll Ayrshire Berwickshire
Dumfriesshire Fife Lanarkshire Lothian Midlothian Morayshire Perthshire Renfrewshire Stirlingshire
Antrim Armagh Down Fermanagh Londonderry Tyrone
""".split()
} | {
    c.lower() for c in [
        "East Sussex", "West Sussex", "North Yorkshire", "South Yorkshire", "West Yorkshire",
        "East Yorkshire", "East Riding of Yorkshire", "N Yorks", "W Yorks", "S Yorks", "Tyne and Wear",
        "Tyne & Wear", "West Midlands", "Greater Manchester", "Greater London", "Isle of Wight",
        "County Durham", "Co Durham", "Co. Durham", "Mid Glamorgan", "South Glamorgan",
        "West Glamorgan", "Vale of Glamorgan", "East Lothian", "West Lothian", "Scottish Borders",
        "Co Antrim", "Co Down", "Co Armagh", "Co Tyrone", "Co Fermanagh", "Co Londonderry",
        "County Antrim", "County Down", "County Armagh", "County Tyrone", "County Fermanagh",
    ]
}


def is_county(text: str) -> bool:
    return (text or "").strip().rstrip(".").lower() in UK_COUNTIES


# ---------------------------------------------------------------- countries
_UK_ALIASES = {
    "", "uk", "u k", "united kingdom", "great britain", "britain", "gb", "england", "scotland",
    "wales", "northern ireland", "jersey", "guernsey", "isle of man", "channel islands",
}

_ALIASES = {
    "usa": "United States", "us": "United States", "u s a": "United States", "u s": "United States",
    "united states": "United States", "united states of america": "United States",
    "america": "United States", "holland": "Netherlands", "the netherlands": "Netherlands",
    "eire": "Ireland", "republic of ireland": "Ireland", "ireland": "Ireland",
    "czechia": "Czech Republic", "deutschland": "Germany", "uae": "United Arab Emirates",
    "nz": "New Zealand", "espana": "Spain", "brasil": "Brazil", "russian federation": "Russia",
    "south korea": "South Korea", "korea": "South Korea", "hong kong sar": "Hong Kong",
    "g d de luxembourg": "Luxembourg", "gd de luxembourg": "Luxembourg",
    "grand duche de luxembourg": "Luxembourg", "grand duchy of luxembourg": "Luxembourg",
    "suisse": "Switzerland", "schweiz": "Switzerland", "osterreich": "Austria", "belgique": "Belgium",
    "belgie": "Belgium", "nederland": "Netherlands", "italia": "Italy", "danmark": "Denmark",
    "sverige": "Sweden", "norge": "Norway",
}

EUROPE = {
    "Albania", "Andorra", "Armenia", "Austria", "Azerbaijan", "Belarus", "Belgium",
    "Bosnia and Herzegovina", "Bulgaria", "Croatia", "Cyprus", "Czech Republic", "Denmark",
    "Estonia", "Faroe Islands", "Finland", "France", "Georgia", "Germany", "Gibraltar", "Greece",
    "Greenland", "Hungary", "Iceland", "Ireland", "Italy", "Kazakhstan", "Kosovo", "Kyrgyzstan",
    "Latvia", "Liechtenstein", "Lithuania", "Luxembourg", "Malta", "Moldova", "Monaco",
    "Montenegro", "Netherlands", "North Macedonia", "Norway", "Poland", "Portugal", "Romania",
    "Russia", "San Marino", "Serbia", "Slovakia", "Slovenia", "Spain", "Sweden", "Switzerland",
    "Tajikistan", "Turkey", "Turkmenistan", "Ukraine", "Uzbekistan", "Vatican City",
}


WORLD = {
    "United States", "Canada", "Mexico", "Australia", "New Zealand", "South Africa", "India",
    "Pakistan", "Bangladesh", "Sri Lanka", "China", "Hong Kong", "Japan", "South Korea",
    "Singapore", "Malaysia", "Thailand", "Vietnam", "Philippines", "Indonesia", "United Arab Emirates",
    "Saudi Arabia", "Qatar", "Israel", "Egypt", "Kenya", "Nigeria", "Ghana", "Brazil", "Argentina",
    "Chile", "Colombia", "Peru", "Jamaica", "Barbados", "Trinidad and Tobago", "Bermuda",
}


# Old-style European postcodes carry a country prefix, e.g. "L-8117" (Luxembourg)
POSTCODE_PREFIX_RE = re.compile(r"^(L|D|F|B|CH|A|I|E|NL|DK|S|N|P|FL|MC)-\d{3,5}\b")
_PREFIX_COUNTRY = {"L": "Luxembourg", "D": "Germany", "F": "France", "B": "Belgium", "CH": "Switzerland",
                   "A": "Austria", "I": "Italy", "E": "Spain", "NL": "Netherlands", "DK": "Denmark",
                   "S": "Sweden", "N": "Norway", "P": "Portugal", "FL": "Liechtenstein", "MC": "Monaco"}


def country_from_postcode_prefix(line: str) -> str | None:
    m = POSTCODE_PREFIX_RE.match((line or "").strip())
    return _PREFIX_COUNTRY[m.group(1)] if m else None


def is_known_country(text: str) -> bool:
    n = _norm(text)
    if not n or n in _UK_ALIASES:
        return False
    return n in _ALIASES or canonical_country(text) in EUROPE | WORLD or \
        any(_norm(c) == n for c in EUROPE | WORLD)


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-z0-9 ]", " ", text.lower())
    return re.sub(r"\s+", " ", text).strip()


def is_uk(country: str) -> bool:
    return _norm(country) in _UK_ALIASES


def canonical_country(country: str) -> str:
    """Return a canonical English country name ('United Kingdom' for UK variants)."""
    n = _norm(country)
    if n in _UK_ALIASES:
        return "United Kingdom"
    if n in _ALIASES:
        return _ALIASES[n]
    for name in EUROPE | WORLD:
        if _norm(name) == n:
            return name
    return (country or "").strip().title() if (country or "").islower() else (country or "").strip()


def validate_date_parts(day: int | None, month: int | None, year: int | None,
                        allow_month_only: bool = False) -> tuple[int | None, int | None, int | None]:
    """Validate optional (day, month, year) calendar fields; drop invalid combinations."""
    from datetime import date as _date
    if year is not None and not (1850 <= year <= 2150):
        year = None
    if month is not None and not (1 <= month <= 12):
        return None, None, year
    if day is not None:
        if month is None:
            return None, None, year
        check_year = year if year is not None else 2000  # 2000 is a leap year so 29 Feb is allowed
        try:
            _date(check_year, month, day)
        except ValueError:
            return None, None, year
    if not allow_month_only and (day is None or month is None):
        return None, None, year
    return day, month, year


def validate_iso_date(value: str | None) -> str | None:
    """Return a clean YYYY-MM-DD string if valid, else None."""
    from datetime import date as _date
    s = (value or "").strip()
    if len(s) != 10:
        return None
    try:
        return _date.fromisoformat(s).isoformat()
    except ValueError:
        return None


def country_region(country: str) -> str:
    """'uk', 'europe' or 'world' (for Royal Mail posting zones)."""
    if is_uk(country):
        return "uk"
    return "europe" if canonical_country(country) in EUROPE else "world"


def destination_countries(text: str) -> set[str]:
    """Split a Royal Mail destination cell such as 'USA & Canada' into canonical names."""
    parts = re.split(r",|&|\band\b|/", text or "")
    return {canonical_country(p.strip()) for p in parts if p.strip()}


# -------------------------------------------------------------------- names
KNOWN_TITLES = {
    "mr", "mrs", "ms", "miss", "mx", "dr", "prof", "professor", "rev", "revd", "sir", "lady",
    "lord", "master", "dame",
}
RELATIONSHIP_WORDS = {"son", "daughter", "wife", "husband", "partner", "children", "kids",
                      "family", "boyfriend", "girlfriend", "fiance", "fiancee", "baby"}
PET_WORDS = {
    "dog": "dog", "dogs": "dog", "puppy": "dog", "husky": "dog", "spaniel": "dog",
    "labrador": "dog", "terrier": "dog", "collie": "dog", "poodle": "dog", "cat": "cat",
    "cats": "cat", "kitten": "cat", "rabbit": "rabbit", "rabbits": "rabbit", "bunny": "rabbit",
    "horse": "horse", "horses": "horse", "pony": "horse", "hamster": "hamster",
    "guinea pig": "guinea pig", "guinea pigs": "guinea pig", "tortoise": "tortoise",
    "parrot": "bird", "bird": "bird", "birds": "bird", "fish": "fish",
}
AGE_IN_YEAR_RE = re.compile(r"\b(?:aged?\s*)?(\d{1,2})\s*(?:yrs?|years?(?:\s+old)?)?\s+in\s+((?:19|20)\d{2})\b",
                            re.IGNORECASE)
DECEASED_MARKERS = {"d", "dec", "deceased", "rip", "late", "died"}
PET_EMOJI = {"dog": "🐕", "cat": "🐈", "rabbit": "🐇", "horse": "🐎", "bird": "🐦", "fish": "🐟",
             "hamster": "🐹", "guinea pig": "🐹", "tortoise": "🐢"}

_NAME_RE = re.compile(r"^[A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ'’\-\.]*$")


def titles_known(title: str) -> bool:
    parts = [p.strip(" .").lower() for p in re.split(r"&|\band\b|/", title or "") if p.strip()]
    return bool(parts) and all(p in KNOWN_TITLES for p in parts)


def _looks_like_name(fragment: str) -> bool:
    words = fragment.split()
    return 1 <= len(words) <= 3 and all(_NAME_RE.match(w) for w in words)


def _person(words: list[str], default_surname: str) -> dict:
    first = words[0]
    surname = words[-1] if len(words) >= 2 else default_surname
    return {"kind": "person", "first_name": first, "surname": surname, "species": "",
            "status": "current", "notes": ""}


def _pet(name: str, species: str, default_surname: str) -> dict:
    return {"kind": "pet", "first_name": name.strip(), "surname": default_surname,
            "species": species, "status": "current", "notes": ""}


def _pet_from_text(text: str, default_surname: str) -> list[dict] | None:
    """'Dog: Rex', 'Dogs: A, B', 'Bella the Spaniel' -> pets."""
    t = text.strip()
    m = re.match(r"^([A-Za-z ]+?)\s*:\s*(.+)$", t)
    if m and m.group(1).strip().lower() in PET_WORDS:
        species = PET_WORDS[m.group(1).strip().lower()]
        names = [n.strip() for n in re.split(r",|&|\band\b", m.group(2)) if n.strip()]
        return [_pet(n, species, default_surname) for n in names]
    m = re.match(r"^(.+?)\s+the\s+([A-Za-z ]+)$", t, re.IGNORECASE)
    if m and m.group(2).strip().lower() in PET_WORDS:
        return [_pet(m.group(1).strip().title() if m.group(1).islower() else m.group(1).strip(),
                     PET_WORDS[m.group(2).strip().lower()], default_surname)]
    return None


def _split_top_level(text: str) -> list[str]:
    """Split on , & + and 'and', but not inside brackets."""
    parts, depth, buf, i = [], 0, "", 0
    while i < len(text):
        ch = text[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if depth == 0 and (ch in ",&+;" or text[i:i + 5].lower() == " and "):
            parts.append(buf)
            buf = ""
            i += 5 if text[i:i + 5].lower() == " and " else 1
            continue
        buf += ch
        i += 1
    parts.append(buf)
    return [p.strip() for p in parts if p.strip()]


def parse_members(text: str, default_surname: str = "") -> tuple[list[dict], list[str]]:
    """Best-effort parse of a free-text list of family members.

    Returns (members, issues). Never raises; anything it cannot place is
    reported as an issue (the caller keeps the original text in the notes).
    """
    members: list[dict] = []
    issues: list[str] = []
    if not text or not str(text).strip():
        return members, issues

    for frag in _split_top_level(str(text)):
        brackets = re.findall(r"\(([^)]*)\)", frag)
        main = re.sub(r"\([^)]*\)", " ", frag)
        main = re.sub(r"\s+", " ", main).strip()
        # "Kath(erine)" -> name extension written in brackets
        ext = re.match(r"^([A-Za-z]+)\(([a-z]{2,})\)$", frag.strip())
        if ext and ext.group(2) in DECEASED_MARKERS:
            ext = None

        if not main:
            # A fragment that is entirely in brackets: "(Dog: Rex)", "(Tom)", "(Son)"
            inner = brackets[0].strip() if brackets else ""
            pets = _pet_from_text(inner, default_surname)
            if pets:
                members.extend(pets)
            elif inner.lower() in RELATIONSHIP_WORDS:
                issues.append(f"'({inner})' mentions someone without a name")
            elif _looks_like_name(inner):
                p = _person(inner.split(), default_surname)
                p["notes"] = "Shown in brackets in the spreadsheet"
                members.append(p)
                issues.append(f"'({inner})' was in brackets: check whether they live here")
            elif inner:
                issues.append(f"Couldn't place '({inner})'")
            continue

        pets = _pet_from_text(main, default_surname)
        if pets:
            members.extend(pets)
            continue
        if main.lower() in RELATIONSHIP_WORDS or main.lower().endswith(" family"):
            issues.append(f"'{main}' isn't a name")
            continue
        if not _looks_like_name(main):
            issues.append(f"Couldn't place '{frag}'")
            continue

        person = _person(main.split(), default_surname)
        if ext:
            person["first_name"] = ext.group(1)
            person["notes"] = f"Full name: {ext.group(1)}{ext.group(2)}"
            members.append(person)
            continue
        notes, extras = [], []
        expanded = []
        for b in brackets:
            parts = [x.strip().lower().strip(".") for x in b.split(",")]
            if len(parts) > 1 and all(x in DECEASED_MARKERS or x in PET_WORDS or x in ("moved out", "moved")
                                      for x in parts):
                expanded.extend(parts)
            else:
                expanded.append(b)
        for inner in (b.strip() for b in expanded):
            low = inner.lower().strip(" .")
            age = AGE_IN_YEAR_RE.search(inner)
            if age:
                # "11 in 2018": keep the note and estimate the birth year (may be a year out)
                years, year = int(age.group(1)), int(age.group(2))
                person["bday_year"] = year - years
                notes.append(f"Age {years} in {year}; born about {year - years}")
                continue
            if low in DECEASED_MARKERS:
                person["status"] = "deceased"
                continue
            if low in ("moved out", "moved"):
                person["status"] = "moved_out"
                continue
            if low in PET_WORDS:
                person.update(kind="pet", species=PET_WORDS[low], surname=default_surname)
                continue
            pets = _pet_from_text(inner, default_surname)
            if pets:
                extras.extend(pets)
                continue
            m = re.match(r"^d\.?\s+([A-Z][a-z]+)$", inner)
            if m:
                extra = _person([m.group(1)], default_surname)
                extra["status"] = "deceased"
                extras.append(extra)
                issues.append(f"Read '({inner})' as {m.group(1)}, passed away: please check")
                continue
            if inner.startswith(",") or inner.startswith("&") and low not in ("& family",):
                for n in _split_top_level(inner):
                    if _looks_like_name(n):
                        extra = _person(n.split(), default_surname)
                        extra["notes"] = "Shown in brackets in the spreadsheet"
                        extras.append(extra)
                issues.append(f"'({inner})' was in brackets: check whether they live here")
                continue
            if low in ("& family", "and family", "family"):
                notes.append("and family")
                continue
            if "," in inner and "£" not in inner:
                issues.append(f"'{main} ({inner})': names in brackets kept as a note")
            notes.append(inner)
        person["notes"] = "; ".join(notes)
        members.append(person)
        members.extend(extras)
    _order_people_first(members)
    return members, issues


def _order_people_first(members: list[dict]) -> None:
    people = [m for m in members if m["kind"] == "person"]
    pets = [m for m in members if m["kind"] == "pet"]
    members[:] = people + pets


def format_members(members: list[dict], household_surname: str = "") -> str:
    """Inverse of parse_members, for editing: 'Tom, Ann, Walter (d), Rex (dog)'."""
    out = []
    for m in members:
        name = m["first_name"]
        if m["kind"] == "person" and m.get("surname") and m["surname"] != household_surname:
            name += f" {m['surname']}"
        extras = []
        if m["kind"] == "pet":
            extras.append(m.get("species") or "pet")
        if m.get("status") == "deceased":
            extras.append("d")
        elif m.get("status") == "moved_out":
            extras.append("moved out")
        if m.get("notes"):
            extras.append(m["notes"].replace("(", "").replace(")", ""))
        out.append(name + "".join(f" ({e})" for e in extras))
    return ", ".join(out)


def full_name(member: dict, with_title: bool = False) -> str:
    parts = []
    if with_title and member.get("title"):
        parts.append(member["title"])
    parts.append(member.get("first_name") or "")
    if member.get("kind", "person") == "person" and member.get("surname"):
        parts.append(member["surname"])
    return " ".join(p for p in parts if p).strip()


def join_names(names: list[str]) -> str:
    names = [n for n in names if n]
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + " & " + names[-1]


def greeting_names(members: list[dict]) -> str:
    """'John, Sarah, Ben & Rex 🐕' from current people and pets."""
    current = [m for m in members if m.get("status", "current") == "current" and not m.get("deleted_at")]
    out = [m["first_name"] for m in current if m["kind"] == "person"]
    for m in current:
        if m["kind"] == "pet":
            out.append(f"{m['first_name']} {PET_EMOJI.get(m.get('species') or '', '🐾')}")
    return join_names(out)


def display_name_for(surname: str, members: list[dict], fallback: str = "") -> str:
    people = [m["first_name"] for m in members if m["kind"] == "person" and m["status"] == "current"]
    names = join_names(people[:3]) + ("…" if len(people) > 3 else "")
    if surname and names:
        return f"{surname} ({names})"
    return surname or names or fallback or "Unnamed household"


def _initial(p: dict) -> str:
    return (p.get("first_name") or "")[:1].upper()


def _tidy_title(t: str) -> str:
    t = (t or "").strip().rstrip(".")
    return {"mr": "Mr", "mrs": "Mrs", "ms": "Ms", "miss": "Miss", "mx": "Mx", "dr": "Dr", "prof": "Prof",
            "rev": "Rev", "revd": "Revd"}.get(t.lower(), t[:1].upper() + t[1:] if t else "")


def titles_in(label: str) -> list[str]:
    """Titles used in an envelope name, in order: 'Mr & Mrs P Jones' -> ['Mr', 'Mrs']."""
    return [_tidy_title(w) for w in re.findall(r"[A-Za-z]+", label or "") if w.lower() in KNOWN_TITLES]


def envelope_people(members: list[dict], couple_ids: set[int] | None = None) -> tuple[list[dict], list[dict]]:
    """Who goes on the envelope (one or two people), and everyone else living there.

    A recorded couple comes first; otherwise people with titles (most likely the
    adults), otherwise the first two people listed.
    """
    people = [m for m in members
              if m["kind"] == "person" and m.get("status", "current") == "current" and not m.get("deleted_at")]
    if couple_ids:
        couple = [p for p in people if p["id"] in couple_ids]
        if len(couple) == 2:
            return couple, [p for p in people if p not in couple]
    if len(people) <= 2:
        return people, []
    titled = [p for p in people if p.get("title")]
    lead = titled[:2] if titled else people[:2]
    return lead, [p for p in people if p not in lead]


def _fill_titles(lead: list[dict], current_label: str) -> list[str]:
    """Each lead person's title, borrowing from the current envelope name where one is missing."""
    titles = [_tidy_title(p.get("title") or "") for p in lead]
    spare = titles_in(current_label)
    for t in titles:
        if t in spare:
            spare.remove(t)
    if len(lead) == 1 and not titles[0] and len(spare) == 1:
        titles[0] = spare[0]
    elif len(lead) == 2 and titles.count("") == 1 and len(spare) == 1:
        titles[titles.index("")] = spare[0]
    elif len(lead) == 2 and titles == ["", ""] and sorted(spare) == ["Mr", "Mrs"]:
        # "Mr & Mrs P Jones": the Mr is the one whose initial is on the envelope.
        initials = re.findall(r"\b([A-Z])\b", current_label or "")
        for i, p in enumerate(lead):
            if initials and _initial(p) == initials[0] and _initial(lead[1 - i]) != initials[0]:
                titles[i], titles[1 - i] = "Mr", "Mrs"
    return titles


def suggest_label_names(surname: str, members: list[dict], current_label: str = "",
                        couple_ids: set[int] | None = None) -> list[str]:
    """A few envelope names for the people living in a household, formal first.

    The formal version ("Mr T Jones", "Mr & Mrs T Jones") needs titles: the
    people's own, or ones read from the current envelope name.
    """
    lead, others = envelope_people(members, couple_ids)
    out: list[str] = []
    family = bool(others)
    if len(lead) == 1:
        p = lead[0]
        sn = p.get("surname") or surname
        (t,) = _fill_titles(lead, current_label)
        if t:
            out.append(f"{t} {_initial(p)} {sn}" + (" & family" if family else ""))
            out.append(f"{t} {p['first_name']} {sn}")
        out.append(f"{p['first_name']} {sn}")
        if family:
            out.append(f"{p['first_name']} {sn} & family")
    elif len(lead) == 2:
        a, b = lead
        sa, sb = a.get("surname") or surname, b.get("surname") or surname
        ta, tb = _fill_titles(lead, current_label)
        same = sa.lower() == sb.lower()
        if ta and tb:
            if same and {ta, tb} == {"Mr", "Mrs"}:
                mr = a if ta == "Mr" else b
                out.append(f"Mr & Mrs {_initial(mr)} {sa}" + (" & family" if family else ""))
                if family:
                    out.append(f"Mr & Mrs {_initial(mr)} {sa}")
                if tb == "Mr":  # the usual order: "Mr B & Mrs G Lark"
                    a, b, ta, tb = b, a, tb, ta
            if same:
                out.append(f"{ta} {_initial(a)} & {tb} {_initial(b)} {sa}")
            else:
                out.append(f"{ta} {_initial(a)} {sa} & {tb} {_initial(b)} {sb}")
        if same:
            out.append(f"{a['first_name']} & {b['first_name']} {sa}")
        else:
            out.append(f"{a['first_name']} {sa} & {b['first_name']} {sb}")
        if family:
            if same and sa:
                out.append(f"The {sa} Family")
            out.append(f"{a['first_name']} & {b['first_name']}{' ' + sa if same else ''} & family")
    if not lead and surname:
        out.append(f"The {surname} Family")
    seen, result = set(), []
    for s in out:
        s = re.sub(r"\s+", " ", s).strip()
        if s and s != current_label and s.lower() not in seen:
            seen.add(s.lower())
            result.append(s)
    return result


def missing_titles(members: list[dict], current_label: str = "", couple_ids: set[int] | None = None) -> list[dict]:
    """Envelope people with no title (even after borrowing from the envelope name), so no formal version."""
    lead, _ = envelope_people(members, couple_ids)
    titles = _fill_titles(lead, current_label) if lead else []
    return [p for p, t in zip(lead, titles) if not t]


def envelope_names_unknown(current_label: str, members: list[dict]) -> bool:
    """True when the current envelope name seems to be about people who aren't listed as living
    there (e.g. an imported 'Mr & Mrs P Jones' whose family list only has the children)."""
    words = [w for w in re.findall(r"[A-Za-z]+", current_label or "") if w.lower() not in KNOWN_TITLES]
    if len(words) < 2:
        return False
    names = {w.lower() for w in words[:-1]}  # the last word is the surname
    people = [m for m in members if m["kind"] == "person" and m.get("status", "current") == "current"
              and not m.get("deleted_at")]
    if not people or not names:
        return False
    firsts = {(m.get("first_name") or "").lower() for m in people}
    initials = {f[:1] for f in firsts if f}
    return not any(n in firsts or (len(n) == 1 and n in initials) for n in names)

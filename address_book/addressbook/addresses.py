"""Countries, how each lays out the last lines of an address, and splitting a
pasted one-line address (e.g. copied from Google Maps) into fields."""
from __future__ import annotations

import re

from .textutil import _ALIASES, _norm, canonical_country, find_postcode, is_county, is_uk, is_uk_postcode, \
    normalise_postcode

COUNTRIES = [
    "United Kingdom", "Afghanistan", "Albania", "Algeria", "Andorra", "Angola", "Anguilla",
    "Antigua and Barbuda", "Argentina", "Armenia", "Aruba", "Australia", "Austria", "Azerbaijan", "Bahamas",
    "Bahrain", "Bangladesh", "Barbados", "Belarus", "Belgium", "Belize", "Benin", "Bermuda", "Bhutan",
    "Bolivia", "Bosnia and Herzegovina", "Botswana", "Brazil", "British Virgin Islands", "Brunei", "Bulgaria",
    "Burkina Faso", "Burundi", "Cambodia", "Cameroon", "Canada", "Cape Verde", "Cayman Islands",
    "Central African Republic", "Chad", "Chile", "China", "Colombia", "Comoros", "Congo", "Cook Islands",
    "Costa Rica", "Croatia", "Cuba", "Curaçao", "Cyprus", "Czech Republic", "Democratic Republic of the Congo",
    "Denmark", "Djibouti", "Dominica", "Dominican Republic", "Ecuador", "Egypt", "El Salvador",
    "Equatorial Guinea", "Eritrea", "Estonia", "Eswatini", "Ethiopia", "Falkland Islands", "Faroe Islands",
    "Fiji", "Finland", "France", "French Polynesia", "Gabon", "Gambia", "Georgia", "Germany", "Ghana",
    "Gibraltar", "Greece", "Greenland", "Grenada", "Guadeloupe", "Guatemala", "Guinea", "Guinea-Bissau",
    "Guyana", "Haiti", "Honduras", "Hong Kong", "Hungary", "Iceland", "India", "Indonesia", "Iran", "Iraq",
    "Ireland", "Israel", "Italy", "Ivory Coast", "Jamaica", "Japan", "Jordan", "Kazakhstan", "Kenya",
    "Kiribati", "Kosovo", "Kuwait", "Kyrgyzstan", "Laos", "Latvia", "Lebanon", "Lesotho", "Liberia", "Libya",
    "Liechtenstein", "Lithuania", "Luxembourg", "Macao", "Madagascar", "Malawi", "Malaysia", "Maldives",
    "Mali", "Malta", "Marshall Islands", "Martinique", "Mauritania", "Mauritius", "Mexico", "Micronesia",
    "Moldova", "Monaco", "Mongolia", "Montenegro", "Montserrat", "Morocco", "Mozambique", "Myanmar",
    "Namibia", "Nauru", "Nepal", "Netherlands", "New Caledonia", "New Zealand", "Nicaragua", "Niger",
    "Nigeria", "North Macedonia", "Norway", "Oman", "Pakistan", "Palau", "Palestine", "Panama",
    "Papua New Guinea", "Paraguay", "Peru", "Philippines", "Pitcairn Islands", "Poland", "Portugal",
    "Puerto Rico", "Qatar", "Réunion", "Romania", "Russia", "Rwanda", "Saint Helena", "Saint Kitts and Nevis",
    "Saint Lucia", "Saint Vincent and the Grenadines", "Samoa", "San Marino", "São Tomé and Príncipe",
    "Saudi Arabia", "Senegal", "Serbia", "Seychelles", "Sierra Leone", "Singapore", "Slovakia", "Slovenia",
    "Solomon Islands", "Somalia", "South Africa", "South Korea", "South Sudan", "Spain", "Sri Lanka", "Sudan",
    "Suriname", "Sweden", "Switzerland", "Syria", "Taiwan", "Tajikistan", "Tanzania", "Thailand",
    "Timor-Leste", "Togo", "Tonga", "Trinidad and Tobago", "Tunisia", "Turkey", "Turkmenistan",
    "Turks and Caicos Islands", "Tuvalu", "Uganda", "Ukraine", "United Arab Emirates", "United States",
    "Uruguay", "Uzbekistan", "Vanuatu", "Vatican City", "Venezuela", "Vietnam", "Yemen", "Zambia", "Zimbabwe",
]
_BY_NORM = {_norm(c): c for c in COUNTRIES}

# Town, state/province and postcode on one line, state always printed: "Springfield IL 62701"
TOWN_REGION_POSTCODE = {"United States", "Canada", "Australia"}
# Postcode before the town: "8117 Bridel", "1012 JS Amsterdam"
POSTCODE_TOWN = {
    "Andorra", "Austria", "Belgium", "Bulgaria", "Croatia", "Czech Republic", "Denmark", "Estonia", "Finland",
    "France", "Germany", "Greece", "Hungary", "Iceland", "Italy", "Liechtenstein", "Lithuania", "Luxembourg",
    "Monaco", "Netherlands", "Norway", "Poland", "Portugal", "Romania", "San Marino", "Slovakia", "Slovenia",
    "Spain", "Sweden", "Switzerland", "Turkey", "Vatican City",
}

US_STATES = set("""AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ
NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY PR GU VI AS MP""".split())


def country_name(text: str) -> str:
    """Canonical name for a country the user typed; '' for the UK; unchanged if unknown."""
    text = (text or "").strip()
    if is_uk(text):
        return ""
    n = _norm(text)
    if n in _BY_NORM:
        return _BY_NORM[n]
    if n in _ALIASES:
        return _ALIASES[n]
    return canonical_country(text)


def is_country(text: str) -> bool:
    n = _norm(text)
    return bool(n) and (is_uk(text) or n in _BY_NORM or n in _ALIASES)


# ------------------------------------------------------------- label lines
def last_lines(addr: dict, include_county: bool = True) -> list[str]:
    """Town, county/state and postcode as they should appear for the address's country."""
    country = country_name(addr.get("country", ""))
    town, county, pc = (addr.get(f, "").strip() for f in ("town", "county", "postcode"))
    if country in TOWN_REGION_POSTCODE:
        return [" ".join(p for p in (town, county, pc) if p)]
    if country in POSTCODE_TOWN:
        return [" ".join(p for p in (pc, town) if p), county]
    if country:  # elsewhere abroad: keep the region, it's often needed
        return [town, county, pc]
    return [town, county if include_county else "", pc]


# ---------------------------------------------------------- paste to split
_NA_RE = re.compile(r"^(?P<town>.*?)\s*\b(?P<region>[A-Z]{2,3})\.?\s+"
                    r"(?P<pc>\d{5}(?:-\d{4})?|[A-Z]\d[A-Z]\s?\d[A-Z]\d|\d{4})$")
_EU_RE = re.compile(r"^(?P<pc>[A-Z]{1,2}-\d{3,5}|\d{4}-\d{3}|\d{2}-\d{3}|\d{3}\s\d{2}|\d{4,5}(?:\s?[A-Z]{2}(?=\s))?)"
                    r"\s+(?P<town>[^\d].*)$")


_POSTCODE_ONLY_RE = re.compile(r"^(?=.*\d)[A-Z0-9]{2,5}(?:[ -][A-Z0-9]{2,5})?$")
_TOWN_POSTCODE_RE = re.compile(r"^(?P<town>.*\D)\s+(?P<pc>\d{3,6}(?:-\d{3,4})?)$")


def _take_town(segs: list[str]) -> str:
    """The last remaining part is the town, unless it's all that's left and looks like a street."""
    if not segs or (len(segs) == 1 and segs[0][:1].isdigit()):
        return ""
    return segs.pop()


def _blank() -> dict:
    return {f: "" for f in ("line1", "line2", "line3", "line4", "town", "county", "postcode", "country")}


def _fill_lines(addr: dict, lines: list[str]) -> None:
    if len(lines) > 4:
        lines = lines[:3] + [", ".join(lines[3:])]
    for i, line in enumerate(lines):
        addr[f"line{i + 1}"] = line


def split_one_line(text: str) -> dict:
    """Turn '10 High St, Leeds LS6 3AA, UK' (or a pasted multi-line address) into address fields."""
    segs = [s.strip(" .") for s in re.split(r"[,\n;]+", text or "") if s.strip(" .")]
    addr = _blank()
    if not segs:
        return addr
    if len(segs) > 1 and is_country(segs[-1]):
        addr["country"] = country_name(segs.pop())
    country = addr["country"]

    # North America and Australia: "Mountain View, CA 94043" or "Sydney NSW 2000"
    m = _NA_RE.match(segs[-1])
    if m and (country in TOWN_REGION_POSTCODE or (not country and m.group("region") in US_STATES
                                                   and re.fullmatch(r"\d{5}(-\d{4})?", m.group("pc")))):
        addr["country"] = country or "United States"
        segs.pop()
        addr["county"], addr["postcode"] = m.group("region"), m.group("pc")
        addr["town"] = m.group("town").strip() or _take_town(segs)
        _fill_lines(addr, segs)
        return addr

    # Continental Europe: "8117 Bridel", "L-8117 Bridel", "1012 JS Amsterdam"
    if country in POSTCODE_TOWN or (not country and re.match(r"^[A-Z]{1,2}-\d", segs[-1])):
        for i in range(len(segs) - 1, 0, -1):
            m = _EU_RE.match(segs[i])
            if m:
                addr["postcode"], addr["town"] = m.group("pc"), m.group("town").strip()
                after = segs[i + 1:]
                if after:
                    addr["county"] = ", ".join(after)
                _fill_lines(addr, segs[:i])
                if not country:
                    from .textutil import country_from_postcode_prefix
                    addr["country"] = country_from_postcode_prefix(addr["postcode"]) or ""
                return addr

    if country:
        # Somewhere else abroad: a postcode on its own ("D02 X285") or after the
        # town ("Auckland 1010"); the part before it is the town.
        if len(segs) > 1 and _POSTCODE_ONLY_RE.match(segs[-1]):
            addr["postcode"] = segs.pop()
        elif (m := _TOWN_POSTCODE_RE.match(segs[-1])) and len(segs) > 1:
            segs[-1], addr["postcode"] = m.group("town"), m.group("pc")
        addr["town"] = _take_town(segs)
        _fill_lines(addr, segs)
        return addr

    # UK: the postcode ends one of the parts, usually after the town ("Leeds LS6 3AA")
    for i in range(len(segs) - 1, -1, -1):
        if is_uk_postcode(segs[i]):
            addr["postcode"] = normalise_postcode(segs.pop(i))
            break
        found = find_postcode(segs[i])
        if found:
            addr["postcode"], rest = found
            if rest:
                segs[i] = rest
            else:
                segs.pop(i)
            break
    if len(segs) >= 3 and is_county(segs[-1]):
        addr["county"] = segs.pop()
    if len(segs) >= 2:
        addr["town"] = segs.pop()
    _fill_lines(addr, segs)
    return addr


def maps_url(addr: dict | None) -> str:
    """A Google Maps search link for a complete-looking address ('' if it's too thin to find)."""
    from urllib.parse import quote_plus
    if not addr or not (addr.get("line1") or "").strip():
        return ""
    if not ((addr.get("postcode") or "").strip() or (addr.get("town") or "").strip()):
        return ""
    parts = [addr.get(f, "") for f in ("line1", "line2", "line3", "line4", "town", "county", "postcode")]
    country = country_name(addr.get("country", "")) or "United Kingdom"
    query = ", ".join(p.strip() for p in parts + [country] if p and p.strip())
    return "https://www.google.com/maps/search/?api=1&query=" + quote_plus(query)

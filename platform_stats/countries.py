"""Reading the countries copied from Umami (or typed in) into country codes.

One country per line: a name or a two-letter code, then the number of
visitors (a percentage column after it, as Umami shows, is ignored). Commas or tabs between the two (copying Umami's Countries table
gives tabs), an optional header line, blank lines, surrounding spaces and
thousands separators inside quotes ("1,234") are all accepted. Names are
matched without regard to case, accents or punctuation, using pycountry plus
the aliases below.
"""
import csv
import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache

import pycountry

# Names Umami (which uses the browser's own country names) and people
# commonly use that pycountry doesn't know.
ALIASES = {
    "US": ["United States", "USA", "US", "United States of America", "America"],
    "GB": ["United Kingdom", "UK", "Great Britain", "Britain"],
    "CI": ["Côte d'Ivoire", "Ivory Coast"],
    "CD": ["Democratic Republic of the Congo", "DR Congo", "DRC", "Congo (Kinshasa)", "Congo - Kinshasa"],
    "CG": ["Republic of the Congo", "Congo (Brazzaville)", "Congo - Brazzaville", "Congo Republic"],
    "RU": ["Russia"],
    "KR": ["South Korea", "Korea", "Republic of Korea"],
    "KP": ["North Korea"],
    "IR": ["Iran"],
    "VN": ["Vietnam"],
    "TZ": ["Tanzania"],
    "TR": ["Türkiye", "Turkey"],
    "CZ": ["Czechia", "Czech Republic"],
    "SZ": ["Eswatini", "Swaziland"],
    "PS": ["Palestine", "Palestinian Territories"],
    "MM": ["Myanmar (Burma)", "Burma"],
    "HK": ["Hong Kong SAR China"],
    "MO": ["Macao SAR China", "Macau"],
    "MK": ["Macedonia", "North Macedonia"],
    "CV": ["Cape Verde"],
    "VA": ["Vatican City"],
    "FM": ["Micronesia"],
}


def normalise(text):
    """Lower case, no accents, no punctuation, single spaces, no leading 'the'."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).casefold()
    text = text.replace("&", " and ").replace("'", "").replace("\u2019", "")
    text = re.sub(r"[^\w\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"^the ", "", text)
    text = re.sub(r"^st ", "saint ", text)
    return text


@lru_cache(maxsize=1)
def name_index():
    index = {}

    def add(name, code):
        if name:
            index.setdefault(normalise(name), code)

    for country in pycountry.countries:
        code = country.alpha_2
        for attribute in ("name", "official_name", "common_name"):
            name = getattr(country, attribute, None)
            add(name, code)
            if name and ", " in name:  # "Congo, The Democratic Republic of the" -> "The Democratic Republic of the Congo"
                head, tail = name.split(", ", 1)
                add(f"{tail} {head}", code)
    for code, names in ALIASES.items():
        for name in names:
            index[normalise(name)] = code
    return index


def to_code(value):
    """The ISO 3166-1 alpha-2 code for a name or code, or None."""
    value = value.strip()
    if len(value) == 2 and value.isalpha():
        country = pycountry.countries.get(alpha_2=value.upper())
        if country:
            return country.alpha_2
    return name_index().get(normalise(value))


def country_name(code):
    country = pycountry.countries.get(alpha_2=code)
    if country is None:
        return code
    return getattr(country, "common_name", None) or country.name


@dataclass
class Row:
    line: int
    code: str
    visitors: int
    given: str


@dataclass
class Problem:
    line: int
    text: str
    reason: str
    visitors: int | None = None  # when the number could be read, to show what is left out


@dataclass
class Parsed:
    rows: list = field(default_factory=list)
    problems: list = field(default_factory=list)  # can be left out
    duplicates: list = field(default_factory=list)  # always an error: (code, [lines])

    @property
    def total_visitors(self):
        return sum(row.visitors for row in self.rows)

    def canonical_text(self):
        """The accepted rows as 'CODE,visitors' lines, to carry to the next step."""
        return "\n".join(f"{row.code},{row.visitors}" for row in self.rows)


def read_number(text):
    text = text.strip().replace(",", "").replace(" ", "").replace("\u00a0", "").replace("\u202f", "")
    if not re.fullmatch(r"\d+", text):
        return None
    return int(text)


def split_line(line):
    delimiter = "\t" if "\t" in line else ","
    fields = next(csv.reader([line], delimiter=delimiter, skipinitialspace=True), [])
    return [value.strip() for value in fields]


def parse(text):
    parsed = Parsed()
    seen = {}
    first = True
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        fields = [value for value in split_line(line) if value != ""]
        is_first, first = first, False
        if len(fields) < 2:
            parsed.problems.append(Problem(number, line, "Expected a country, then the number of visitors."))
            continue
        name, count = fields[0], fields[1]
        visitors = read_number(count)
        code = to_code(name)
        if visitors is None:
            if is_first and code is None:
                continue  # a header line, such as "Country,Visitors"
            parsed.problems.append(Problem(number, line, f"'{count}' isn't a whole number of visitors."))
            continue
        if len(fields) > 2 and not all(re.fullmatch(r"\d+(\.\d+)?\s*%", extra) for extra in fields[2:]):
            parsed.problems.append(Problem(number, line, "Too many columns: give only a country and a number.",
                                           visitors))
            continue
        if code is None:
            parsed.problems.append(Problem(number, line, f"We don't recognise the country '{name}'.", visitors))
            continue
        if code in seen:
            seen[code].append(number)
            continue
        seen[code] = [number]
        parsed.rows.append(Row(number, code, visitors, name))
    parsed.duplicates = [(code, lines) for code, lines in seen.items() if len(lines) > 1]
    return parsed

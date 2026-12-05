"""Countries and places from job boards' free-text location strings.

Boards write "New York, NY (HQ), Remote (US)", "US-CA-Menlo Park", "Zurich, Zürich, Switzerland" or just
"Mumbai / Bangalore". This reads them with a small table of countries, states and cities. Two-letter codes are the
trap ("Indianapolis, IN" is Indiana, not India), so a code is read in context: first as the country of the city just
before it, then as a US state after a place name, and only then as a country code.
"""
from __future__ import annotations

import re
import unicodedata

COUNTRIES = {
    "IN": ("India", "india|bharat"), "US": ("United States", "united states(?: of america)?|usa|u\\.s\\.a?\\.?"),
    "GB": ("United Kingdom", "united kingdom|uk|great britain|england|scotland|wales"),
    "CH": ("Switzerland", "switzerland|schweiz|suisse"), "DE": ("Germany", "germany|deutschland"),
    "CA": ("Canada", "canada"), "IE": ("Ireland", "ireland"), "FR": ("France", "france"),
    "NL": ("Netherlands", "netherlands|nederland|holland"), "SG": ("Singapore", "singapore"),
    "JP": ("Japan", "japan"), "KR": ("South Korea", "south korea|korea"), "CN": ("China", "china"),
    "HK": ("Hong Kong", "hong kong"), "TW": ("Taiwan", "taiwan"), "AU": ("Australia", "australia"),
    "NZ": ("New Zealand", "new zealand"), "ES": ("Spain", "spain|españa"), "IT": ("Italy", "italy|italia"),
    "SE": ("Sweden", "sweden"), "NO": ("Norway", "norway"), "DK": ("Denmark", "denmark"),
    "FI": ("Finland", "finland"), "PL": ("Poland", "poland"), "PT": ("Portugal", "portugal"),
    "AT": ("Austria", "austria|österreich"), "BE": ("Belgium", "belgium"), "LU": ("Luxembourg", "luxembourg"),
    "RS": ("Serbia", "serbia"), "SI": ("Slovenia", "slovenia"), "CZ": ("Czechia", "czech republic|czechia"),
    "RO": ("Romania", "romania"), "HU": ("Hungary", "hungary"), "GR": ("Greece", "greece"),
    "EE": ("Estonia", "estonia"), "LT": ("Lithuania", "lithuania"), "LV": ("Latvia", "latvia"),
    "UA": ("Ukraine", "ukraine"), "TR": ("Turkey", "turkey|türkiye"), "IL": ("Israel", "israel"),
    "AE": ("United Arab Emirates", "united arab emirates|uae"), "SA": ("Saudi Arabia", "saudi arabia"),
    "QA": ("Qatar", "qatar"), "EG": ("Egypt", "egypt"), "ZA": ("South Africa", "south africa"),
    "NG": ("Nigeria", "nigeria"), "KE": ("Kenya", "kenya"), "BR": ("Brazil", "brazil|brasil"),
    "MX": ("Mexico", "mexico|méxico"), "AR": ("Argentina", "argentina"), "CL": ("Chile", "chile"),
    "CO": ("Colombia", "colombia"), "PE": ("Peru", "peru"), "PH": ("Philippines", "philippines"),
    "ID": ("Indonesia", "indonesia"), "MY": ("Malaysia", "malaysia"), "TH": ("Thailand", "thailand"),
    "VN": ("Vietnam", "vietnam|viet nam"), "BD": ("Bangladesh", "bangladesh"), "LK": ("Sri Lanka", "sri lanka"),
    "NP": ("Nepal", "nepal"), "PK": ("Pakistan", "pakistan"), "MT": ("Malta", "malta"), "CY": ("Cyprus", "cyprus"),
    "IS": ("Iceland", "iceland"), "BG": ("Bulgaria", "bulgaria"), "HR": ("Croatia", "croatia"),
    "SK": ("Slovakia", "slovakia"),
}

US_STATES = dict(zip(
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR "
    "PA RI SC SD TN TX UT VT VA WA WV WI WY DC".split(),
    ["alabama", "alaska", "arizona", "arkansas", "california", "colorado", "connecticut", "delaware", "florida",
     "georgia", "hawaii", "idaho", "illinois", "indiana", "iowa", "kansas", "kentucky", "louisiana", "maine",
     "maryland", "massachusetts", "michigan", "minnesota", "mississippi", "missouri", "montana", "nebraska",
     "nevada", "new hampshire", "new jersey", "new mexico", "new york", "north carolina", "north dakota", "ohio",
     "oklahoma", "oregon", "pennsylvania", "rhode island", "south carolina", "south dakota", "tennessee", "texas",
     "utah", "vermont", "virginia", "washington", "west virginia", "wisconsin", "wyoming", "district of columbia"]))
STATE_NAMES = set(US_STATES.values())
PROVINCES = {"on", "bc", "qc", "ab", "ontario", "british columbia", "quebec", "alberta"}     # Canada

# canonical city -> (country, other spellings)
_C = """
Bengaluru IN bangalore; Hyderabad IN; Pune IN; Mumbai IN bombay; Delhi IN new delhi; Gurugram IN gurgaon; Noida IN;
Chennai IN madras; Kolkata IN calcutta; Bhubaneswar IN; Ahmedabad IN; Jaipur IN; Kochi IN cochin; Chandigarh IN;
Indore IN; Coimbatore IN; GIFT City IN;
New York US new york city|nyc; San Francisco US south san francisco; Mountain View US; San Mateo US; Foster City US;
Sunnyvale US; Palo Alto US; Menlo Park US; Santa Clara US; San Jose US; Redwood City US; Cupertino US; Oakland US;
Hayward US; San Diego US; Los Angeles US; Seattle US; Bellevue US; Boston US; Cambridge MA US; Chicago US; Austin US;
Dallas US; Houston US; Westlake US; Denver US; Boulder US; Atlanta US; Miami US; West Palm Beach US; Lake Mary US;
Washington DC US washington d.c.|washington, d.c.|washington, dc; Pittsburgh US; Philadelphia US; Stamford US;
Nashville US; Phoenix US; Honolulu US; Indianapolis US; Ann Arbor US; Detroit US; Columbus US; Raleigh US;
Salt Lake City US; Portland US; Minneapolis US; Charlotte US; St. Louis US;
London GB; Manchester GB; Bristol GB; Leeds GB; Edinburgh GB; Cambridge GB; Oxford GB;
Zurich CH zürich; Zug CH steinhausen; Bern CH berne; Basel CH; Geneva CH genf|genève; Lausanne CH; Luzern CH lucerne;
Thun CH; Verbier CH;
Munich DE münchen|muenchen; Berlin DE; Hamburg DE; Frankfurt DE; Cologne DE köln; Stuttgart DE; Dusseldorf DE düsseldorf;
Heidelberg DE; Dresden DE; Leipzig DE; Aachen DE; Ulm DE; Bremen DE; Kassel DE; Wurzburg DE würzburg; Hannover DE hanover;
Nuremberg DE nürnberg; Karlsruhe DE; Bonn DE; Mannheim DE; Bielefeld DE; Hildesheim DE; Magdeburg DE; Burghausen DE;
Paris FR; Bordeaux FR; Lyon FR; Toulouse FR; Grenoble FR; Nantes FR; Lille FR; Orly FR; Le Havre FR; Ecully FR; Ales FR alès;
Amsterdam NL; Rotterdam NL; Utrecht NL; The Hague NL den haag; Eindhoven NL; Amersfoort NL; Gouda NL;
Dublin IE; Cork IE; Toronto CA; Vancouver CA; Montreal CA montréal; Ottawa CA; Waterloo CA; Longueuil CA;
Singapore SG; Hong Kong HK; Shanghai CN; Beijing CN; Shenzhen CN; Tokyo JP; Seoul KR; Taipei TW;
Sydney AU; Melbourne AU; Madrid ES; Barcelona ES; Milan IT milano; Rome IT; Stockholm SE; Oslo NO; Copenhagen DK;
Aarhus DK; Helsinki FI; Tampere FI; Warsaw PL warszawa; Krakow PL kraków; Lisbon PT; Porto PT; Vienna AT wien;
Brussels BE; Belgrade RS; Ljubljana SI; Prague CZ; Bucharest RO; Budapest HU; Athens GR; Tallinn EE; Vilnius LT;
Tel Aviv IL; Dubai AE; Abu Dhabi AE; Riyadh SA; Doha QA; Cairo EG; Cape Town ZA; Lagos NG; Nairobi KE;
Sao Paulo BR são paulo; Mexico City MX; Buenos Aires AR; Santiago CL; Bogota CO bogotá; Manila PH; Jakarta ID;
Kuala Lumpur MY; Bangkok TH; Dhaka BD; Colombo LK; Kathmandu NP
"""
CITIES: dict[str, list[tuple[str, str]]] = {}                     # spelling -> [(canonical, country)]
for entry in filter(None, (e.strip() for e in _C.replace("\n", " ").split(";"))):
    m = re.match(r"(.+?) ([A-Z]{2})(?: (?=[a-z])(.+))?$", entry)
    name, code, other = m.group(1), m.group(2), m.group(3)
    shown = "Cambridge" if name == "Cambridge MA" else name
    spellings = ([] if name == "Cambridge MA" else [name]) + (other.split("|") if other else [])
    for s in spellings or ["cambridge"]:
        CITIES.setdefault(s.lower(), []).append((shown, code))
_CITY_RE = re.compile(r"(?<![\w-])(" + "|".join(sorted(map(re.escape, CITIES), key=len, reverse=True)) + r")(?![\w])")
_COUNTRY_RE = [(code, re.compile(r"(?<![\w.])(?:" + pat + r")(?![\w])")) for code, (_, pat) in COUNTRIES.items()]
_NOISE = re.compile(r"\(\s*(?:hq|hybrid|remote|on-?site)\s*\)|\b(?:hq|office|hybrid|remote|on-?site|in-?office|"
                    r"home ?office|job|only|timezones?|location tbc|poste à distance)\b", re.I)
_REGIONS = {"europe", "emea", "apac", "latam", "americas", "north america", "worldwide", "anywhere", "global", "eu", "asia",
            "hesse", "bavaria", "bayern", "saxony", "europa"}


def name_of(code: str) -> str:
    return COUNTRIES.get(code, (code,))[0]


def parse(locations: list[str]) -> dict:
    """{"places": [{"city", "country"}], "countries": [codes]} in the order first named."""
    found: list[tuple[str, str]] = []
    countries: list[str] = []

    def country(code):
        if code not in countries:
            countries.append(code)

    def place(city, code):
        if (city, code) not in found:
            found.append((city, code))
        country(code)

    for raw in locations or []:
        text = unicodedata.normalize("NFC", str(raw or ""))
        for group in re.split(r"[;•|:]| / |/| or | and ", text):
            prefixed = re.match(r"^\s*(?:[A-Za-z]+ [A-Za-z ]*-)?([A-Z]{2})-(?:[A-Z]{2}-)?([^-,]{3,})", group)
            if prefixed and prefixed.group(1) in COUNTRIES:                 # "US-CA-Menlo Park", "GB-London"
                code, rest = prefixed.group(1), prefixed.group(2).strip()
                rest = re.sub(r"^(?:ontario|bavaria)-", "", rest, flags=re.I)
                hit = _CITY_RE.search(rest.lower())
                if hit:
                    place(CITIES[hit.group(1)][0][0], code)
                else:
                    country(code)
                continue
            prev = None                  # the place or unknown name just read: ("city", code) or ("?", name)
            unknown = None               # first unrecognised name in this group, if a country follows
            had_city = False
            group = re.sub(r"washington,?\s*d\.?\s?c\.?", "Washington DC", group, flags=re.I)
            for token in group.split(","):
                clean = _NOISE.sub(" ", token)
                clean = re.sub(r"[()\[\]]| - |^\s*-|-\s*$", " ", clean)
                clean = " ".join(clean.split()).strip(" -.")
                low = clean.lower()
                if not low or low in _REGIONS:
                    continue
                code = clean if re.fullmatch(r"[A-Z]{2}", clean) else None
                code = "GB" if code == "UK" else code
                if code:
                    if prev and prev[0] == "city" and (code == prev[1] or (prev[1] == "US" and code in US_STATES)):
                        continue                                              # "Toronto, ON, CA", "Seattle, WA"
                    if prev and prev[0] == "city" and low in PROVINCES:
                        continue
                    if prev and prev[0] == "?" and code in US_STATES:
                        place(prev[1], "US")                                  # "Smalltown, TX"
                        prev, unknown = ("city", "US"), None
                    elif code in COUNTRIES:
                        country(code)
                    elif code in US_STATES:
                        country("US")
                    continue
                if prev and prev[0] == "city" and (low in PROVINCES or (prev[1] == "US" and low in STATE_NAMES)):
                    continue                                                  # "Seattle, Washington"
                whole_country = next((c for c, rx in _COUNTRY_RE if rx.fullmatch(low)), None)
                if whole_country and low not in CITIES:
                    country(whole_country)
                    if unknown and not had_city:
                        place(unknown, whole_country)
                        unknown = None
                    prev = None
                    continue
                hits = [m.group(1) for m in _CITY_RE.finditer(low)]
                named = [c for c, rx in _COUNTRY_RE if rx.search(low) and not (hits and COUNTRIES[c][0].lower() in hits)]
                if hits:
                    for h in hits:
                        options = CITIES[h]
                        city, cc = next((o for o in options if o[1] in named + countries[-1:]), options[0])
                        if h == "new york" and prev == ("city", "US"):
                            continue                                          # "San Francisco, New York" keeps both
                        place(city, cc)
                        prev = ("city", cc)
                    unknown, had_city = None, True
                    continue
                if low in STATE_NAMES or low.upper() in US_STATES:
                    country("US")
                    prev = None
                    continue
                if named:
                    for c in named:
                        country(c)
                    prev = None
                    continue
                if re.fullmatch(r"[^\W\d_]+(?:[ .'-][^\W\d_]+){0,2}", clean) and clean[:1].isupper():
                    unknown = unknown or clean
                    prev = ("?", clean)
    return {"places": [{"city": c, "country": k} for c, k in found], "countries": countries}

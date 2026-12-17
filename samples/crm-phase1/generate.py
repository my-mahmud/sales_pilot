"""Regenerate the CRM Phase 1 sample lead files in this folder.

    python samples/crm-phase1/generate.py

Output is the same every run (fixed random seed). All people are made up and
every email uses example.com / example.org / example.net, domains reserved for
documentation, so nothing can ever reach a real inbox. Phone numbers use the
fictional 555-01xx range.
"""

import csv
import random
from pathlib import Path

HERE = Path(__file__).parent
rng = random.Random(20261216)

FIRST = [
    "Ada", "Grace", "Alan", "Katherine", "Linus", "Margaret", "Dennis", "Barbara", "Ken", "Frances",
    "Tim", "Radia", "Vint", "Hedy", "John", "Mary", "Edsger", "Shafi", "Donald", "Lynn",
    "Claude", "Annie", "Niklaus", "Sophie", "Guido", "Joan", "Bjarne", "Evelyn", "James", "Carol",
]
LAST = [
    "Lovelace", "Hopper", "Turing", "Johnson", "Torvalds", "Hamilton", "Ritchie", "Liskov", "Thompson",
    "Allen", "Berners", "Perlman", "Cerf", "Lamarr", "Backus", "Keller", "Dijkstra", "Goldwasser",
    "Knuth", "Conway", "Shannon", "Easley", "Wirth", "Wilson", "Rossum", "Clarke", "Stroustrup",
    "Boyd", "Gosling", "Shaw",
]
COMPANIES = [
    ("Analytical Engines Ltd", "analytical-engines.example.com", "Software", "11-50", "UK"),
    ("Navy Compilers Inc", "navy-compilers.example.com", "Defense", "201-500", "US"),
    ("Bletchley Data", "bletchley-data.example.org", "Security", "51-200", "UK"),
    ("Langley Orbital", "langley-orbital.example.net", "Aerospace", "1001-5000", "US"),
    ("Kernel Works", "kernel-works.example.com", "Software", "2-10", "FI"),
    ("Apollo Guidance Co", "apollo-guidance.example.org", "Aerospace", "501-1000", "US"),
    ("Unix Labs", "unix-labs.example.com", "Software", "201-1000", "US"),
    ("Substitution Systems", "substitution.example.net", "Consulting", "11-50", "US"),
    ("Pascal & Sons", "pascal-sons.example.com", "Education", "1-10", "CH"),
    ("Packet Routing GmbH", "packet-routing.example.org", "Networking", "51-200", "DE"),
    ("Frequency Hop Media", "frequency-hop.example.net", "Media", "11-50", "AT"),
    ("Structured Loops", "structured-loops.example.com", "Software", "10,000+", "NL"),
    ("Typeset Press", "typeset-press.example.org", "Publishing", "2-10", "US"),
    ("Information Theory Partners", "info-theory.example.net", "Finance", "201-500", "US"),
    ("Moonshot Robotics", "moonshot-robotics.example.com", "Manufacturing", "1001-5000", "JP"),
]
TITLES = [
    "CTO", "VP Engineering", "Head of Sales", "Director of Operations", "Marketing Manager",
    "CEO", "Founder", "Head of Growth", "IT Manager", "Procurement Lead", "COO", "Product Manager",
]
SOURCES = ["Website", "Referral", "Conference", "Webinar", "Cold outreach", "Partner"]

HEADERS = [
    "First Name", "Last Name", "Email", "Phone", "Job Title", "Company", "Website",
    "Industry", "Company Size", "Country", "City", "LinkedIn URL", "Source", "Tags",
]
CITIES = {"UK": "London", "US": "Boston", "FI": "Helsinki", "CH": "Zurich", "DE": "Berlin",
          "AT": "Vienna", "NL": "Amsterdam", "JP": "Tokyo"}


def person(index: int, email_domain_prefix: str = "") -> dict[str, str]:
    first = FIRST[index % len(FIRST)]
    last = LAST[(index * 7) % len(LAST)]
    name, domain, industry, size, country = COMPANIES[index % len(COMPANIES)]
    local = f"{first}.{last}{index}".lower()
    return {
        "First Name": first,
        "Last Name": last,
        "Email": f"{local}@{email_domain_prefix}{domain}",
        "Phone": f"+1 555 01{index % 100:02d}" if index % 3 else "",
        "Job Title": TITLES[index % len(TITLES)],
        "Company": name,
        "Website": f"https://www.{domain}",
        "Industry": industry,
        "Company Size": size,
        "Country": country,
        "City": CITIES[country],
        "LinkedIn URL": f"https://www.linkedin.com/in/{first.lower()}-{last.lower()}-{index}",
        "Source": SOURCES[index % len(SOURCES)],
        "Tags": "sample;phase1" if index % 2 else "sample",
    }


def write(name: str, rows: list[dict[str, str]], headers: list[str] = HEADERS) -> None:
    with open(HERE / name, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    # 01: clean file, every row imports.
    write("01-valid-leads-25.csv", [person(i) for i in range(1, 26)])

    # 02: what the pipeline cleans, skips or rejects.
    rows = [person(i) for i in range(101, 111)]  # 10 good rows
    rows += [
        {**person(101), "First Name": "Same Person", "Email": person(101)["Email"].upper()},  # dup (case)
        {**person(102), "First Name": "Same Again", "Email": f"  {person(102)['Email']}  "},  # dup (spaces)
        {**person(111), "Email": f"mailto:{person(111)['Email']}"},  # cleaned, imports
        {**person(112), "Email": f"<{person(112)['Email']}>"},  # cleaned, imports
        {**person(113), "Email": ""},  # rejected: no email
        {**person(114), "Email": "not-an-email"},  # rejected: invalid
        {**person(115), "Email": "someone@"},  # rejected: invalid
        {**person(116), "Company Size": "lots of people"},  # imports, size dropped with a warning
        {**person(117), "Company Size": "250"},  # imports, size bucketed to 201-1000
        {**person(118), "Phone": "(555) 010-2030"},  # imports
    ]
    write("02-duplicates-and-errors.csv", rows)

    # 03: overlaps file 01 (first 10 emails) plus 10 new people.
    write("03-overlap-with-01.csv", [person(i) for i in range(1, 11)] + [person(i) for i in range(201, 211)])

    # 04: Google Sheet source. Paste into a sheet, share as "Anyone with the
    # link can view", add it under Leads > Sheet sources.
    sheet_headers = ["Name", "Email", "Company", "Job Title", "Phone", "Company Size", "Website", "Country"]
    sheet_rows = []
    for i in range(301, 321):
        p = person(i)
        sheet_rows.append({
            "Name": f"{p['First Name']} {p['Last Name']}", "Email": p["Email"], "Company": p["Company"],
            "Job Title": p["Job Title"], "Phone": p["Phone"], "Company Size": p["Company Size"],
            "Website": p["Website"], "Country": p["Country"],
        })
    write("04-google-sheet-source.csv", sheet_rows, sheet_headers)

    # 05: 10,000 rows for the Phase 1 timing goal (queue < 2 s, import < 3 min).
    large = [person(i) for i in range(1000, 11000)]
    for row in large:
        row["Tags"] = "sample;load-test"
    write("05-large-10000-rows.csv", large)


if __name__ == "__main__":
    main()

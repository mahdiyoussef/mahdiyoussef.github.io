#!/usr/bin/env python3
"""Generate the portfolio's public recruiter exports from its HTML pages."""

import argparse
import json
import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from xml.etree.ElementTree import Element, SubElement, TreeBuilder, indent, tostring


ROOT = Path(__file__).resolve().parents[1]
PAGES = ("index.html", "architecture.html", "impact.html", "demo.html")
VOID_TAGS = set("area base br col embed hr img input link meta param source track wbr".split())
PROFILE_SCRIPT = re.compile(
    r'(<script type="application/ld\+json" id="portfolio-profile">\n).*?(\n  </script>)',
    re.DOTALL,
)


class PageParser(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.tree = TreeBuilder()
        self.feed(source)
        self.close()
        self.root = self.tree.close()

    def handle_starttag(self, tag, attrs):
        self.tree.start(tag, dict(attrs))
        if tag in VOID_TAGS:
            self.tree.end(tag)

    def handle_endtag(self, tag):
        if tag not in VOID_TAGS:
            self.tree.end(tag)

    def handle_data(self, data):
        self.tree.data(data)


def text(element):
    if element is None or element.get("aria-hidden") == "true":
        return ""
    parts = [element.text or ""]
    for child in element:
        parts.extend((" " if child.tag == "br" else text(child), child.tail or ""))
    return " ".join("".join(parts).split())


def with_class(element, name):
    return [child for child in element.iter() if name in child.get("class", "").split()]


def public_links(anchors, base_url):
    return [
        {"label": text(link), "url": urljoin(base_url, link.attrib["href"])}
        for link in anchors
    ]


def build_profile(pages, base_url):
    home, architecture, impact, _ = (pages[name] for name in PAGES)
    city, country = text(with_class(home, "location")[0]).split(", ", 1)
    contacts = with_class(home, "contact-links")[0]
    email = next(
        link.attrib["href"].removeprefix("mailto:")
        for link in contacts.iter("a")
        if link.attrib["href"].startswith("mailto:")
    )
    profile = {
        "name": text(with_class(home, "wordmark")[0]),
        "headline": text(home.find(".//*[@id='intro-title']")),
        "location": {"city": city, "country": country},
        "summary": text(with_class(home, "intro")[0]),
        "url": base_url,
        "contact": {
            "email": email,
            "profiles": public_links(contacts.findall("./a[@rel='me']"), base_url),
        },
        "skills": {
            text(row.find("dt")): text(row.find("dd")).split(", ")
            for row in home.findall(".//*[@id='skills']//dl/div")
        },
        "experience": [],
        "education": [],
        "projects": [],
        "outcomesNote": text(with_class(impact, "source-note")[0]),
    }

    impact_path = urlsplit(urljoin(base_url, "impact.html")).path
    for entry in home.findall(".//*[@id='experience']//article"):
        experience = {
            "organization": text(entry.find(".//h3")),
            "role": text(with_class(entry, "entry-role")[0]),
            "periodAndLocation": text(with_class(entry, "kicker")[0]),
            "summary": text(entry.find("p")),
            "sourceUrl": urljoin(base_url, "#" + entry.attrib["id"]),
        }
        for link in public_links(entry.iter("a"), base_url):
            target = urlsplit(link["url"])
            if target.path != impact_path or not target.fragment:
                continue
            case = impact.find(f".//article[@id='{target.fragment}']")
            experience["outcomesUrl"] = link["url"]
            experience["reportedOutcomes"] = {
                text(row.find("dt")): text(row.find("dd"))
                for row in case.findall(".//dl/div")
            }
        profile["experience"].append(experience)

    for entry in home.findall(".//*[@id='education']//article"):
        affiliation = with_class(entry, "education-affiliation")
        profile["education"].append({
            "institution": text(entry.find(".//h3")),
            "affiliation": text(affiliation[0]) if affiliation else "",
            "credentials": [
                {"name": text(with_class(degree, "degree")[0]),
                 "periodAndLocation": text(with_class(degree, "kicker")[0])}
                for degree in entry.findall(".//li")
            ],
        })

    for card in with_class(home, "project-card"):
        case_link = with_class(card, "project-links")[0].find("a")
        case_url = urljoin(base_url, case_link.attrib["href"])
        case_id = urlsplit(case_url).fragment
        case = architecture.find(f".//article[@id='{case_id}']")
        profile["projects"].append({
            "name": text(card.find(".//h3")),
            "area": text(with_class(card, "project-type")[0]),
            "summary": text(with_class(case, "case-lead")[0]),
            "technologies": [text(tag) for tag in card.findall(".//li")],
            "caseStudyUrl": case_url,
            "links": public_links(case.iter("a"), base_url),
        })

    return profile


def markdown_link(link):
    return f'[{link["label"]}]({link["url"]})'


def render_markdown(profile):
    city, country = (profile["location"][key] for key in ("city", "country"))
    contact = profile["contact"]
    email = contact["email"]
    lines = [
        f'# {profile["name"]} · {profile["headline"]}', "",
        f"{city}, {country}", "", profile["summary"], "",
        "## Contact and profiles", "",
        f'- [Portfolio]({profile["url"]})',
        f"- [{email}](mailto:{email})",
        *(f"- {markdown_link(link)}" for link in contact["profiles"]),
        "", "## Skills", "",
        *(f'- **{area}** · {", ".join(skills)}' for area, skills in profile["skills"].items()),
        "", "## Experience",
    ]
    for entry in profile["experience"]:
        lines.extend(["", f'### {entry["organization"]}', "",
                      f'{entry["role"]} · {entry["periodAndLocation"]}', ""])
        if entry["summary"]:
            lines.extend([entry["summary"], ""])
        if "reportedOutcomes" in entry:
            lines.extend(f"- {label} · {value}" for label, value in entry["reportedOutcomes"].items())
            lines.extend([f'- [Reported outcomes]({entry["outcomesUrl"]})', ""])
        lines.append(f'[Experience entry]({entry["sourceUrl"]})')
    lines.extend(["", profile["outcomesNote"], "", "## Education"])
    for school in profile["education"]:
        lines.extend(["", f'### {school["institution"]}', ""])
        if school["affiliation"]:
            lines.extend([school["affiliation"], ""])
        lines.extend(f'- {item["name"]} · {item["periodAndLocation"]}' for item in school["credentials"])
    lines.extend(["", "## Selected projects"])
    for project in profile["projects"]:
        lines.extend(["", f'### {project["name"]}', "", f'{project["area"]}. {project["summary"]}', "",
                      f'- Technologies · {", ".join(project["technologies"])}',
                      f'- [Case study]({project["caseStudyUrl"]})',
                      *(f"- {markdown_link(link)}" for link in project["links"])])
    return "\n".join(lines) + "\n"


def render_index(profile):
    city = profile["location"]["city"]
    country = profile["location"]["country"]
    return f"""# {profile['name']} · {profile['headline']}

> AI and data engineer based in {city}, {country}, with work in computer vision, data pipelines, and retrieval-augmented generation.

## Recruiter profile

- [Profile in Markdown](profile.md): Public contact details, skills, experience, education, project evidence, and reported outcomes.
- [Profile in JSON](profile.json): The same profile as structured data for programmatic retrieval.
- [Portfolio](./): The original profile, project summaries, and contact links.

## Portfolio evidence

- [Project case studies](architecture.html): Technical details and source links for selected projects.
- [Professional impact](impact.html): Reported outcomes from professional experience.
- [Project demos](demo.html): Dashboard and notebook walkthroughs.
"""


def render_schema(profile):
    base_url = profile["url"]
    return {
        "@context": "https://schema.org",
        "@type": "ProfilePage",
        "@id": base_url + "#profile",
        "url": base_url,
        "mainEntity": {
            "@type": "Person",
            "@id": base_url + "#person",
            "name": profile["name"],
            "url": base_url,
            "jobTitle": profile["headline"],
            "description": profile["summary"],
            "homeLocation": {
                "@type": "Place",
                "address": {
                    "@type": "PostalAddress",
                    "addressLocality": profile["location"]["city"],
                    "addressCountry": profile["location"]["country"],
                },
            },
            "email": profile["contact"]["email"],
            "sameAs": [link["url"] for link in profile["contact"]["profiles"]],
            "knowsAbout": list(dict.fromkeys([
                *(project["area"] for project in profile["projects"]),
                *(skill for skills in profile["skills"].values() for skill in skills),
            ])),
            "alumniOf": [
                {"@type": "EducationalOrganization", "name": item["institution"]}
                for item in profile["education"]
            ],
        },
    }


def render_sitemap(urls):
    sitemap = Element("urlset", xmlns="http://www.sitemaps.org/schemas/sitemap/0.9")
    for url in urls:
        SubElement(SubElement(sitemap, "url"), "loc").text = url
    indent(sitemap)
    return tostring(sitemap, encoding="utf-8", xml_declaration=True).decode("utf-8") + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Report stale outputs without writing files.")
    args = parser.parse_args()

    sources = {name: (ROOT / name).read_text(encoding="utf-8") for name in PAGES}
    pages = {name: PageParser(source).root for name, source in sources.items()}
    canonical_urls = [page.find("./head/link[@rel='canonical']").attrib["href"] for page in pages.values()]
    base_url = canonical_urls[0]
    if not base_url.startswith("https://") or not base_url.endswith("/"):
        parser.error("The homepage canonical URL must be an absolute HTTPS directory URL.")
    if canonical_urls[1:] != [urljoin(base_url, name) for name in PAGES[1:]]:
        parser.error("Update the three secondary page canonical URLs to match the homepage canonical URL.")

    profile = build_profile(pages, base_url)
    schema = json.dumps(render_schema(profile), ensure_ascii=False, indent=2).replace("<", "\\u003c")
    schema = "\n".join("    " + line for line in schema.splitlines())
    homepage, matches = PROFILE_SCRIPT.subn(lambda match: match[1] + schema + match[2], sources["index.html"])
    if matches != 1:
        parser.error('Expected one <script type="application/ld+json" id="portfolio-profile"> block in index.html.')

    outputs = {
        "index.html": homepage,
        "llms.txt": render_index(profile),
        "profile.md": render_markdown(profile),
        "profile.json": json.dumps(profile, ensure_ascii=False, indent=2) + "\n",
        "robots.txt": f"User-agent: *\nAllow: /\n\nSitemap: {urljoin(base_url, 'sitemap.xml')}\n",
        "sitemap.xml": render_sitemap(canonical_urls),
    }
    stale = []
    for filename, content in outputs.items():
        path = ROOT / filename
        if path.is_file() and path.read_text(encoding="utf-8") == content:
            continue
        if args.check:
            stale.append(filename)
        else:
            path.write_text(content, encoding="utf-8")

    if stale:
        parser.exit(1, f"Stale recruiter files: {', '.join(stale)}\nRun python3 scripts/generate_recruiter_profile.py\n")
    print("Recruiter files are up to date.")


if __name__ == "__main__":
    main()

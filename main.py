import csv
import re
import time
from pathlib import Path
from typing import Iterable
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from requests import RequestException, Timeout


INPUT_FILE = Path("input_sites.txt")
RESULTS_DIR = Path("results")
OUTPUT_FILE = RESULTS_DIR / "emails.csv"
REQUEST_DELAY_SECONDS = 1
REQUEST_TIMEOUT_SECONDS = 10

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0 Safari/537.36"
    )
}

EMAIL_PATTERN = re.compile(
    r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}",
    re.IGNORECASE,
)

CONTACT_KEYWORDS = (
    "contact",
    "contacts",
    "contact-us",
    "contacts-us",
    "about",
    "support",
)


def normalize_site_url(site: str) -> str:
    """Add a default scheme if the user entered only a domain."""
    site = site.strip()
    if not site.startswith(("http://", "https://")):
        return f"https://{site}"
    return site


def read_sites(file_path: Path) -> list[str]:
    """Read target sites from a text file, ignoring empty lines and comments."""
    if not file_path.exists():
        print(f"[ERROR] Input file not found: {file_path}")
        return []

    sites = []
    with file_path.open("r", encoding="utf-8") as file:
        for line in file:
            line = line.strip()
            if line and not line.startswith("#"):
                sites.append(normalize_site_url(line))

    return sites


def fetch_page(url: str) -> str | None:
    """Download one page and return HTML, or None if the page is unavailable."""
    print(f"  Opening page: {url}")

    try:
        response = requests.get(
            url,
            headers=HEADERS,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        return response.text
    except Timeout:
        print(f"  [TIMEOUT] Request timed out: {url}")
    except RequestException as error:
        print(f"  [ERROR] Could not open page: {url} ({error})")

    return None


def extract_emails_from_text(text: str) -> set[str]:
    """Find email addresses in plain text or HTML."""
    return {email.lower() for email in EMAIL_PATTERN.findall(text)}


def extract_mailto_emails(soup: BeautifulSoup) -> set[str]:
    """Find email addresses inside mailto links."""
    emails = set()

    for link in soup.select("a[href^='mailto:']"):
        href = link.get("href", "")
        mailto_value = href.replace("mailto:", "", 1).split("?")[0]
        emails.update(extract_emails_from_text(mailto_value))

    return emails


def is_internal_url(url: str, base_domain: str) -> bool:
    """Check that a URL belongs to the same domain as the original site."""
    parsed_url = urlparse(url)
    return parsed_url.netloc == "" or parsed_url.netloc.lower() == base_domain


def looks_like_contact_page(url: str) -> bool:
    """Limit crawling to common contact, about, and support pages."""
    parsed_url = urlparse(url)
    path = parsed_url.path.lower().strip("/")

    return any(keyword in path for keyword in CONTACT_KEYWORDS)


def find_contact_links(soup: BeautifulSoup, base_url: str) -> list[str]:
    """Collect internal links that look useful for finding public contacts."""
    base_domain = urlparse(base_url).netloc.lower()
    links = set()

    for tag in soup.select("a[href]"):
        href = tag.get("href", "").strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue

        absolute_url = urljoin(base_url, href)
        parsed_url = urlparse(absolute_url)
        clean_url = parsed_url._replace(fragment="", query="").geturl()

        if is_internal_url(clean_url, base_domain) and looks_like_contact_page(clean_url):
            links.add(clean_url)

    return sorted(links)


def collect_emails_from_page(site: str, page_url: str, html: str) -> list[dict[str, str]]:
    """Extract all email addresses from one HTML page."""
    soup = BeautifulSoup(html, "html.parser")
    emails = extract_emails_from_text(html)
    emails.update(extract_mailto_emails(soup))

    return [
        {
            "site": site,
            "page_url": page_url,
            "email": email,
        }
        for email in sorted(emails)
    ]


def parse_site(site: str) -> list[dict[str, str]]:
    """Parse the main page and selected internal pages for one site."""
    print(f"\nChecking site: {site}")

    found_rows = []
    seen_pairs = set()
    pages_to_visit = [site]
    visited_pages = set()

    while pages_to_visit:
        page_url = pages_to_visit.pop(0)
        if page_url in visited_pages:
            continue

        visited_pages.add(page_url)
        html = fetch_page(page_url)
        time.sleep(REQUEST_DELAY_SECONDS)

        if html is None:
            continue

        page_rows = collect_emails_from_page(site, page_url, html)
        for row in page_rows:
            dedupe_key = (row["site"], row["email"])
            if dedupe_key not in seen_pairs:
                seen_pairs.add(dedupe_key)
                found_rows.append(row)

        if page_url == site:
            soup = BeautifulSoup(html, "html.parser")
            for contact_link in find_contact_links(soup, site):
                if contact_link not in visited_pages:
                    pages_to_visit.append(contact_link)

    if found_rows:
        print(f"  Found emails: {len(found_rows)}")
    else:
        print("  No emails found.")

    return found_rows


def write_results(rows: Iterable[dict[str, str]], output_file: Path) -> None:
    """Create the results directory and write collected contacts to CSV."""
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    with output_file.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=["site", "page_url", "email"])
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    sites = read_sites(INPUT_FILE)
    if not sites:
        print("No sites to process.")
        write_results([], OUTPUT_FILE)
        return

    all_rows = []
    for site in sites:
        all_rows.extend(parse_site(site))

    write_results(all_rows, OUTPUT_FILE)
    print(f"\nDone. Total emails saved: {len(all_rows)}")
    print(f"Results file: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()

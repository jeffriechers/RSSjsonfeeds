#!/usr/bin/env python3
# cSpell:ignore winscp whatsnew KHTML Referer

import json
import yaml  # type: ignore[import-not-found]
import feedparser  # type: ignore[import-not-found]
import requests  # type: ignore[import-not-found]
import re
import html
import time

from bs4 import BeautifulSoup  # type: ignore[import-not-found]
from pathlib import Path
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from collections import Counter

CONFIG_FILE = "config/feeds.yaml"
OUTPUT_FILE = "data/news.json"
CACHE_DIR = "cache"

MONTH_PATTERN = re.compile(
    r"^(January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{4}$"
)
MONTH_ID_PATTERN = re.compile(
    r'^(january|february|march|april|may|june|july|august|september|october|november|december)-\d{4}$',
    re.IGNORECASE
)

def load_cache(name):

    path = Path(
        CACHE_DIR,
        f"{name}.json"
    )

    if not path.exists():

        return []

    with open(
        path,
        "r",
        encoding="utf-8"
    ) as f:

        data = json.load(f)

    for item in data:

        if "published" in item:

            item["published"] = (
                datetime.fromisoformat(
                    item["published"]
                )
            )

    return data

def save_cache(name, articles):

    Path(CACHE_DIR).mkdir(
        exist_ok=True
    )

    path = Path(
        CACHE_DIR,
        f"{name}.json"
    )

    output = []

    for article in articles:

        item = article.copy()

        if isinstance(
            item["published"],
            datetime
        ):

            item["published"] = (
                item["published"]
                .isoformat()
            )

        output.append(item)

    with open(
        path,
        "w",
        encoding="utf-8"
    ) as f:

        json.dump(
            output,
            f,
            indent=2,
            ensure_ascii=False
        )

def merge_articles(
    existing,
    new
):

    merged = {}

    for article in existing:

        merged[
            article["url"]
        ] = article

    for article in new:

        merged[
            article["url"]
        ] = article

    return list(
        merged.values()
    )

def fetch_chocolatey_feed(feed):

    records = []

    packages = {
        p.lower()
        for p in feed.get(
            "packages",
            []
        )
    }

    rss = feedparser.parse(
        feed["url"]
    )

    for entry in rss.entries:

        title = entry.get(
            "title",
            ""
        )

        #
        # Example:
        # winscp (6.5.4)
        #

        match = re.match(
            r"^([^(]+)\s+\(([^)]+)\)$",
            title
        )

        if not match:
            continue

        package = (
            match.group(1)
            .strip()
        )

        version = (
            match.group(2)
            .strip()
        )

        if (
            package.lower()
            not in packages
        ):
            continue

        records.append(
            {
                "title": package,
                "version": version,
                "summary": entry.get(
                    "summary",
                    ""
                ),
                "url": entry.get(
                    "link",
                    ""
                ),
                "published":
                    parse_date(
                        entry
                    ),
                "source":
                    feed["name"],
                "product":
                    package,
                "category":
                    feed["category"],
                "vendor":
                    feed["vendor"]
            }
        )

    return records

def parse_month_header(text):

    text = text.strip()

    if not MONTH_PATTERN.match(text):
        return None

    try:

        return datetime.strptime(text, "%B %Y").replace(tzinfo=timezone.utc)

    except Exception:

        return None

def parse_month_id(id_text):

    if not id_text:
        return None

    if not MONTH_ID_PATTERN.match(id_text):
        return None

    try:

        month_name, year = id_text.split("-")

        return datetime.strptime(
            f"{month_name.title()} {year}",
            "%B %Y"
        ).replace(
            tzinfo=timezone.utc
        )

    except Exception:

        return None
    
def load_config():
    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)

def fetch_nerdio_feed(feed):

    records = []

    try:

        response = requests.get(
            feed["url"],
            timeout=30
        )

        response.raise_for_status()

        article = response.json()["article"]

        decoded_body = html.unescape(
            article["body"]
        )

        soup = BeautifulSoup(
            decoded_body,
            "html.parser"
        )

        print(
            f"Found {len(soup.find_all('h2'))} releases"
        )

        release_headers = soup.find_all(
            "h2"
        )

        for h2 in release_headers:

            header_text = h2.get_text(
                " ",
                strip=True
            )

            print(
                f"Release Header: {header_text}"
            )

            #
            # Extract version
            #
            # Example:
            # Current release v8.3.0 Public Preview
            #

            version = ""

            version_match = re.search(
                r"v(\d+\.\d+\.\d+)",
                header_text,
                re.IGNORECASE
            )

            if version_match:

                version = (
                    version_match.group(1)
                )

            #
            # Extract release date
            #

            release_date = datetime.strptime(
                article["updated_at"],
                "%Y-%m-%dT%H:%M:%SZ"
            ).replace(
                tzinfo=timezone.utc
            )

            date_match = re.search(
                r"Release date:\s*([^)]+)",
                header_text,
                re.IGNORECASE
            )

            if date_match:

                try:

                    release_date = (
                        datetime.strptime(
                            date_match.group(1).strip(),
                            "%B %d, %Y"
                        ).replace(
                            tzinfo=timezone.utc
                        )
                    )

                except Exception:
                    pass

            #
            # Walk everything until
            # next H2 release section
            #

            for element in h2.next_elements:

                if (
                    getattr(
                        element,
                        "name",
                        None
                    ) == "h2"
                    and element is not h2
                ):
                    break

                #
                # Process only list items
                #

                if (
                    getattr(
                        element,
                        "name",
                        None
                    ) != "li"
                ):
                    continue

                #
                # Ignore nested list items
                #

                if element.find_parent("li"):

                    continue

                text = element.get_text(
                    " ",
                    strip=True
                )

                if len(text) < 20:

                    continue

                strong = element.find(
                    "strong"
                )

                if strong:

                    title = strong.get_text(
                        strip=True
                    )

                    summary = (
                        text.replace(
                            title,
                            "",
                            1
                        )
                        .strip()
                    )

                else:

                    #
                    # No strong tag.
                    # Use first sentence.
                    #

                    parts = text.split(
                        ".",
                        1
                    )

                    title = parts[0].strip()

                    summary = text

                #
                # Skip "Learn More"
                #

                if (
                    title.lower()
                    == "learn more..."
                ):
                    continue

                records.append(
                    {
                        "title":
                            title,
                        "version":
                            version,
                        "summary":
                            summary,
                        "url":
                            article[
                                "html_url"
                            ],
                        "published":
                            release_date,
                        "source":
                            feed["name"],
                        "product":
                            "Nerdio",
                        "category":
                            feed["category"],
                        "vendor":
                            feed["vendor"]
                    }
                )

                print(
                    f"Feature: {title}"
                )


    except Exception as ex:

        print(
            f"ERROR loading {feed['name']}: {ex}"
        )
    print(
        f"Nerdio records generated: {len(records)}"
    )

    for record in records[:10]:

        print(
            f"{record['version']} | "
            f"{record['title']}"
        )
    return records
def parse_date(entry):

    # Preferred parsed fields
    for field in [
        "published_parsed",
        "created_parsed",
        "issued_parsed",
        "updated_parsed"
    ]:

        if field in entry and entry[field]:

            return datetime.fromtimestamp(
                time.mktime(
                    entry[field]
                ),
                tz=timezone.utc
            )

    # String fields as fallback
    for field in [
        "published",
        "created",
        "issued",
        "updated"
    ]:

        if field in entry and entry[field]:

            try:

                return dateutil.parser.parse(
                    entry[field]
                )

            except Exception:

                pass

    print(
        f"WARNING: No date found for: "
        f"{entry.get('title', 'Unknown')}"
    )

    return datetime.now(
        timezone.utc
    )
def fetch_whatsnew_feed(feed):

    records = []

    print(
        f"Loading What's New page: {feed['name']}"
    )

    try:

        headers = {
            "User-Agent": (
               "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
               "AppleWebKit/537.36 (KHTML, like Gecko) "
               "Chrome/131.0.0.0 Safari/537.36"
                ),
            "Accept": (
                "text/html,application/xhtml+xml,"
                "application/xml;q=0.9,image/avif,"
                "image/webp,*/*;q=0.8"
                ),
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": "https://nmehelp.getnerdio.com/",
            "Cache-Control": "no-cache",
            }

        response = requests.get(
            feed["url"],
            headers=headers,
            timeout=30,
            allow_redirects=True
        )

        print(
            f"Status Code: {response.status_code}"
        )

        print(
            f"Final URL: {response.url}"
        )

        print("Response Headers:")
        print(response.headers)

        print("Response Body:")
        print(response.text[:2000])

        response.raise_for_status()

        soup = BeautifulSoup(
            response.text,
            "html.parser"
        )

        month_headers = soup.find_all(
            "h2"
        )

        print(
            f"Found {len(month_headers)} h2 headers"
        )

        for h2 in month_headers:

            month_text = h2.get_text(
                strip=True
            )

            month_id = h2.get(
                "id",
                ""
            )

            month_date = parse_month_id(
                month_id
            )

            if not month_date:

                month_date = parse_month_header(
                    month_text
                )

            if not month_date:
                continue

            print(
                f"Month: {month_text}"
            )

            for current in h2.next_elements:

                #
                # Stop when we hit the next month
                #

                if (
                    getattr(current, "name", None) == "h2"
                    and current is not h2
                ):
                    break

                #
                # H3 items
                #

                if getattr(current, "name", None) == "h3":

                    title = current.get_text(
                        strip=True
                    )

                    if len(title) < 5:
                        continue

                    entry_id = current.get(
                        "id",
                        ""
                    )

                    article_url = feed["url"]

                    if entry_id:
                        article_url += (
                            f"#{entry_id}"
                        )

                    records.append(
                        {
                            "title": title,
                            "summary": "",
                            "url": article_url,
                            "published": month_date,
                            "source": feed["name"],
                            "product": feed.get(
                                "product",
                                feed["name"]
                            ),
                            "category": feed["category"],
                            "vendor":
                                feed["vendor"]
                        }
                    )

                    print(
                        f"H3 Entry: {title}"
                    )

                #
                # LI items
                #

                elif getattr(current, "name", None) == "li":

                    #
                    # Ignore nested list items
                    #

                    if current.find_parent("li"):
                        continue

                    bold = current.find("b")

                    if bold:

                        title = bold.get_text(
                            strip=True
                        )

                        full_text = current.get_text(
                            " ",
                            strip=True
                        )

                        summary = (
                            full_text
                            .replace(
                                title,
                                "",
                                1
                            )
                            .strip()
                            .lstrip(".")
                            .strip()
                        )

                    else:

                        full_text = current.get_text(
                            " ",
                            strip=True
                        )

                        title = full_text
                        summary = ""

                    if len(title) < 5:
                        continue

                    records.append(
                        {
                            "title": title,
                            "summary": summary,
                            "url":
                                f"{feed['url']}#{month_id}",
                            "published":
                                month_date,
                            "source":
                                feed["name"],
                            "product":
                                feed.get(
                                    "product",
                                    feed["name"]
                                ),
                            "category":
                                feed["category"],
                            "vendor":
                                feed["vendor"]
                        }
                    )

                    print(
                        f"LI Entry: {title}"
                    )

        print(
            f"Parsed {len(records)} entries"
        )

    except Exception as ex:

        print(
            f"ERROR loading {feed['name']}: {ex}"
        )

    return records
def fetch_rss_feed(feed):

    records = []

    print(
        f"Loading RSS feed: {feed['name']}"
    )

    try:

        rss = feedparser.parse(
            feed["url"]
        )

        for entry in rss.entries:

            published = parse_date(
                entry
            )

            title = entry.get(
                "title",
                "Untitled"
            )

            severity = ""
            cvss = ""
            cve = ""

            #
            # Additional parsing
            # for security feeds
            #

            if (
                feed.get(
                    "category"
                ) == "security"
            ):

                #
                # Example:
                # [HIGH 8.2] CVE-2026-30798
                #

                sev_match = re.search(
                    r"\[(CRITICAL|HIGH|MEDIUM|LOW)\s+(\d+(?:\.\d+)?)\]",
                    title,
                    re.IGNORECASE
                )

                if sev_match:

                    severity = (
                        sev_match.group(1)
                        .upper()
                    )

                    cvss = (
                        sev_match.group(2)
                    )

                #
                # Extract CVE
                #
                # Example:
                # CVE-2026-30798
                #

                cve_match = re.search(
                    r"(CVE-\d{4}-\d+)",
                    title,
                    re.IGNORECASE
                )

                if cve_match:

                    cve = (
                        cve_match.group(1)
                        .upper()
                    )

            records.append(
                {
                    "title":
                        title,

                    "version":
                        "",

                    "summary":
                        entry.get(
                            "summary",
                            ""
                        ),

                    "url":
                        entry.get(
                            "link",
                            ""
                        ),

                    "published":
                        published,

                    "source":
                        feed["name"],

                    "category":
                        feed.get(
                            "category",
                            ""
                        ),

                    "vendor":
                        feed.get(
                            "vendor",
                            ""
                        ),

                    "product":
                        feed.get(
                            "product",
                            feed["name"]
                        ),

                    "severity":
                        severity,

                    "cvss":
                        cvss,

                    "cve":
                        cve,
                }
            )

    except Exception as ex:

        print(
            f"ERROR: {feed['name']} : {ex}"
        )

    return records

def deduplicate(items):

    unique = {}

    for item in items:

        key = (
    item["product"]
    .strip()
    .lower(),

    item["title"]
    .strip()
    .lower()
)

        if key not in unique:
            unique[key] = item

    return list(unique.values())

def fetch_nutanix_feed(feed):

    import html
    import json
    import requests

    from bs4 import BeautifulSoup

    records = []

    print(
        f"Loading Nutanix feed: {feed['name']}"
    )

    try:

        response = requests.get(
            feed["url"],
            timeout=30,
            headers={
                "User-Agent":
                    "Mozilla/5.0"
            }
        )

        response.raise_for_status()

        soup = BeautifulSoup(
            response.text,
            "html.parser"
        )

        container = soup.find(
            attrs={
                "data-preact":
                "product-updates-destination/ProductUpdatesOverview"
            }
        )

        if not container:

            print(
                "ERROR: Nutanix data container not found"
            )

            return records

        props_raw = container.get(
            "data-props",
            "{}"
        )

        props_json = html.unescape(
            props_raw
        )

        data = json.loads(
            props_json
        )

        updates = data.get(
            "productUpdates",
            []
        )

        for update in updates:

            title = update.get(
                "title",
                ""
            ).strip()

            content_html = update.get(
                "content",
                ""
            )

            published = datetime.fromisoformat(
                update["publishedAt"]
            )

            url = (
                update
                .get(
                    "topicUrl",
                    {}
                )
                .get(
                    "destination",
                    ""
                )
            )

            summary = (
                BeautifulSoup(
                    content_html,
                    "html.parser"
                )
                .get_text(
                    separator=" ",
                    strip=True
                )
            )

            summary = summary[:3000]

            records.append(
                {
                    "title":
                        title,

                    "version":
                        "",

                    "summary":
                        summary,

                    "url":
                        url,

                    "source":
                        feed["name"],

                    "category":
                        feed.get(
                            "category",
                            ""
                        ),

                    "vendor":
                        feed.get(
                            "vendor",
                            "Nutanix"
                        ),

                    "product":
                        feed.get(
                            "product",
                            "Nutanix"
                        ),

                    "published":
                        published,
                }
            )

    except Exception as ex:

        print(
            f"ERROR: {feed['name']} : {ex}"
        )

    return records

def to_json_article(item):

    return {
        "title": item["title"],
        "version": item.get(
            "version",
            ""
        ),
        "summary": item.get(
            "summary",
            ""
        ),
        "url": item["url"],

        "category": item.get(
            "category",
            ""
        ),

        "vendor": item.get(
            "vendor",
            ""
        ),

        "product": item.get(
            "product",
            ""
        ),

        "severity": item.get(
            "severity",
            ""
        ),

        "cvss": item.get(
            "cvss",
            ""
        ),

        "cve": item.get(
            "cve",
            ""
        ),

        "source": item["source"],

        "published":
            item["published"].isoformat(),
    }
    
def build_release_summary(articles):

    releases = [
        x
        for x in articles
        if x["category"] == "releases"
    ]

    releases.sort(
        key=lambda x: x["published"],
        reverse=True
    )

    return [
        to_json_article(x)
        for x in releases
    ]


def build_release_activity(articles):

    releases = [x for x in articles if x["category"] == "releases"]

    counts = Counter(x["product"] for x in releases)

    output = []

    for product, count in sorted(counts.items(), key=lambda x: x[1], reverse=True):

        output.append({"product": product, "count": count})

    return output


def build_categories(categories,articles):

    output = {}

    for category in categories:

        cat_id = category["id"]

        entries = [
            x
            for x in articles
            if x["category"] == cat_id
        ]

        entries.sort(
            key=lambda x: x["published"],
            reverse=True
        )

        output[cat_id] = {

            "title":
                category["title"],

            "items": [
                to_json_article(x)
                for x in entries
            ]
        }

    return output


def main():

    config = load_config()

    settings = config.get("settings", {})

    days_to_keep = settings.get(
        "days_to_keep",
        180
    )

    categories = config["categories"]

    feeds = config["feeds"]

    cutoff = (
        datetime.now(timezone.utc)
        - timedelta(days=days_to_keep)
    )

    articles = []

    for feed in feeds:

        feed_type = feed.get(
            "type",
            "rss"
        )

        #
        # Collect latest articles
        #

        if feed_type == "rss":

            new_articles = fetch_rss_feed(feed)

        elif feed_type == "whatsnew":

            new_articles = fetch_whatsnew_feed(feed)

        elif feed_type == "chocolatey":

            new_articles = fetch_chocolatey_feed(feed)

        elif feed_type == "nerdio":

            new_articles = fetch_nerdio_feed(feed)

        elif feed_type == "nutanix":

            new_articles = fetch_nutanix_feed(feed)

        else:

            print(
                f"Unsupported feed type: "
                f"{feed_type}"
            )

            continue

        #
        # Load existing cache
        #

        cache_name = (
            feed["name"]
            .lower()
            .replace(" ", "-")
        )

        cached_articles = load_cache(
            cache_name
        )

        #
        # Merge cache + latest feed
        #

        feed_articles = merge_articles(
            cached_articles,
            new_articles
        )

        cache_cutoff = (
            datetime.now(timezone.utc)
            - timedelta(days=365)
        )

        feed_articles = [
            article
            for article in feed_articles
            if article["published"] >= cache_cutoff
        ]

        save_cache(
            cache_name,
            feed_articles
        )

        print(
            f"{feed['name']}: "
            f"{len(new_articles)} new, "
            f"{len(feed_articles)} cached"
        )

        #
        # Apply retention to news.json
        #

        for article in feed_articles:

            if (
                article["published"]
                >= cutoff
            ):

                articles.append(
                    article
                )

    #
    # Final cleanup
    #

    articles = deduplicate(
        articles
    )

    articles.sort(
        key=lambda x: x["published"],
        reverse=True
    )

    output = {

        "generated":
            datetime.now(
                timezone.utc
            ).isoformat(),

        "article_count":
            len(articles),

        "days_to_keep":
            days_to_keep,

        "latest_releases":
            build_release_summary(
                articles
            ),

        "release_activity":
            build_release_activity(
                articles
            ),

        "categories":
            build_categories(
                categories,
                articles
            ),
    }

    Path(
        OUTPUT_FILE
    ).parent.mkdir(
        parents=True,
        exist_ok=True
    )

    with open(
        OUTPUT_FILE,
        "w",
        encoding="utf-8"
    ) as f:

        json.dump(
            output,
            f,
            indent=2,
            ensure_ascii=False
        )

    print(
        f"Generated {OUTPUT_FILE}"
    )

    print(
        f"Articles: {len(articles)}"
    )

    print(f"Generated {OUTPUT_FILE}")

    print(f"Articles: {len(articles)}")


if __name__ == "__main__":
    main()

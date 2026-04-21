from __future__ import annotations

import http.client
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path

from bs4 import BeautifulSoup

from .assets import extract_base_href


ARXIV_HTML_PATTERN = re.compile(
    r"^(?:arxiv:)?(?P<id>\d{4}\.\d{4,5})(?:v(?P<version>\d+))?$|"
    r"arxiv\.org/(?:abs|pdf|html)/(?P<url_id>\d{4}\.\d{4,5})(?:v(?P<url_version>\d+))?",
    re.IGNORECASE,
)
ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}


@dataclass(slots=True)
class HtmlFetchResult:
    input_type: str
    title: str
    authors: list[str]
    year: int | None
    venue: str
    doi: str
    arxiv_id: str
    arxiv_version: str
    abstract: str
    source_url: str
    html_url: str
    html_path: str
    pdf_url: str = ""
    pdf_path: str = ""

    def to_trace_dict(self) -> dict[str, object]:
        return asdict(self)


def fetch_html_input(input_value: str, work_dir: str | Path) -> HtmlFetchResult:
    value = input_value.strip()
    candidate = Path(value).expanduser()

    if candidate.exists() or value.lower().endswith((".html", ".htm")):
        return fetch_local_html(candidate)
    if ARXIV_HTML_PATTERN.search(value):
        return fetch_arxiv_html(value, work_dir)
    raise ValueError(f"Unsupported HTML input: {input_value}")


def fetch_local_html(path: str | Path) -> HtmlFetchResult:
    source_html = Path(path).expanduser().resolve()
    if not source_html.exists():
        raise FileNotFoundError(f"Local HTML not found: {source_html}")
    if source_html.suffix.lower() not in {".html", ".htm"}:
        raise ValueError(f"Expected an HTML file: {source_html}")

    metadata = _extract_html_metadata(source_html.read_text(encoding="utf-8"), fallback_title=source_html.stem)
    companion = _load_companion_fetch_metadata(source_html)
    if companion is not None:
        metadata = {
            **metadata,
            **{
                key: value
                for key, value in companion.items()
                if value is not None and value != "" and value != []
            },
        }

    return HtmlFetchResult(
        input_type="local_html",
        title=metadata["title"],
        authors=metadata["authors"],
        year=metadata["year"],
        venue=metadata["venue"],
        doi=metadata["doi"],
        arxiv_id=metadata["arxiv_id"],
        arxiv_version=metadata["arxiv_version"],
        abstract=metadata["abstract"],
        source_url=metadata["source_url"],
        html_url=metadata["html_url"],
        html_path=str(source_html),
        pdf_url=str(metadata.get("pdf_url", "") or ""),
        pdf_path=str(metadata.get("pdf_path", "") or ""),
    )


def _load_companion_fetch_metadata(source_html: Path) -> dict[str, object] | None:
    fetch_json = source_html.parent / "fetch.json"
    if not fetch_json.exists():
        return None
    try:
        raw = json.loads(fetch_json.read_text(encoding="utf-8"))
    except Exception:
        return None
    return {
        "title": raw.get("title", ""),
        "authors": raw.get("authors", []),
        "year": raw.get("year"),
        "venue": raw.get("venue", ""),
        "doi": raw.get("doi", ""),
        "arxiv_id": raw.get("arxiv_id", ""),
        "arxiv_version": raw.get("arxiv_version", ""),
        "abstract": raw.get("abstract", ""),
        "source_url": raw.get("source_url", ""),
        "html_url": raw.get("html_url", ""),
        "pdf_url": raw.get("pdf_url", ""),
        "pdf_path": raw.get("pdf_path", ""),
    }


def fetch_arxiv_html(arxiv_input: str, work_dir: str | Path) -> HtmlFetchResult:
    normalized_id = _normalize_arxiv_query_id(arxiv_input)
    query = urllib.parse.urlencode(
        {
            "search_query": "",
            "id_list": normalized_id,
            "sortBy": "relevance",
            "sortOrder": "descending",
            "start": "0",
            "max_results": "1",
        }
    )
    feed_url = f"https://export.arxiv.org/api/query?{query}"
    feed_xml = _download_bytes(feed_url)

    root = ET.fromstring(feed_xml)
    entry = root.find("atom:entry", ATOM_NS)
    if entry is None:
        raise ValueError(f"arXiv HTML entry not found: {normalized_id}")

    versioned_id = _extract_versioned_arxiv_id(entry) or normalized_id
    arxiv_id = re.sub(r"v\d+$", "", versioned_id)
    title = (entry.findtext("atom:title", default="", namespaces=ATOM_NS) or "").strip() or arxiv_id
    authors = [
        (author.findtext("atom:name", default="", namespaces=ATOM_NS) or "").strip()
        for author in entry.findall("atom:author", ATOM_NS)
    ]
    published = (entry.findtext("atom:published", default="", namespaces=ATOM_NS) or "").strip()
    year = int(published[:4]) if len(published) >= 4 and published[:4].isdigit() else None
    abstract = (entry.findtext("atom:summary", default="", namespaces=ATOM_NS) or "").strip()
    doi = ""
    source_url = ""
    for link in entry.findall("atom:link", ATOM_NS):
        title_attr = link.attrib.get("title", "").lower()
        rel_attr = link.attrib.get("rel", "").lower()
        type_attr = link.attrib.get("type", "").lower()
        href = link.attrib.get("href", "")
        if title_attr == "doi":
            doi = href
        if rel_attr == "alternate" and type_attr == "text/html":
            source_url = href

    work_root = Path(work_dir).expanduser().resolve()
    work_root.mkdir(parents=True, exist_ok=True)
    html_url = f"https://arxiv.org/html/{versioned_id}"
    ar5iv_url = f"https://ar5iv.labs.arxiv.org/html/{arxiv_id}"
    html_path = work_root / "original.html"
    pdf_url = f"https://arxiv.org/pdf/{versioned_id}.pdf"
    pdf_path = work_root / "original.pdf"

    input_type = "arxiv_html"
    html_bytes: bytes
    try:
        html_bytes = _download_bytes(html_url)
        if not _looks_like_arxiv_article_html(html_bytes):
            raise ValueError("arxiv-html-missing-article")
    except (urllib.error.HTTPError, urllib.error.URLError):
        try:
            html_bytes = _download_bytes(ar5iv_url)
            html_url = ar5iv_url
            if not _looks_like_arxiv_article_html(html_bytes):
                raise ValueError("ar5iv-missing-article")
        except (urllib.error.HTTPError, urllib.error.URLError, ValueError):
            abs_url = source_url or f"https://arxiv.org/abs/{versioned_id}"
            html_url = abs_url
            html_bytes = _download_bytes(abs_url)
            input_type = "arxiv_abs"
    except ValueError:
        try:
            html_bytes = _download_bytes(ar5iv_url)
            html_url = ar5iv_url
            if not _looks_like_arxiv_article_html(html_bytes):
                raise ValueError("ar5iv-missing-article")
        except (urllib.error.HTTPError, urllib.error.URLError, ValueError):
            abs_url = source_url or f"https://arxiv.org/abs/{versioned_id}"
            html_url = abs_url
            html_bytes = _download_bytes(abs_url)
            input_type = "arxiv_abs"

    html_path.write_text(html_bytes.decode("utf-8"), encoding="utf-8")
    pdf_path.write_bytes(_download_bytes(pdf_url))

    return HtmlFetchResult(
        input_type=input_type,
        title=title,
        authors=[author for author in authors if author],
        year=year,
        venue="arXiv",
        doi=doi,
        arxiv_id=arxiv_id,
        arxiv_version=versioned_id,
        abstract=abstract,
        source_url=source_url or f"https://arxiv.org/abs/{arxiv_id}",
        html_url=html_url,
        html_path=str(html_path),
        pdf_url=pdf_url,
        pdf_path=str(pdf_path),
    )


def _looks_like_arxiv_article_html(html_bytes: bytes) -> bool:
    html = html_bytes.decode("utf-8", errors="ignore")
    soup = BeautifulSoup(html, "html.parser")
    return soup.select_one("article.ltx_document") is not None


def _normalize_arxiv_query_id(value: str) -> str:
    match = ARXIV_HTML_PATTERN.search(value.strip())
    if not match:
        raise ValueError(f"Unsupported arXiv HTML input: {value}")

    arxiv_id = match.group("id") or match.group("url_id") or ""
    version = match.group("version") or match.group("url_version") or ""
    return f"{arxiv_id}v{version}" if version else arxiv_id


def _extract_versioned_arxiv_id(entry: ET.Element) -> str:
    raw = (entry.findtext("atom:id", default="", namespaces=ATOM_NS) or "").strip()
    if not raw:
        return ""
    return raw.rstrip("/").split("/")[-1]


def _extract_html_metadata(html: str, *, fallback_title: str) -> dict[str, object]:
    soup = BeautifulSoup(html, "html.parser")
    article = soup.select_one("article.ltx_document")
    title_node = article.select_one("h1.ltx_title_document") if article else None
    author_nodes = article.select(".ltx_authors .ltx_personname") if article else []
    abstract_node = article.select_one(".ltx_abstract p.ltx_p") if article else None

    title = title_node.get_text(" ", strip=True) if title_node else ""
    authors = [node.get_text(" ", strip=True) for node in author_nodes]
    abstract = abstract_node.get_text(" ", strip=True) if abstract_node else ""
    base_href = extract_base_href(html)
    arxiv_version = _extract_arxiv_id_from_text(base_href)
    arxiv_id = re.sub(r"v\d+$", "", arxiv_version) if arxiv_version else ""

    return {
        "title": title or fallback_title,
        "authors": [author for author in authors if author],
        "year": None,
        "venue": "arXiv" if arxiv_id else "",
        "doi": "",
        "arxiv_id": arxiv_id,
        "arxiv_version": arxiv_version,
        "abstract": abstract,
        "source_url": f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else "",
        "html_url": urllib.parse.urljoin("https://arxiv.org", base_href) if base_href.startswith("/") else base_href,
    }


def _extract_arxiv_id_from_text(text: str) -> str:
    match = ARXIV_HTML_PATTERN.search(text)
    if not match:
        return ""
    arxiv_id = match.group("id") or match.group("url_id") or ""
    version = match.group("version") or match.group("url_version") or ""
    return f"{arxiv_id}v{version}" if version else arxiv_id


def _download_bytes(url: str, *, attempts: int = 3, delay_seconds: float = 1.0) -> bytes:
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(url) as response:
                return response.read()
        except (urllib.error.URLError, http.client.IncompleteRead, TimeoutError, OSError) as exc:
            last_error = exc
            if attempt == attempts:
                raise
            time.sleep(delay_seconds * attempt)
    if last_error is not None:
        raise last_error
    raise RuntimeError(f"Failed to download: {url}")

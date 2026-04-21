from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from pathlib import PurePosixPath
import re
import shutil
import urllib.parse
import urllib.request
from urllib.error import URLError

from bs4 import BeautifulSoup


@dataclass(slots=True)
class LocalizedAsset:
    source_path: Path
    target_relative_path: Path


def extract_base_href(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    base = soup.find("base", href=True)
    if base is None:
        return ""
    href = str(base.get("href", "")).strip()
    if href.startswith("/"):
        return urllib.parse.urljoin("https://arxiv.org", href)
    return href


def plan_localized_image_assets(
    markdown: str,
    html_path: Path,
    *,
    staging_dir: Path,
    base_href: str,
    fallback_base_url: str = "",
) -> tuple[str, list[LocalizedAsset]]:
    image_pattern = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
    planned_assets: dict[str, LocalizedAsset] = {}

    def replace(match: re.Match[str]) -> str:
        alt, src = match.group(1), match.group(2).strip()
        if not src or src.startswith(("http://", "https://", "data:", "assets/")):
            return match.group(0)

        target_relative_path = _target_asset_relative_path(src)
        target_key = target_relative_path.as_posix()
        source_path = html_path.parent / src
        if source_path.exists():
            planned_assets[target_key] = LocalizedAsset(
                source_path=source_path,
                target_relative_path=target_relative_path,
            )
            return f"![{alt}]({target_key})"

        for asset_url in _candidate_asset_urls(src, base_href=base_href, fallback_base_url=fallback_base_url):
            downloaded_path = staging_dir / target_relative_path.name
            try:
                downloaded_path.parent.mkdir(parents=True, exist_ok=True)
                payload = _download_asset_bytes(asset_url)
                downloaded_path.write_bytes(payload)
                planned_assets[target_key] = LocalizedAsset(
                    source_path=downloaded_path,
                    target_relative_path=target_relative_path,
                )
                return f"![{alt}]({target_key})"
            except Exception:
                continue

        return match.group(0)

    rewritten_markdown = image_pattern.sub(replace, markdown)
    return rewritten_markdown, list(planned_assets.values())


def localize_image_assets(markdown: str, html_path: Path, output_dir: Path, base_href: str) -> str:
    staging_dir = output_dir / ".localized-assets"
    markdown, localized_assets = plan_localized_image_assets(
        markdown,
        html_path,
        staging_dir=staging_dir,
        base_href=base_href,
    )

    for asset in localized_assets:
        target_path = output_dir / asset.target_relative_path
        target_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(asset.source_path, target_path)

    if staging_dir.exists():
        shutil.rmtree(staging_dir)
    return markdown


def _candidate_asset_urls(src: str, *, base_href: str, fallback_base_url: str) -> list[str]:
    candidates: list[str] = []
    if base_href:
        candidates.append(urllib.parse.urljoin(base_href, src))
    if fallback_base_url:
        candidates.append(urllib.parse.urljoin(fallback_base_url.rstrip("/") + "/", src))
        if re.match(r"^\d{4}\.\d{4,5}v\d+/", src):
            html_root = fallback_base_url.rstrip("/").rsplit("/", 1)[0] + "/"
            candidates.append(urllib.parse.urljoin(html_root, src))

    deduped: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        if candidate not in seen:
            deduped.append(candidate)
            seen.add(candidate)
    return deduped


def _download_asset_bytes(url: str, *, attempts: int = 2) -> bytes:
    last_error: Exception | None = None
    for _ in range(max(1, attempts)):
        try:
            with urllib.request.urlopen(url) as response:
                content_type = response.headers.get_content_type()
                payload = response.read()
            if content_type.startswith("image/"):
                return payload
            if payload.lstrip().startswith((b"<html", b"<!DOCTYPE html", b"<?xml")):
                raise ValueError(f"Asset URL returned markup instead of an image: {url}")
            raise ValueError(f"Asset URL returned unexpected content type {content_type}: {url}")
        except (URLError, ValueError) as exc:
            last_error = exc
            continue
    if last_error is not None:
        raise last_error
    raise ValueError(f"Failed to download asset: {url}")


def _target_asset_relative_path(src: str) -> Path:
    parsed = urllib.parse.urlparse(src)
    raw_path = parsed.path if parsed.scheme or parsed.netloc else src
    parts = [
        _sanitize_asset_name(part)
        for part in PurePosixPath(raw_path).parts
        if part not in {"", ".", "..", "/"}
    ]
    if not parts:
        return Path("assets") / "images" / "asset"
    filename = parts[-1]
    parent_parts = parts[:-1]
    if parent_parts:
        filename = f"{'__'.join(parent_parts)}__{filename}"
    return Path("assets") / "images" / filename


def _sanitize_asset_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")
    return cleaned or "asset"

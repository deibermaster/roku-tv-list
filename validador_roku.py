#!/usr/bin/env python3
"""Validate HLS sources and generate Roku-friendly M3U playlists."""

from __future__ import annotations

import argparse
import json
import ssl
import sys
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

SOURCE_FILE = Path(__file__).with_name("canales_fuente.json")
IPTV_ORG_URL = "https://iptv-org.github.io/iptv/countries/co.m3u"
TIMEOUT_SECONDS = 5


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--include-iptv-org",
        action="store_true",
        help="download and validate the Colombia playlist from iptv-org",
    )
    return parser.parse_args()


def load_source_channels() -> list[dict[str, str]]:
    with SOURCE_FILE.open(encoding="utf-8") as source:
        channels = json.load(source)
    if not isinstance(channels, list):
        raise ValueError(f"{SOURCE_FILE} debe contener una lista JSON")
    return normalize_channels(channels)


def normalize_channels(channels: list[dict[str, Any]]) -> list[dict[str, str]]:
    normalized = []
    seen_urls: set[str] = set()
    for channel in channels:
        name = str(channel.get("name", "")).strip()
        url = str(channel.get("url", "")).strip()
        group = str(channel.get("group", "Colombia")).strip() or "Colombia"
        if name and url and url not in seen_urls:
            normalized.append({"name": name, "group": group, "url": url})
            seen_urls.add(url)
    return normalized


def parse_m3u(text: str) -> list[dict[str, str]]:
    channels: list[dict[str, str]] = []
    pending: dict[str, str] | None = None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#EXTINF:"):
            metadata, _, name = line.partition(",")
            group = "Colombia"
            for attribute in metadata.split():
                if attribute.startswith("group-title="):
                    group = attribute.split("=", 1)[1].strip('"') or group
            pending = {"name": name.strip() or "Canal sin nombre", "group": group}
        elif pending and line and not line.startswith("#"):
            pending["url"] = line
            channels.append(pending)
            pending = None
    return normalize_channels(channels)


def download_text(url: str) -> str:
    request = Request(url, headers={"User-Agent": "roku-hls-validator/1.0"})
    context = ssl.create_default_context()
    with urlopen(request, timeout=TIMEOUT_SECONDS, context=context) as response:
        return response.read().decode("utf-8-sig")


def validate_channel(channel: dict[str, str]) -> tuple[bool, str]:
    request = Request(channel["url"], headers={"User-Agent": "roku-hls-validator/1.0"})
    try:
        context = ssl.create_default_context()
        with urlopen(request, timeout=TIMEOUT_SECONDS, context=context) as response:
            if response.status != 200:
                return False, f"HTTP {response.status}"
            prefix = response.read(512).lstrip()
            if not prefix.startswith(b"#EXTM3U"):
                return False, "respuesta no es un manifiesto HLS"
            return True, "HTTP 200 + #EXTM3U"
    except (HTTPError, URLError, TimeoutError, ValueError, UnicodeDecodeError) as error:
        return False, str(error.reason if isinstance(error, (HTTPError, URLError)) else error)


def m3u_text(channels: list[dict[str, str]]) -> str:
    lines = ["#EXTM3U"]
    for channel in channels:
        name = channel["name"].replace("\r", " ").replace("\n", " ").strip()
        group = channel["group"].replace('"', "'").replace("\r", " ").replace("\n", " ").strip()
        lines.extend([f'#EXTINF:-1 group-title="{group}",{name}', channel["url"]])
    return "\n".join(lines) + "\n"


def write_playlist(path: Path, channels: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as output:
        output.write(m3u_text(channels))


def main() -> int:
    args = parse_args()
    channels = load_source_channels()
    if args.include_iptv_org:
        try:
            channels.extend(parse_m3u(download_text(IPTV_ORG_URL)))
            channels = normalize_channels(channels)
        except (HTTPError, URLError, TimeoutError, ValueError, UnicodeDecodeError) as error:
            print(f"[AVISO] No se pudo descargar IPTV-org: {error}", file=sys.stderr)

    compatible: list[dict[str, str]] = []
    print(f"Validando {len(channels)} canales (timeout máximo: {TIMEOUT_SECONDS}s)...")
    for channel in channels:
        valid, reason = validate_channel(channel)
        if valid:
            compatible.append(channel)
            print(f"[OK - COMPATIBLE CON ROKU] {channel['name']} — {reason}")
        else:
            print(f"[CAÍDO / INCOMPATIBLE] {channel['name']} — {reason}")

    write_playlist(Path("tv.m3u"), compatible)
    write_playlist(Path("tv_completa.m3u"), channels)
    print(f"\nResultado: {len(compatible)}/{len(channels)} canales compatibles.")
    print("Generados: tv.m3u (solo válidos), tv_completa.m3u (todos).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

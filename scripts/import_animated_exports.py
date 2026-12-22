#!/usr/bin/env python3
"""Import AnimatedSlidesRedactor lesson exports into local Supabase Storage/DB.

Dry-run by default. Pass --apply to upload objects and create scenario, step,
timing, subtitle-track, and asset rows. Source export folders are never edited.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse
from html.parser import HTMLParser

from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parents[1]
PERSONAL_PROJECT_ROOT = ROOT.parent
DEFAULT_EXPORT_ROOT = PERSONAL_PROJECT_ROOT / "AnimatedSlidesRedactor/backend/exports"
ANIMATION_ROOT = PERSONAL_PROJECT_ROOT / "AnimatedSlidesRedactor"
FRONTEND_ROOT = ANIMATION_ROOT / "frontend"
LIBRARY_DB = ANIMATION_ROOT / "backend/var/library.db"
BUCKET_DEFAULT = "lesson-media"
MAX_OBJECT_BYTES = 50 * 1024 * 1024
EXPECTED_ALEMBIC_REVISION = "7e2a1c4d9b60"

CATEGORY_BY_PREFIX = {
    "01-Spanish-articles": "article",
    "02-Spanish-nouns": "noun",
    "03-Spanish-adjectives": "adjective",
    "04-Spanish-pronouns": "pronoun",
    "05-Spanish-verbs": "verb",
    "06-Spanish-prepositions": "preposition",
    "07-Spanish-adverbs": "adverb",
    "08-Spanish-numbers": "numeral",
}

MARKDOWN_ASSET_RE = re.compile(r"!\[[^\]]*\]\(\s*asset:([^)\s]+)\s*\)")
MARKDOWN_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(\s*asset:([^)\s]+)\s*\)")
CSS_URL_RE = re.compile(r"url\(\s*(['\"]?)(.*?)\1\s*\)", re.IGNORECASE)
SRT_TIMESTAMP_RE = re.compile(r"(?m)(\d{2}:\d{2}:\d{2}),(\d{3})")
TEXT_SUFFIXES = {".html", ".json", ".css", ".js", ".md", ".txt", ".xml", ".svg"}


load_dotenv(ROOT / ".env")
sys.path.insert(0, str(ROOT))

from sqlalchemy import select, text  # noqa: E402
from sqlalchemy.orm import aliased  # noqa: E402
from sqlalchemy.exc import MultipleResultsFound  # noqa: E402
from botocore.config import Config  # noqa: E402
from botocore.exceptions import ClientError  # noqa: E402

from database import SessionLocal, engine  # noqa: E402
from models.grammar_rule_video_scenario_steps import GrammarRuleVideoScenarioStep  # noqa: E402
from models.language import Language  # noqa: E402
from models.language_pairs import LanguagePair  # noqa: E402
from models.video_scenario_assets import VideoScenarioAsset  # noqa: E402
from models.video_scenario_steps import VideoScenarioStep  # noqa: E402
from models.video_scenario_step_timings import VideoScenarioStepTiming  # noqa: E402
from models.video_scenario_subtitle_tracks import VideoScenarioSubtitleTrack  # noqa: E402
from models.video_scenarios import VideoScenario  # noqa: E402
from models.word_categories import WordCategory  # noqa: E402


@dataclass(frozen=True)
class Package:
    source_dir: Path
    source_project_id: str
    category_slug: str
    title: str
    chapters: tuple[dict[str, Any], ...]
    slide_manifest: dict[str, Any]


@dataclass(frozen=True)
class PreparedAsset:
    path: Path
    object_key: str
    original_relative_path: str
    asset_kind: str
    content_type: str
    file_size_bytes: int
    sha256: str


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _title_from_markdown(markdown: str, fallback: str) -> str:
    for line in markdown.splitlines():
        match = re.match(r"^#\s+(.+?)\s*#*\s*$", line)
        if match:
            return match.group(1).strip()
    return fallback


def _project_id_from_folder(folder: Path) -> str:
    marker = "--project-"
    if marker not in folder.name:
        raise ValueError(f"Folder does not contain a source project id: {folder.name}")
    return "project-" + folder.name.rsplit(marker, 1)[1]


def _discover_packages(export_root: Path) -> list[Package]:
    packages: list[Package] = []
    for folder in sorted(path for path in export_root.iterdir() if path.is_dir()):
        prefix = folder.name.split("__", 1)[0]
        category_slug = CATEGORY_BY_PREFIX.get(prefix)
        if category_slug is None:
            raise ValueError(f"No word-category mapping for export folder prefix {prefix!r}")

        chapters_path = folder / "chapters.json"
        manifest_path = folder / "export-manifest.json"
        markdown_path = folder / "scenario/scenario.md"
        if not chapters_path.is_file() or not manifest_path.is_file() or not markdown_path.is_file():
            raise ValueError(f"Export is missing chapters, manifest, or scenario markdown: {folder}")

        chapters = _read_json(chapters_path)
        manifest = _read_json(manifest_path)
        slides = manifest.get("slides")
        if not isinstance(chapters, list) or not chapters or not isinstance(slides, dict):
            raise ValueError(f"Invalid chapters or slides manifest in {folder}")
        for expected_position, chapter in enumerate(chapters, start=1):
            if chapter.get("index") != expected_position:
                raise ValueError(f"Non-sequential chapter index in {folder}: {chapter}")
            if not chapter.get("slideId") or not chapter.get("title"):
                raise ValueError(f"Chapter has no slide id/title in {folder}: {chapter}")
            start = float(chapter.get("start", -1))
            duration = float(chapter.get("duration", 0))
            if start < 0 or duration <= 0:
                raise ValueError(f"Chapter has invalid timing in {folder}: {chapter}")
        markdown = markdown_path.read_text(encoding="utf-8")
        packages.append(
            Package(
                source_dir=folder,
                source_project_id=_project_id_from_folder(folder),
                category_slug=category_slug,
                title=_title_from_markdown(markdown, folder.name),
                chapters=tuple(chapters),
                slide_manifest=manifest,
            )
        )
    if not packages:
        raise ValueError(f"No lesson export folders found in {export_root}")
    project_ids = [package.source_project_id for package in packages]
    if len(project_ids) != len(set(project_ids)):
        raise ValueError("Export folders contain duplicate source project ids")
    return packages


def _copy_file(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(source, destination)
    except OSError:
        shutil.copy2(source, destination)


def _convert_srt_to_vtt(source: Path, destination: Path) -> None:
    text = source.read_text(encoding="utf-8-sig")
    if not SRT_TIMESTAMP_RE.search(text):
        raise ValueError(f"Subtitle file has no valid SRT cue timestamps: {source}")
    converted = SRT_TIMESTAMP_RE.sub(r"\1.\2", text).lstrip("\ufeff")
    destination.write_text("WEBVTT\n\n" + converted.lstrip("\r\n"), encoding="utf-8")


def _stage_package(package: Package, staging_root: Path) -> tuple[Path, dict[str, str]]:
    staged = staging_root / package.source_project_id
    staged.mkdir(parents=True, exist_ok=False)
    source_relative_by_stage: dict[str, str] = {}

    root_files = ["subtitles.srt", "chapters.json", "export-manifest.json", "joined.mp4"]
    for relative in root_files:
        source = package.source_dir / relative
        if source.is_file():
            destination = staged / relative
            _copy_file(source, destination)
            source_relative_by_stage[relative] = relative

    srt_path = staged / "subtitles.srt"
    if srt_path.is_file():
        vtt_path = staged / "subtitles.vtt"
        _convert_srt_to_vtt(srt_path, vtt_path)
        source_relative_by_stage["subtitles.vtt"] = "subtitles.vtt"

    scenario_source = package.source_dir / "scenario"
    scenario_stage = staged / "scenario"
    scenario_stage.mkdir()
    if scenario_source.is_dir():
        for source in sorted(path for path in scenario_source.rglob("*") if path.is_file()):
            if source.name == ".DS_Store":
                continue
            relative = source.relative_to(package.source_dir).as_posix()
            destination = staged / relative
            _copy_file(source, destination)
            source_relative_by_stage[relative] = relative

    # Missing joined exports are rebuilt with the same decode/concat/re-encode
    # filter used by AnimatedSlidesRedactor's export endpoint.
    if not (staged / "joined.mp4").is_file():
        _join_missing_video(package, staged, source_relative_by_stage)

    return staged, source_relative_by_stage


def _join_missing_video(
    package: Package, staged: Path, source_relative_by_stage: dict[str, str]
) -> None:
    slide_manifest = package.slide_manifest.get("slides", {})
    slide_paths: list[Path] = []
    temporary_inputs: list[Path] = []
    for chapter in package.chapters:
        slide = slide_manifest.get(chapter["slideId"])
        if not slide:
            raise ValueError(f"Missing slide manifest entry {chapter['slideId']} in {package.source_dir}")
        relative_file = Path(slide["file"])
        if relative_file.is_absolute() or ".." in relative_file.parts:
            raise ValueError(f"Unsafe slide filename in {package.source_dir}: {relative_file}")
        source = package.source_dir / relative_file
        if not source.is_file() or not source.resolve().is_relative_to(package.source_dir.resolve()):
            raise ValueError(f"Missing slide video needed to join {package.source_dir}: {relative_file}")
        staged_input = staged / relative_file.name
        _copy_file(source, staged_input)
        temporary_inputs.append(staged_input)
        slide_paths.append(staged_input)

    output = staged / "joined.tmp.mp4"
    command = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    for path in slide_paths:
        command.extend(["-i", str(path)])
    stream_pairs = "".join(f"[{index}:v:0][{index}:a:0]" for index in range(len(slide_paths)))
    command.extend(
        [
            "-filter_complex",
            f"{stream_pairs}concat=n={len(slide_paths)}:v=1:a=1[v][a]",
            "-map",
            "[v]",
            "-map",
            "[a]",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            str(output),
        ]
    )
    subprocess.run(command, check=True, timeout=600)
    if not output.is_file() or output.stat().st_size == 0:
        raise RuntimeError(f"FFmpeg failed to create joined video for {package.source_dir}")
    final = staged / "joined.mp4"
    output.replace(final)
    source_relative_by_stage["joined.mp4"] = "joined.mp4"
    for staged_input in temporary_inputs:
        staged_input.unlink(missing_ok=True)


def _load_library_rows(animation_root: Path) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    db_path = animation_root / "backend/var/library.db"
    if not db_path.is_file():
        raise FileNotFoundError(f"AnimatedSlidesRedactor library database not found: {db_path}")
    connection = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        projects = {
            row["id"]: json.loads(row["blob"])
            for row in connection.execute("SELECT id, blob FROM projects")
        }
        assets = {
            row["id"]: dict(row)
            for row in connection.execute(
                "SELECT id, original_filename, original_path, mime_type FROM asset_definitions"
            )
        }
    finally:
        connection.close()
    return projects, assets


def _slug(value: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", value.lower())).strip("-") or "visual"


def _prepare_missing_html(
    packages: list[Package],
    staged_packages: dict[str, Path],
    animation_root: Path,
    frontend_root: Path,
    source_relative_by_project: dict[str, dict[str, str]],
) -> int:
    projects, assets = _load_library_rows(animation_root)
    jobs: list[dict[str, Any]] = []
    generated_manifests: list[tuple[Path, dict[str, Any]]] = []
    theme_root = frontend_root / "public/scenario-theme"

    for package in packages:
        staged = staged_packages[package.source_project_id]
        page = staged / "scenario/index.html"
        if page.is_file():
            continue

        project = projects.get(package.source_project_id)
        if not project:
            raise ValueError(f"No AnimatedSlidesRedactor project row for {package.source_project_id}")
        scenario = project.get("scenario") or {}
        bindings = scenario.get("bindings") or {}
        markdown = (staged / "scenario/scenario.md").read_text(encoding="utf-8")
        visual_matches = list(MARKDOWN_IMAGE_RE.finditer(markdown))
        keys = list(dict.fromkeys(match.group(2).strip().lower() for match in visual_matches))
        image_files: dict[str, str] = {}
        used_names: set[str] = set()
        visuals: list[dict[str, str]] = []
        library_assets_root = animation_root / "backend/var"

        for key in keys:
            asset_id = bindings.get(key)
            asset = assets.get(asset_id)
            if not asset:
                raise ValueError(f"No library asset binding for {package.source_project_id}:{key}")
            original = library_assets_root / asset["original_path"]
            if not original.is_file():
                raise FileNotFoundError(f"Bound visual asset is missing: {original}")
            suffix = Path(asset["original_filename"] or original.name).suffix.lower() or ".png"
            stem = _slug(key)
            filename = f"{stem}{suffix}"
            suffix_number = 2
            while filename in used_names:
                filename = f"{stem}-{suffix_number}{suffix}"
                suffix_number += 1
            used_names.add(filename)
            image_files[key] = filename

            relative_image = f"scenario/assets/{filename}"
            destination = staged / relative_image
            _copy_file(original, destination)
            source_relative_by_project[package.source_project_id][relative_image] = relative_image

            alt = next((match.group(1).strip() for match in visual_matches if match.group(2).strip().lower() == key), key)
            mime = asset["mime_type"] or mimetypes.guess_type(original.name)[0] or "image/png"
            visuals.append(
                {
                    "asset": key,
                    "alt": alt,
                    "file": f"assets/{filename}",
                    "mime": mime,
                }
            )

        # The renderer emits relative paths to the board tile and embedded
        # fonts. Copy the exact theme files used by the app so the page works
        # offline after import.
        theme_files = {
            "board-tile.png": theme_root / "board-tile.png",
            "assets/fonts/crayon-libre-regular.woff2": theme_root / "fonts/crayon-libre-regular.woff2",
            "assets/fonts/crayon-libre-italic.woff2": theme_root / "fonts/crayon-libre-italic.woff2",
            "assets/fonts/FONT-LICENSE.txt": theme_root / "fonts/FONT-LICENSE.txt",
        }
        for relative, source in theme_files.items():
            if not source.is_file():
                raise FileNotFoundError(f"Scenario HTML theme asset is missing: {source}")
            destination = staged / "scenario" / relative
            _copy_file(source, destination)
            package_relative = destination.relative_to(staged).as_posix()
            source_relative_by_project[package.source_project_id][package_relative] = package_relative

        jobs.append(
            {
                "markdown": markdown,
                "imageFiles": image_files,
                "title": package.title,
                "output": str(page),
            }
        )
        generated_manifests.append(
            (
                staged / "scenario/manifest.json",
                {
                    "format": "scenario-blackboard-pack/1",
                    "generator": "animated-slideshow-editor scenario-blackboard-pack/1",
                    "page": "index.html",
                    "visuals": visuals,
                    "fonts": [
                        {"file": "assets/fonts/crayon-libre-regular.woff2", "license": "assets/fonts/FONT-LICENSE.txt"},
                        {"file": "assets/fonts/crayon-libre-italic.woff2", "license": "assets/fonts/FONT-LICENSE.txt"},
                    ],
                },
            )
        )

    if jobs:
        renderer_script = r"""
import { createServer } from 'vite';
import { writeFileSync } from 'node:fs';
const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const jobs = JSON.parse(Buffer.concat(chunks).toString('utf8'));
const server = await createServer({
  configFile: false,
  root: process.cwd(),
  server: { middlewareMode: true },
  appType: 'custom',
});
try {
  const { renderScenarioChalkHtml } = await server.ssrLoadModule('/src/engine/scenarioChalkRender.ts');
  for (const job of jobs) {
    const html = renderScenarioChalkHtml(job.markdown, {
      imageFiles: job.imageFiles,
      title: job.title,
    }).replaceAll('assets/board-tile.png', 'board-tile.png');
    writeFileSync(job.output, html, 'utf8');
  }
} finally {
  await server.close();
}
"""
        render_result = subprocess.run(
            ["node", "--input-type=module", "-e", renderer_script],
            cwd=frontend_root,
            input=json.dumps(jobs),
            text=True,
            timeout=180,
            capture_output=True,
        )
        if render_result.returncode:
            raise RuntimeError(
                "AnimatedSlidesRedactor scenario renderer failed:\n"
                + render_result.stderr[-6000:]
            )

    for path, manifest in generated_manifests:
        path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        project_id = next(key for key, staged in staged_packages.items() if path.is_relative_to(staged))
        relative = path.relative_to(staged_packages[project_id]).as_posix()
        source_relative_by_project[project_id][relative] = relative
    return len(jobs)


def _convert_pngs_to_webp(staged: Path, source_relative_by_stage: dict[str, str], quality: int) -> int:
    scenario_root = staged / "scenario"
    path_map: dict[str, str] = {}
    count = 0
    for source in sorted(path for path in scenario_root.rglob("*") if path.is_file() and path.suffix.lower() == ".png"):
        destination = source.with_suffix(".webp")
        if destination.exists():
            raise FileExistsError(f"Refusing to overwrite an existing WebP asset: {destination}")
        subprocess.run(
            ["cwebp", "-quiet", "-q", str(quality), "-alpha_q", "100", "-m", "6", str(source), "-o", str(destination)],
            check=True,
            timeout=180,
        )
        old_relative = source.relative_to(scenario_root).as_posix()
        new_relative = destination.relative_to(scenario_root).as_posix()
        old_package_relative = source.relative_to(staged).as_posix()
        new_package_relative = destination.relative_to(staged).as_posix()
        path_map[old_relative] = new_relative
        source_relative_by_stage[new_package_relative] = source_relative_by_stage.get(
            old_package_relative, old_package_relative
        )
        source.unlink()
        count += 1

    if not path_map:
        return 0

    for document in sorted(path for path in scenario_root.rglob("*") if path.is_file() and path.suffix.lower() in TEXT_SUFFIXES):
        try:
            content = document.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        rewritten = content
        for old, new in path_map.items():
            rewritten = rewritten.replace(old, new)
        if document.name == "manifest.json":
            manifest = json.loads(rewritten)
            for visual in manifest.get("visuals", []):
                if visual.get("file", "").lower().endswith(".webp"):
                    visual["mime"] = "image/webp"
            rewritten = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
        if rewritten != content:
            document.write_text(rewritten, encoding="utf-8")
    return count


class _HtmlReferences(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.references: list[str] = []
        self.has_script = False
        self.has_inline_event = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "script":
            self.has_script = True
        for name, value in attrs:
            if not value:
                continue
            if name.lower().startswith("on"):
                self.has_inline_event = True
            if name.lower() in {"src", "href"}:
                self.references.append(value)


def _validate_html_package(staged: Path) -> None:
    page = staged / "scenario/index.html"
    if not page.is_file():
        raise ValueError(f"Scenario HTML entry page is missing: {page}")
    parser = _HtmlReferences()
    html = page.read_text(encoding="utf-8")
    parser.feed(html)
    if parser.has_script or parser.has_inline_event:
        raise ValueError(f"Refusing active HTML content (script or inline event handler): {page}")

    references = list(parser.references)
    for match in CSS_URL_RE.finditer(html):
        references.append(match.group(2).strip())
    for css in (staged / "scenario").rglob("*.css"):
        css_text = css.read_text(encoding="utf-8")
        references.extend(match.group(2).strip() for match in CSS_URL_RE.finditer(css_text))

    for reference in references:
        decoded = unquote(reference.strip())
        parsed = urlparse(decoded)
        if parsed.scheme or decoded.startswith(("#", "//")):
            continue
        relative = decoded.split("?", 1)[0].split("#", 1)[0]
        if not relative:
            continue
        target = (page.parent / relative).resolve()
        if not target.is_relative_to((staged / "scenario").resolve()) or not target.is_file():
            raise ValueError(f"Scenario HTML has a missing or escaping local reference {reference!r} in {page}")


def _asset_kind(relative: str) -> str:
    path = Path(relative)
    lower = relative.lower()
    if path.name == "joined.mp4" or path.suffix.lower() in {".mp4", ".mov", ".webm", ".m4v", ".mkv"}:
        return "video"
    if path.suffix.lower() in {".srt", ".vtt"}:
        return "subtitle"
    if lower == "scenario/index.html":
        return "html_entry"
    if lower == "chapters.json" or lower == "export-manifest.json" or lower.endswith("/manifest.json"):
        return "manifest"
    if lower.startswith("scenario/") and path.name != "scenario.md":
        return "html_asset"
    return "other"


def _content_type(path: Path) -> str:
    suffix = path.suffix.lower()
    known = {
        ".mp4": "video/mp4",
        ".srt": "application/x-subrip",
        ".vtt": "text/vtt",
        ".html": "text/html; charset=utf-8",
        ".json": "application/json",
        ".md": "text/markdown; charset=utf-8",
        ".webp": "image/webp",
        ".woff2": "font/woff2",
    }
    if suffix in known:
        return known[suffix]
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _prepared_assets(
    package: Package,
    staged: Path,
    source_relative_by_stage: dict[str, str],
) -> list[PreparedAsset]:
    output: list[PreparedAsset] = []
    for path in sorted(child for child in staged.rglob("*") if child.is_file()):
        if path.name == ".DS_Store" or path.name.startswith("joined.tmp"):
            continue
        relative = path.relative_to(staged).as_posix()
        size = path.stat().st_size
        if size == 0:
            raise ValueError(f"Refusing to upload empty export file: {path}")
        if size > MAX_OBJECT_BYTES:
            raise ValueError(f"Object exceeds current 50 MiB Supabase limit: {path} ({size} bytes)")
        # This path must match the package path in object storage. In
        # particular, PNGs converted to WebP are rewritten in HTML and must be
        # addressable under their generated .webp name.
        source_relative = relative
        object_key = f"exports/{package.source_project_id}/{relative}"
        output.append(
            PreparedAsset(
                path=path,
                object_key=object_key,
                original_relative_path=source_relative,
                asset_kind=_asset_kind(relative),
                content_type=_content_type(path),
                file_size_bytes=size,
                sha256=_sha256(path),
            )
        )
    if not any(asset.asset_kind == "video" and asset.path.name == "joined.mp4" for asset in output):
        raise ValueError(f"No joined video available after preparation: {package.source_dir}")
    if not any(asset.asset_kind == "subtitle" for asset in output):
        raise ValueError(f"No subtitle file available after preparation: {package.source_dir}")
    if not any(asset.asset_kind == "html_entry" for asset in output):
        raise ValueError(f"No HTML entry page available after preparation: {package.source_dir}")
    return output


def _preflight_database() -> tuple[uuid.UUID, dict[str, uuid.UUID]]:
    with engine.connect() as connection:
        revision = connection.execute(text("select version_num from alembic_version")).scalar_one_or_none()
        if revision != EXPECTED_ALEMBIC_REVISION:
            raise RuntimeError(
                f"Database schema revision is {revision!r}; expected {EXPECTED_ALEMBIC_REVISION}. "
                "Apply migrations before importing."
            )
        bucket_public = connection.execute(
            text("select public from storage.buckets where id = :bucket"), {"bucket": BUCKET_DEFAULT}
        ).scalar_one_or_none()
        if bucket_public is None:
            raise RuntimeError(f"Supabase Storage bucket {BUCKET_DEFAULT!r} does not exist")
        if bucket_public:
            raise RuntimeError(f"Expected private bucket {BUCKET_DEFAULT!r}, but it is public")

    with SessionLocal() as session:
        native_language = aliased(Language, name="native_language")
        target_language = aliased(Language, name="target_language")
        pairs = session.execute(
            select(LanguagePair)
            .join(native_language, native_language.id == LanguagePair.native_language_id)
            .join(target_language, target_language.id == LanguagePair.target_language_id)
            .where(native_language.code == "en", target_language.code == "es")
        ).scalars().all()
        if len(pairs) != 1:
            raise RuntimeError(f"Expected exactly one English→Spanish language pair; found {len(pairs)}")
        categories = {
            category.slug: category.id
            for category in session.execute(select(WordCategory)).scalars()
        }
        missing = sorted(set(CATEGORY_BY_PREFIX.values()) - set(categories))
        if missing:
            raise RuntimeError(f"Database is missing required word categories: {', '.join(missing)}")
        return pairs[0].pair_id, categories


def _make_s3_client():
    required = (
        "SUPABASE_STORAGE_S3_ENDPOINT",
        "SUPABASE_STORAGE_S3_ACCESS_KEY_ID",
        "SUPABASE_STORAGE_S3_SECRET_ACCESS_KEY",
        "SUPABASE_STORAGE_S3_REGION",
    )
    missing = [key for key in required if not os.getenv(key)]
    if missing:
        raise RuntimeError(f"Missing S3 environment variables in memo_tables/.env: {', '.join(missing)}")
    import boto3

    return boto3.client(
        "s3",
        endpoint_url=os.environ["SUPABASE_STORAGE_S3_ENDPOINT"],
        region_name=os.environ["SUPABASE_STORAGE_S3_REGION"],
        aws_access_key_id=os.environ["SUPABASE_STORAGE_S3_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["SUPABASE_STORAGE_S3_SECRET_ACCESS_KEY"],
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def _existing_object_matches(s3, bucket: str, asset: PreparedAsset) -> bool:
    try:
        head = s3.head_object(Bucket=bucket, Key=asset.object_key)
    except ClientError as error:
        response = error.response
        code = str(response.get("Error", {}).get("Code", ""))
        status = response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        if code in {"404", "NoSuchKey", "NotFound"} or status == 404:
            return False
        raise
    metadata = head.get("Metadata") or {}
    if metadata.get("sha256") != asset.sha256:
        raise RuntimeError(
            f"Storage key already exists with different/missing SHA256 metadata; refusing overwrite: {asset.object_key}"
        )
    if int(head.get("ContentLength", -1)) != asset.file_size_bytes:
        raise RuntimeError(f"Storage object size does not match local asset: {asset.object_key}")
    return True


def _upload_assets(s3, bucket: str, packages: list[tuple[Package, list[PreparedAsset]]]) -> tuple[int, int]:
    uploaded = 0
    skipped = 0
    for package, assets in packages:
        for asset in assets:
            if _existing_object_matches(s3, bucket, asset):
                skipped += 1
                continue
            with asset.path.open("rb") as body:
                s3.put_object(
                    Bucket=bucket,
                    Key=asset.object_key,
                    Body=body,
                    ContentLength=asset.file_size_bytes,
                    ContentType=asset.content_type,
                    Metadata={"sha256": asset.sha256},
                )
            uploaded += 1
        print(f"Uploaded package {package.source_project_id}: {len(assets)} object(s)")
    return uploaded, skipped


def _persist_package(
    package: Package,
    assets: list[PreparedAsset],
    language_pair_id: uuid.UUID,
    category_id: uuid.UUID,
    lesson_order: int,
) -> tuple[int, int, int]:
    with SessionLocal.begin() as session:
        candidates = session.execute(
            select(VideoScenario).where(
                VideoScenario.source_project_id == package.source_project_id,
                VideoScenario.language_pair_id == language_pair_id,
            )
        ).scalars().all()
        if len(candidates) > 1:
            raise MultipleResultsFound(f"Multiple video scenarios for {package.source_project_id}")
        scenario = candidates[0] if candidates else None
        if scenario is None:
            scenario = VideoScenario(
                language_pair_id=language_pair_id,
                source_project_id=package.source_project_id,
                lesson_order=lesson_order,
                name=package.title,
            )
            session.add(scenario)
            session.flush()
        elif scenario.name != package.title:
            raise RuntimeError(
                f"Existing scenario name differs from source for {package.source_project_id}: "
                f"{scenario.name!r} vs {package.title!r}; refusing to overwrite"
            )
        elif scenario.lesson_order != lesson_order:
            scenario.lesson_order = lesson_order

        existing_steps = {
            step.step_key: step
            for step in session.execute(
                select(VideoScenarioStep).where(VideoScenarioStep.scenario_id == scenario.id)
            ).scalars()
        }
        chapter_steps: dict[str, VideoScenarioStep] = {}
        step_created = 0
        timing_created = 0
        for chapter in package.chapters:
            key = str(chapter["slideId"])
            number = int(chapter["index"])
            title = str(chapter["title"])
            step = existing_steps.get(key)
            if step is None:
                step = VideoScenarioStep(
                    scenario_id=scenario.id,
                    word_category_id=category_id,
                    step_key=key,
                    step_number=number,
                    title=title,
                )
                session.add(step)
                session.flush()
                step_created += 1
            elif (
                step.step_number != number
                or step.title != title
                or step.word_category_id != category_id
            ):
                raise RuntimeError(
                    f"Existing step differs from source ({package.source_project_id}:{key}); refusing overwrite"
                )
            chapter_steps[key] = step

            start_ms = round(float(chapter["start"]) * 1000)
            end_ms = round((float(chapter["start"]) + float(chapter["duration"])) * 1000)
            timing = session.execute(
                select(VideoScenarioStepTiming).where(
                    VideoScenarioStepTiming.step_id == step.id,
                    VideoScenarioStepTiming.position == 0,
                )
            ).scalar_one_or_none()
            if timing is None:
                session.add(
                    VideoScenarioStepTiming(
                        step_id=step.id, position=0, start_ms=start_ms, end_ms=end_ms
                    )
                )
                timing_created += 1
            elif timing.start_ms != start_ms or timing.end_ms != end_ms:
                raise RuntimeError(
                    f"Existing step timing differs from source ({package.source_project_id}:{key}); refusing overwrite"
                )

        asset_ids: dict[str, uuid.UUID] = {}
        asset_created = 0
        for asset in assets:
            existing_asset = session.execute(
                select(VideoScenarioAsset).where(
                    VideoScenarioAsset.storage_bucket == BUCKET_DEFAULT,
                    VideoScenarioAsset.object_key == asset.object_key,
                )
            ).scalar_one_or_none()
            if existing_asset is None:
                existing_asset = VideoScenarioAsset(
                    scenario_id=scenario.id,
                    asset_kind=asset.asset_kind,
                    storage_bucket=BUCKET_DEFAULT,
                    object_key=asset.object_key,
                    original_relative_path=asset.original_relative_path,
                    content_type=asset.content_type,
                    file_size_bytes=asset.file_size_bytes,
                    sha256=asset.sha256,
                )
                session.add(existing_asset)
                session.flush()
                asset_created += 1
            elif (
                existing_asset.scenario_id != scenario.id
                or existing_asset.sha256 != asset.sha256
                or existing_asset.asset_kind != asset.asset_kind
            ):
                raise RuntimeError(f"Existing asset DB row conflicts with source: {asset.object_key}")
            if existing_asset.original_relative_path != asset.original_relative_path:
                # Repair old imported rows that recorded a source .png path for
                # an uploaded/referenced .webp object.
                existing_asset.original_relative_path = asset.original_relative_path
            asset_ids[asset.original_relative_path] = existing_asset.id

        subtitle_asset = next(
            (asset for asset in assets if asset.asset_kind == "subtitle" and asset.path.suffix.lower() == ".vtt"),
            None,
        )
        if subtitle_asset is None:
            subtitle_asset = next((asset for asset in assets if asset.asset_kind == "subtitle"), None)
        if subtitle_asset is None:
            raise RuntimeError(f"No subtitle asset for scenario {package.source_project_id}")
        subtitle_asset_id = asset_ids[subtitle_asset.original_relative_path]
        track = session.execute(
            select(VideoScenarioSubtitleTrack).where(
                VideoScenarioSubtitleTrack.asset_id == subtitle_asset_id
            )
        ).scalar_one_or_none()
        legacy_srt_asset = next(
            (asset for asset in assets if asset.asset_kind == "subtitle" and asset.path.suffix.lower() == ".srt"),
            None,
        )
        if track is None and legacy_srt_asset is not None:
            legacy_srt_id = asset_ids[legacy_srt_asset.original_relative_path]
            track = session.execute(
                select(VideoScenarioSubtitleTrack).where(
                    VideoScenarioSubtitleTrack.asset_id == legacy_srt_id,
                    VideoScenarioSubtitleTrack.scenario_id == scenario.id,
                )
            ).scalar_one_or_none()
            if track is not None:
                # Upgrade records created by the earlier importer in place so
                # the scenario's unique subtitle position is not duplicated.
                track.asset_id = subtitle_asset_id
                track.format = "vtt"
        if track is None:
            session.add(
                VideoScenarioSubtitleTrack(
                    scenario_id=scenario.id,
                    asset_id=subtitle_asset_id,
                    language_code="en",
                    label="English",
                    format=Path(subtitle_asset.original_relative_path).suffix.lstrip(".").lower(),
                    position=0,
                    is_default=True,
                )
            )
        elif (
            track.scenario_id != scenario.id
            or track.language_code != "en"
            or not track.is_default
        ):
            raise RuntimeError(f"Existing subtitle track conflicts with source: {package.source_project_id}")

    return step_created, timing_created, asset_created


def _prepare_all(
    packages: list[Package],
    animation_root: Path,
    frontend_root: Path,
    work_root: Path,
    quality: int,
) -> list[tuple[Package, Path, list[PreparedAsset]]]:
    work_root.mkdir(parents=True, exist_ok=True)
    staging_root = work_root / "staged-exports"
    staging_root.mkdir()
    staged_by_project: dict[str, Path] = {}
    source_rel_by_project: dict[str, dict[str, str]] = {}
    for package in packages:
        staged, source_rel = _stage_package(package, staging_root)
        staged_by_project[package.source_project_id] = staged
        source_rel_by_project[package.source_project_id] = source_rel

    generated_html = _prepare_missing_html(
        packages,
        staged_by_project,
        animation_root,
        frontend_root,
        source_rel_by_project,
    )
    converted_images = 0
    prepared: list[tuple[Package, Path, list[PreparedAsset]]] = []
    for package in packages:
        staged = staged_by_project[package.source_project_id]
        converted_images += _convert_pngs_to_webp(
            staged, source_rel_by_project[package.source_project_id], quality
        )
        _validate_html_package(staged)
        assets = _prepared_assets(
            package,
            staged,
            source_rel_by_project[package.source_project_id],
        )
        prepared.append((package, staged, assets))

    total_bytes = sum(asset.file_size_bytes for _, _, assets in prepared for asset in assets)
    total_assets = sum(len(assets) for _, _, assets in prepared)
    print(f"Prepared scenarios: {len(prepared)}")
    print(f"Rendered missing HTML pages: {generated_html}")
    print(f"Generated missing joined videos: {sum(not (p.source_dir / 'joined.mp4').is_file() for p in packages)}")
    print(f"Converted PNGs to WebP: {converted_images}")
    print(f"Objects to upload: {total_assets}")
    print(f"Total staged bytes: {total_bytes} ({total_bytes / (1024 ** 3):.3f} GiB)")
    by_category: dict[str, int] = {}
    for package in packages:
        by_category[package.category_slug] = by_category.get(package.category_slug, 0) + 1
    print("Scenarios by folder-derived category:", ", ".join(f"{key}={value}" for key, value in sorted(by_category.items())))
    return prepared


def _persist_all(
    prepared: list[tuple[Package, Path, list[PreparedAsset]]],
    language_pair_id: uuid.UUID,
    category_ids: dict[str, uuid.UUID],
    s3,
    bucket: str,
    lesson_order_start: int = 1,
) -> None:
    upload_packages = [(package, assets) for package, _, assets in prepared]
    uploaded, skipped = _upload_assets(s3, bucket, upload_packages)
    scenarios_created = steps_created = timings_created = rows_created = 0
    for lesson_order, (package, _, assets) in enumerate(prepared, start=lesson_order_start):
        step_count, timing_count, asset_count = _persist_package(
            package, assets, language_pair_id, category_ids[package.category_slug], lesson_order
        )
        steps_created += step_count
        timings_created += timing_count
        rows_created += asset_count
        scenarios_created += 1
    print(
        "Import complete: "
        f"{scenarios_created} scenario(s) checked; {steps_created} step(s), "
        f"{timings_created} timing row(s), {rows_created} asset row(s) created; "
        f"{uploaded} object(s) uploaded, {skipped} matching object(s) already existed."
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="upload assets and persist database rows")
    mode.add_argument("--dry-run", action="store_true", help="prepare and report without uploading or writing DB")
    parser.add_argument("--exports", type=Path, default=DEFAULT_EXPORT_ROOT)
    parser.add_argument("--animation-root", type=Path, default=ANIMATION_ROOT)
    parser.add_argument("--frontend-root", type=Path, default=FRONTEND_ROOT)
    parser.add_argument("--quality", type=int, default=88)
    parser.add_argument(
        "--lesson-order-start",
        type=int,
        default=1,
        help="Assign this order to the first discovered package (useful when importing a selected subset)",
    )
    args = parser.parse_args()

    if not 1 <= args.quality <= 100:
        parser.error("--quality must be between 1 and 100")
    export_root = args.exports.expanduser().resolve()
    animation_root = args.animation_root.expanduser().resolve()
    frontend_root = args.frontend_root.expanduser().resolve()
    if not shutil.which("ffmpeg") or not shutil.which("cwebp"):
        raise SystemExit("ffmpeg and cwebp must be installed and on PATH")
    if not frontend_root.is_dir() or not (frontend_root / "node_modules/vite").is_dir():
        raise SystemExit(f"AnimatedSlidesRedactor frontend dependencies are missing: {frontend_root}")

    packages = _discover_packages(export_root)
    language_pair_id, category_ids = _preflight_database()
    with tempfile.TemporaryDirectory(prefix="memo-video-import-") as temporary:
        prepared = _prepare_all(
            packages,
            animation_root,
            frontend_root,
            Path(temporary),
            args.quality,
        )
        if not args.apply:
            print("Dry run only. Re-run with --apply to upload and persist these packages.")
            return 0
        s3 = _make_s3_client()
        _persist_all(
            prepared,
            language_pair_id,
            category_ids,
            s3,
            BUCKET_DEFAULT,
            lesson_order_start=args.lesson_order_start,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

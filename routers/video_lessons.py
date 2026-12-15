"""Admin-only lesson metadata and private media delivery."""

import os
import re
from pathlib import PurePosixPath
from typing import Annotated
from uuid import UUID

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.orm import Session, aliased

from database import get_db
from core.menu import menu_sections
from core.render import render_section
from graphs.prompts import correction_prompt
from models.language import Language
from models.language_pairs import LanguagePair
from models.video_scenario_assets import VideoScenarioAsset
from models.video_scenario_steps import VideoScenarioStep
from models.video_scenario_step_timings import VideoScenarioStepTiming
from models.video_scenario_subtitle_tracks import VideoScenarioSubtitleTrack
from models.video_scenarios import VideoScenario
from models.word_categories import WordCategory
from routers.auth import require_admin


router = APIRouter(prefix="/api/admin/video-lessons", tags=["video-lessons"])
page_router = APIRouter(prefix="/admin-panel/video-lessons", tags=["video-lessons-page"])
Admin = Annotated[dict, Depends(require_admin)]
DB = Annotated[Session, Depends(get_db)]
BYTE_RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")
CHUNK_SIZE = 1024 * 1024


@page_router.get("")
async def video_lessons_page(request: Request, user: Admin):
    return render_section(
        request=request,
        full_template="admin-panel-video-lessons.html",
        fragment_template="menu-sections/_video_lessons_content.html",
        context={
            "user": user,
            "menu_sections": menu_sections,
            "correction_prompt": correction_prompt,
        },
    )


def _storage_client():
    required = (
        "SUPABASE_STORAGE_S3_ENDPOINT",
        "SUPABASE_STORAGE_S3_ACCESS_KEY_ID",
        "SUPABASE_STORAGE_S3_SECRET_ACCESS_KEY",
        "SUPABASE_STORAGE_S3_REGION",
    )
    if any(not os.getenv(key) for key in required):
        raise HTTPException(status_code=503, detail="Lesson media storage is not configured")
    return boto3.client(
        "s3",
        endpoint_url=os.environ["SUPABASE_STORAGE_S3_ENDPOINT"],
        region_name=os.environ["SUPABASE_STORAGE_S3_REGION"],
        aws_access_key_id=os.environ["SUPABASE_STORAGE_S3_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["SUPABASE_STORAGE_S3_SECRET_ACCESS_KEY"],
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def _scenario(db: Session, scenario_id: UUID) -> VideoScenario:
    scenario = db.get(VideoScenario, scenario_id)
    if scenario is None:
        raise HTTPException(status_code=404, detail="Lesson not found")
    return scenario


@router.get("")
def list_video_lessons(_: Admin, db: DB):
    native_alias = aliased(Language)
    target_alias = aliased(Language)
    rows = (
        db.query(VideoScenario, native_alias, target_alias)
        .join(LanguagePair, LanguagePair.pair_id == VideoScenario.language_pair_id)
        .join(native_alias, native_alias.id == LanguagePair.native_language_id)
        .join(target_alias, target_alias.id == LanguagePair.target_language_id)
        .order_by(VideoScenario.language_pair_id, VideoScenario.lesson_order, VideoScenario.id)
        .all()
    )
    scenario_ids = [scenario.id for scenario, _, _ in rows]
    categories_by_scenario: dict[UUID, list[dict[str, str]]] = {}
    if scenario_ids:
        category_rows = (
            db.query(VideoScenarioStep.scenario_id, WordCategory.slug, WordCategory.name)
            .join(WordCategory, WordCategory.id == VideoScenarioStep.word_category_id)
            .filter(VideoScenarioStep.scenario_id.in_(scenario_ids))
            .distinct()
            .order_by(WordCategory.name)
            .all()
        )
        for scenario_id, slug, name in category_rows:
            categories_by_scenario.setdefault(scenario_id, []).append({"slug": slug, "name": name})
    output = []
    for scenario, native_language, target_language in rows:
        output.append({
            "id": str(scenario.id),
            "name": scenario.name,
            "lesson_order": scenario.lesson_order,
            "description": scenario.description,
            "source_project_id": scenario.source_project_id,
            "native_language": {"code": native_language.code, "name": native_language.name},
            "target_language": {"code": target_language.code, "name": target_language.name},
            "word_categories": categories_by_scenario.get(scenario.id, []),
        })
    return output


@router.get("/{scenario_id}")
def get_video_lesson(scenario_id: UUID, _: Admin, db: DB):
    scenario = _scenario(db, scenario_id)
    pair = db.get(LanguagePair, scenario.language_pair_id)
    native = db.get(Language, pair.native_language_id)
    target = db.get(Language, pair.target_language_id)
    steps = db.query(VideoScenarioStep).filter_by(scenario_id=scenario.id).order_by(VideoScenarioStep.step_number).all()
    assets = db.query(VideoScenarioAsset).filter_by(scenario_id=scenario.id).all()
    subtitles = db.query(VideoScenarioSubtitleTrack).filter_by(scenario_id=scenario.id).order_by(VideoScenarioSubtitleTrack.position).all()
    timings = {
        step.id: db.query(VideoScenarioStepTiming).filter_by(step_id=step.id).order_by(VideoScenarioStepTiming.position).all()
        for step in steps
    }
    return {
        "id": str(scenario.id),
        "name": scenario.name,
        "lesson_order": scenario.lesson_order,
        "description": scenario.description,
        "language_pair": {
            "native": {"code": native.code, "name": native.name},
            "target": {"code": target.code, "name": target.name},
        },
        "steps": [
            {
                "id": str(step.id),
                "step_key": step.step_key,
                "step_number": step.step_number,
                "title": step.title,
                "description": step.description,
                "word_category_id": str(step.word_category_id),
                "timings": [
                    {"position": t.position, "start_ms": t.start_ms, "end_ms": t.end_ms}
                    for t in timings[step.id]
                ],
            }
            for step in steps
        ],
        "assets": [
            {"id": str(a.id), "kind": a.asset_kind, "path": a.original_relative_path,
             "content_type": a.content_type, "size_bytes": a.file_size_bytes}
            for a in assets
        ],
        "subtitle_tracks": [
            {"id": str(track.id), "asset_id": str(track.asset_id),
             "language_code": track.language_code, "label": track.label,
             "format": "vtt" if track.format.lower() == "srt" else track.format,
             "position": track.position, "is_default": track.is_default,
                 "url": f"/api/admin/video-lessons/{scenario.id}/assets/{track.asset_id}"}
            for track in subtitles
        ],
    }


def _is_legacy_srt(asset: VideoScenarioAsset) -> bool:
    return (
        asset.asset_kind == "subtitle"
        and (
            (asset.original_relative_path or "").lower().endswith(".srt")
            or asset.content_type == "application/x-subrip"
        )
    )


def _with_byte_range(client, bucket_key: dict, range_header: str | None):
    """Return storage arguments, response headers, and status for a single range."""
    if not range_header:
        return bucket_key, {}, 200

    match = BYTE_RANGE.fullmatch(range_header.strip())
    if not match or (not match.group(1) and not match.group(2)):
        raise HTTPException(status_code=416, detail="Invalid byte range")
    try:
        size = int(client.head_object(**bucket_key)["ContentLength"])
    except ClientError as exc:
        raise HTTPException(status_code=502, detail="Unable to access lesson media") from exc

    first, last = match.groups()
    if not first:
        length = int(last)
        start, end = max(size - length, 0), size - 1
    else:
        start, end = int(first), min(int(last) if last else size - 1, size - 1)
    if start >= size or end < start:
        raise HTTPException(
            status_code=416,
            detail="Byte range is not satisfiable",
            headers={"Content-Range": f"bytes */{size}"},
        )
    return (
        {**bucket_key, "Range": f"bytes={start}-{end}"},
        {"Accept-Ranges": "bytes", "Content-Range": f"bytes {start}-{end}/{size}"},
        206,
    )


def _fetch_storage_object(client, storage_args: dict):
    try:
        return client.get_object(**storage_args)
    except ClientError as exc:
        code = str(exc.response.get("Error", {}).get("Code", ""))
        if code in {"NoSuchKey", "NotFound", "404"}:
            raise HTTPException(status_code=404, detail="Lesson asset not found") from exc
        raise HTTPException(status_code=502, detail="Unable to access lesson media") from exc


def _html_response_headers() -> dict[str, str]:
    return {
        "Content-Security-Policy": "sandbox allow-same-origin; default-src 'self' data:; img-src 'self' data:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; script-src 'none'; object-src 'none'; base-uri 'self'; form-action 'none'",
        "X-Content-Type-Options": "nosniff",
        "Content-Disposition": "inline",
    }


def _add_html_base_url(content: bytes, html_base: str) -> bytes:
    document = content.decode("utf-8-sig")
    base_tag = f'<base href="{html_base}">'
    if re.search(r"<base\b", document, re.IGNORECASE):
        document = re.sub(r"<base\b[^>]*>", base_tag, document, count=1, flags=re.IGNORECASE)
    elif re.search(r"<head\b[^>]*>", document, re.IGNORECASE):
        document = re.sub(
            r"<head\b[^>]*>",
            lambda match: match.group(0) + base_tag,
            document,
            count=1,
            flags=re.IGNORECASE,
        )
    return document.encode("utf-8")


def _srt_as_webvtt(content: bytes) -> bytes:
    srt = content.decode("utf-8-sig")
    if not re.search(r"\d{2}:\d{2}:\d{2},\d{3}", srt):
        raise HTTPException(status_code=502, detail="Subtitle file is not valid SRT")
    srt = re.sub(r"(\d{2}:\d{2}:\d{2}),(\d{3})", r"\1.\2", srt)
    return ("WEBVTT\n\n" + srt.lstrip("\r\n")).encode("utf-8")


def _stream_body(body):
    try:
        while True:
            chunk = body.read(CHUNK_SIZE)
            if not chunk:
                break
            yield chunk
    finally:
        body.close()


def _asset_response(
    request: Request,
    asset: VideoScenarioAsset,
    *,
    html: bool = False,
    html_base: str | None = None,
):
    """Proxy one private storage asset, adapting HTML/SRT and streaming other files."""
    client = _storage_client()
    is_legacy_srt = _is_legacy_srt(asset)
    bucket_key = {"Bucket": asset.storage_bucket, "Key": asset.object_key}
    if html or is_legacy_srt:
        # These small text files must be read in full before rewriting/conversion.
        storage_args, headers, status_code = bucket_key, {}, 200
    else:
        storage_args, headers, status_code = _with_byte_range(
            client, bucket_key, request.headers.get("range")
        )

    result = _fetch_storage_object(client, storage_args)
    body = result["Body"]
    headers["Content-Length"] = str(result["ContentLength"])
    headers["Cache-Control"] = "private, no-store"
    if status_code == 200 and asset.asset_kind == "video":
        headers["Accept-Ranges"] = "bytes"

    if html or is_legacy_srt:
        try:
            content = body.read()
        finally:
            body.close()
        if html:
            if html_base is None:
                raise ValueError("html_base is required when serving an HTML entry asset")
            content = _add_html_base_url(content, html_base)
            content_type = "text/html; charset=utf-8"
            headers.update(_html_response_headers())
        else:
            content = _srt_as_webvtt(content)
            content_type = "text/vtt; charset=utf-8"
        headers["Content-Length"] = str(len(content))
        return Response(
            content=content,
            status_code=status_code,
            media_type=content_type,
            headers=headers,
        )

    return StreamingResponse(
        _stream_body(body),
        status_code=status_code,
        media_type=asset.content_type or "application/octet-stream",
        headers=headers,
    )


@router.get("/{scenario_id}/assets/{asset_id}")
def get_video_lesson_asset(scenario_id: UUID, asset_id: UUID, request: Request, _: Admin, db: DB):
    asset = db.query(VideoScenarioAsset).filter_by(id=asset_id, scenario_id=scenario_id).one_or_none()
    if asset is None:
        raise HTTPException(status_code=404, detail="Lesson asset not found")
    return _asset_response(request, asset)


@router.get("/{scenario_id}/html/")
@router.get("/{scenario_id}/html")
def get_video_lesson_html(scenario_id: UUID, request: Request, _: Admin, db: DB):
    scenario = _scenario(db, scenario_id)
    asset = db.query(VideoScenarioAsset).filter_by(scenario_id=scenario.id, asset_kind="html_entry").one_or_none()
    if asset is None:
        raise HTTPException(status_code=404, detail="HTML lesson is not available")
    return _asset_response(
        request,
        asset,
        html=True,
        html_base=f"/api/admin/video-lessons/{scenario.id}/html/",
    )


@router.get("/{scenario_id}/html/{relative_path:path}")
def get_video_lesson_html_asset(scenario_id: UUID, relative_path: str, request: Request, _: Admin, db: DB):
    path = PurePosixPath(relative_path)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        raise HTTPException(status_code=404, detail="Lesson asset not found")
    object_path = f"scenario/{path.as_posix()}"
    asset = db.query(VideoScenarioAsset).filter_by(
        scenario_id=scenario_id, original_relative_path=object_path
    ).one_or_none()
    if asset is None:
        # Older importer runs stored a source PNG path in this field even
        # though the converted WebP object was uploaded and referenced by HTML.
        asset = db.query(VideoScenarioAsset).filter(
            VideoScenarioAsset.scenario_id == scenario_id,
            VideoScenarioAsset.object_key.endswith(f"/{object_path}"),
        ).one_or_none()
    if asset is None or asset.asset_kind not in {"html_asset", "manifest"}:
        raise HTTPException(status_code=404, detail="Lesson asset not found")
    return _asset_response(request, asset)

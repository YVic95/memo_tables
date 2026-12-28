import json
import logging
import os
import re
from datetime import datetime, timezone
from io import BytesIO
from pathlib import PurePath
from typing import Annotated
from uuid import UUID, uuid4

from botocore.exceptions import ClientError
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field
from pydantic import ValidationError
from sqlalchemy.orm import Session

from core.menu import menu_sections
from core.render import render_section
from database import get_db
from graphs.exercise_blueprint_graph import graph as blueprint_graph
from graphs.exercise_template_graph import graph as plan_graph
from graphs.exercise_template_models import (
    ExerciseBlueprint,
    ExerciseKind,
    ExercisePlanProposal,
    ExerciseTemplateDocument,
    ExerciseTypeCandidate,
    ExcludedExerciseType,
    GeneratedBlueprintProposal,
    Priority,
    SUPPORTED_EXERCISE_KINDS,
)
from models.grammar_rule_exercise_templates import GrammarRuleExerciseTemplate
from models.grammar_rules import GrammarRule
from services.language_profiles import get_profile, validate_blueprint_profile_parts
from routers.auth import require_admin
from routers.video_lessons import _fetch_storage_object, _storage_client
from services.exercise_templates import (
    accepted_template_context,
    derive_from_saved_grid,
    find_exercise_plan_overlap_warnings,
    get_rule_context,
    list_lessons_with_rules,
    list_rules,
    list_word_types,
    related_accepted_template_context,
    validate_blueprint_component_rules,
)


logger = logging.getLogger(__name__)
router = APIRouter(tags=["exercise-templates"])
Admin = Annotated[dict, Depends(require_admin)]
DB = Annotated[Session, Depends(get_db)]
IMAGE_BUCKET = "lesson-media"
MAX_IMAGE_BYTES = 10 * 1024 * 1024
IMAGE_EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
IMAGE_POINTER = re.compile(r"^/table/(rows|columns)/(\d+)$")
# Table hint images render at 76x58 CSS px; cap uploads well above 3x DPR
# so they stay crisp on high-density screens without storing oversized files.
HINT_IMAGE_MAX_DIMENSION = 384
HINT_IMAGE_WEBP_QUALITY = 80
MAX_SOURCE_IMAGE_PIXELS = 40_000_000


class GeneratePlanRequest(BaseModel):
    request: str = Field(default="Plan useful exercise types for this rule; do not generate examples.", max_length=4000)


class GenerateBlueprintRequest(BaseModel):
    candidate: ExerciseTypeCandidate
    current_blueprint: ExerciseBlueprint | None = None
    request: str = Field(default="Generate this one exercise blueprint.", max_length=4000)
    force_generate: bool = False
    override_reason: str | None = Field(default=None, max_length=3000)


class SaveBlueprintRequest(BaseModel):
    expected_version: int | None = Field(default=None, ge=1)
    learning_objective: str = Field(min_length=1, max_length=4000)
    blueprint: ExerciseBlueprint


def _storage_key(rule_id: UUID, kind: ExerciseKind | str, image_id: UUID, content_type: str) -> str:
    extension = IMAGE_EXTENSIONS.get(content_type)
    if extension is None:
        raise HTTPException(status_code=415, detail="Only PNG, JPEG, and WebP images are supported")
    return f"exercise-template-images/{rule_id}/{kind}/{image_id}.{extension}"


def _validate_image_signature(content: bytes, content_type: str) -> None:
    signatures = {
        "image/png": content.startswith(b"\x89PNG\r\n\x1a\n"),
        "image/jpeg": content.startswith(b"\xff\xd8\xff"),
        "image/webp": len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP",
    }
    if not signatures.get(content_type, False):
        raise HTTPException(status_code=415, detail="Image contents do not match the declared PNG/JPEG/WebP type")


def _optimize_hint_image(content: bytes) -> bytes:
    """Downscale and re-encode an uploaded hint image as a compact WebP."""
    try:
        with Image.open(BytesIO(content)) as source:
            if source.width * source.height > MAX_SOURCE_IMAGE_PIXELS:
                raise HTTPException(status_code=413, detail="Image dimensions are too large for a template hint")
            source.seek(0)
            image = ImageOps.exif_transpose(source)
            # Keep transparency for logos/illustrations; flatten everything else to RGB.
            has_alpha = image.mode in {"RGBA", "LA"} or (
                image.mode == "P" and "transparency" in image.info
            )
            image = image.convert("RGBA" if has_alpha else "RGB")
            image.thumbnail(
                (HINT_IMAGE_MAX_DIMENSION, HINT_IMAGE_MAX_DIMENSION),
                Image.Resampling.LANCZOS,
            )
            buffer = BytesIO()
            image.save(buffer, format="WEBP", quality=HINT_IMAGE_WEBP_QUALITY, method=6)
    except HTTPException:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Uploaded file could not be read as a valid image") from exc
    return buffer.getvalue()


def _current_template(
    db: Session, rule_id: UUID, *, lock: bool = False
) -> GrammarRuleExerciseTemplate | None:
    query = db.query(GrammarRuleExerciseTemplate).filter(
        GrammarRuleExerciseTemplate.grammar_rule_id == rule_id
    )
    if lock:
        query = query.with_for_update()
    return query.one_or_none()


def _check_version(saved: GrammarRuleExerciseTemplate | None, expected_version: int | None) -> None:
    current = saved.version if saved else None
    if current != expected_version:
        raise HTTPException(status_code=409, detail="Template changed since it was loaded. Reload before saving.")


def _document(saved: GrammarRuleExerciseTemplate | None, default_objective: str) -> ExerciseTemplateDocument:
    if saved is not None:
        try:
            return ExerciseTemplateDocument.model_validate(saved.template)
        except Exception as exc:
            raise HTTPException(status_code=409, detail="Saved template needs repair before it can be edited.") from exc
    return ExerciseTemplateDocument(
        schema_version=1,
        learning_objective=default_objective or "Practice the grammar rule in context.",
        exercise_blueprints=[],
    )


def _persist_document(
    db: Session,
    rule_id: UUID,
    saved: GrammarRuleExerciseTemplate | None,
    document: ExerciseTemplateDocument,
) -> GrammarRuleExerciseTemplate | None:
    if not document.exercise_blueprints and not saved:
        return None
    if saved:
        saved.version += 1
        saved.template = document.model_dump(mode="json")
        saved.updated_at = datetime.now(timezone.utc)
    else:
        saved = GrammarRuleExerciseTemplate(
            grammar_rule_id=rule_id,
            version=1,
            template=document.model_dump(mode="json"),
        )
        db.add(saved)
    db.commit()
    db.refresh(saved)
    return saved


def _delete_image_objects(rule_id: UUID, kind: str, image_refs: list[dict]) -> None:
    if not image_refs:
        return
    try:
        client = _storage_client()
    except Exception:
        logger.exception("Unable to initialize storage while cleaning template images")
        return
    for image in image_refs:
        try:
            image_id = UUID(str(image["id"]))
            key = _storage_key(rule_id, kind, image_id, image["content_type"])
            client.delete_object(Bucket=IMAGE_BUCKET, Key=key)
        except Exception:
            # The saved template no longer references these keys; a cleanup failure
            # leaves only a private, unreachable object and must not undo the save.
            logger.exception("Unable to remove stale exercise-template image")


def _first_shape_issue(example: object) -> str | None:
    """Locate the first structural shape problem in a generated example.

    Used only to make the router's validation retry actionable: the retry
    request names the exact cell/slot whose sentence blanks or segments
    violate the nested shape, instead of repeating a generic error.
    """
    if not isinstance(example, dict):
        return None
    table = example.get("table") if isinstance(example.get("table"), dict) else {}
    kinds = table.get("kinds") if isinstance(table.get("kinds"), list) else []
    cells = table.get("cells") if isinstance(table.get("cells"), list) else []
    if cells and all(isinstance(row, list) for row in cells):
        for r, row in enumerate(cells):
            for c, cell in enumerate(row):
                if not isinstance(cell, dict):
                    continue
                for si, slot in enumerate(cell.get("slots") or []):
                    if not isinstance(slot, dict):
                        continue
                    pointer = f"/table/cells/{r}/{c}/slots/{si}"
                    slot_kind = slot.get("kind")
                    if slot_kind == "wordTransformation" and ("sentence" in slot or "sentenceIndex" in slot):
                        return f"{pointer}/sentence (wordTransformation slots must not contain a sentence)"
                    sentence = slot.get("sentence")
                    sentence_index = slot.get("sentenceIndex")
                    shared_sentences = table.get("sentences") if isinstance(table.get("sentences"), list) else []
                    if not isinstance(sentence, list) and isinstance(sentence_index, int) and 0 <= sentence_index < len(shared_sentences):
                        sentence = shared_sentences[sentence_index]
                        pointer = f"/table/sentences/{sentence_index}"
                    if not isinstance(sentence, list):
                        continue
                    blanks = []
                    for gi, segment in enumerate(sentence):
                        if not isinstance(segment, dict):
                            continue
                        if "type" in segment:
                            return f"{pointer}/sentence/{gi} (segments use kind word/blank, never type)"
                        if segment.get("kind") == "blank":
                            if not str(segment.get("id") or "").strip():
                                return f"{pointer}/sentence/{gi} (every blank needs an id)"
                            blanks.append(segment)
                    parts = slot.get("parts") if isinstance(slot.get("parts"), list) else []
                    if slot_kind in {"sentenceTransformation", "variantSelection"}:
                        if parts:
                            allowed = {count for count in (len(parts), len(kinds)) if count}
                            if len(blanks) not in allowed or {b.get("partIndex") for b in blanks} != set(range(len(blanks))):
                                return f"{pointer}/sentence (needs one blank per part, or both blanks for every cell part left-to-right, tagged with partIndex)"
                        elif len(blanks) != 1:
                            return f"{pointer}/sentence (needs exactly one blank without parts)"
    items = example.get("items") if isinstance(example.get("items"), list) else []
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        response = item.get("response") if isinstance(item.get("response"), dict) else {}
        if response.get("kind") == "letterTiles":
            letters = response.get("letters")
            answer = response.get("answer")
            if isinstance(letters, list) and isinstance(answer, str) and "".join(str(t) for t in letters) != answer:
                return f"/items/{i}/response/letters (tiles must reproduce the answer exactly)"
    return None


@router.get("/admin-panel/exercise-templates")
async def exercise_templates_page(request: Request, user: Admin):
    return render_section(
        request=request,
        full_template="admin-panel-exercise-templates.html",
        fragment_template="menu-sections/_exercise_templates_content.html",
        context={"user": user, "menu_sections": menu_sections},
    )


@router.get("/api/admin/exercise-templates/rules")
def get_rules(_: Admin, db: DB):
    return list_rules(db)


@router.get("/api/admin/exercise-templates/lessons")
def get_lessons(_: Admin, db: DB):
    return {**list_lessons_with_rules(db), "word_types": list_word_types(db)}


@router.get("/api/admin/exercise-templates/rules/{rule_id}")
def get_rule_template(rule_id: UUID, _: Admin, db: DB):
    context = get_rule_context(db, rule_id)
    saved = _current_template(db, rule_id)
    result = {**context, "saved": None}
    if saved:
        template = dict(saved.template)
        template["exercise_blueprints"] = [dict(blueprint) for blueprint in template.get("exercise_blueprints", [])]
        result["saved"] = {"version": saved.version, "template": template}
    return result


@router.post("/api/admin/exercise-templates/rules/{rule_id}/plan")
def plan_rule_exercises(rule_id: UUID, body: GeneratePlanRequest, _: Admin, db: DB):
    context = get_rule_context(db, rule_id)
    accepted = accepted_template_context(db, rule_id)
    context["accepted_exercise_templates"] = accepted
    related = related_accepted_template_context(db, rule_id)
    context["related_accepted_exercise_templates"] = related
    saved = _current_template(db, rule_id)
    if saved:
        context["already_approved_exercise_types"] = [
            {"kind": item["kind"], "priority": item["priority"]} for item in accepted
        ]
    try:
        result = plan_graph.invoke({"context": context, "request": body.request})
        proposal = ExercisePlanProposal.model_validate(result["response"])
        existing = {item["kind"] for item in context.get("already_approved_exercise_types", [])}
        candidates = [item for item in proposal.candidates if item.kind not in existing]
        excluded = [item for item in proposal.excluded if item.kind not in existing]
        classified = {item.kind for item in candidates} | {item.kind for item in excluded}
        for kind in SUPPORTED_EXERCISE_KINDS:
            if kind not in existing and kind not in classified:
                excluded.append(ExcludedExerciseType(
                    kind=kind,
                    rationale="The planner did not provide enough evidence to recommend this type. You can explain why it is still needed and generate it anyway.",
                ))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Exercise-type planning failed: {exc}") from exc
    return {
        "assistant_message": proposal.assistant_message,
        "learning_objective": proposal.learning_objective,
        "candidates": [item.model_dump(mode="json") for item in candidates],
        "excluded": [item.model_dump(mode="json") for item in excluded],
        "overlap_warnings": find_exercise_plan_overlap_warnings(
            [item.model_dump(mode="json") for item in candidates], accepted, related,
        ),
    }


@router.post("/api/admin/exercise-templates/rules/{rule_id}/blueprints/{kind}/generate")
def generate_blueprint(
    rule_id: UUID,
    kind: ExerciseKind,
    body: GenerateBlueprintRequest,
    _: Admin,
    db: DB,
):
    if body.candidate.kind != kind:
        raise HTTPException(status_code=422, detail="Candidate kind does not match the requested exercise kind")
    if body.force_generate and not (body.override_reason or "").strip():
        raise HTTPException(status_code=422, detail="Explain why this excluded exercise type should be generated")
    if body.current_blueprint and body.current_blueprint.kind != kind:
        raise HTTPException(status_code=422, detail="Current blueprint kind does not match the request")
    context = get_rule_context(db, rule_id)
    context["accepted_exercise_templates"] = accepted_template_context(db, rule_id)
    context["related_accepted_exercise_templates"] = related_accepted_template_context(db, rule_id)
    rule_row = db.get(GrammarRule, rule_id)
    profile = get_profile(db, rule_row.language_id) if rule_row else None
    # Deterministic path: a saved completed grid (table/wordTransformation/
    # sentenceTransformation) already contains every correct form, so the
    # variantSelection/wordTransformation cells and their options are derived
    # from that grid instead of asking the model to invent a new table.
    if kind in {"variantSelection", "wordTransformation", "sentenceTransformation"} and body.current_blueprint is None and not body.force_generate:
        derived = derive_from_saved_grid(
            db, rule_id, kind, body.request,
            f"{body.candidate.rationale} {body.candidate.blueprint}",
        )
        if derived is not None:
            try:
                blueprint = ExerciseBlueprint.model_validate({
                    "kind": kind,
                    "priority": body.candidate.priority,
                    "word_types": list(dict.fromkeys(body.candidate.word_types)),
                    "word_subtypes": list(dict.fromkeys(body.candidate.word_subtypes or [])),
                    "rationale": body.candidate.rationale,
                    "blueprint": body.candidate.blueprint,
                    "sources": body.candidate.sources,
                    "example": derived["example"],
                    "annotations": [],
                    "image_hints": [],
                    "image_assets": [],
                })
                blueprint.validate_generated_example()
                validate_blueprint_component_rules(db, rule_id, blueprint)
                if profile is not None:
                    validate_blueprint_profile_parts(blueprint, profile)
                return {
                    "assistant_message": "Made from the saved grid for this rule. Each cell keeps its person and verb, and the choices come from the other cells in the same column.",
                    "blueprint": blueprint.model_dump(mode="json"),
                }
            except Exception:
                pass  # fall through to the model path below
    state = {
        "context": context,
        "candidate": body.candidate.model_dump(mode="json"),
        "current_blueprint": body.current_blueprint.model_dump(mode="json") if body.current_blueprint else None,
        "request": (
            f"{body.request}\n\nAdmin override justification: {body.override_reason.strip()}"
            if body.force_generate and body.override_reason
            else body.request
        ),
    }
    try:
        result = blueprint_graph.invoke(state)
        proposal = GeneratedBlueprintProposal.model_validate(result["response"])
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Exercise blueprint generation failed: {exc}") from exc
    if not proposal.can_generate:
        return {
            "can_generate": False,
            "assistant_message": proposal.assistant_message,
            "unavailable_reason": proposal.unavailable_reason,
        }
    try:
        blueprint = proposal.blueprint.to_blueprint()
        if blueprint.kind != kind:
            raise ValueError("Agent returned a different exercise kind")
        # Priority and word types are admin-editable; AI edits must not override the chosen values.
        blueprint.priority = body.candidate.priority
        blueprint.word_types = list(dict.fromkeys(body.candidate.word_types))
        blueprint.word_subtypes = list(dict.fromkeys(body.candidate.word_subtypes or []))
        if profile is not None:
            validate_blueprint_profile_parts(blueprint, profile)
        validate_blueprint_component_rules(db, rule_id, blueprint)
    except (ValidationError, ValueError) as validation_error:
        try:
            shape_issue = None
            try:
                shape_issue = _first_shape_issue(json.loads(proposal.blueprint.example_json))
            except Exception:
                shape_issue = None
            state["request"] = (
                f"Correct your previous single-blueprint output. Validation error: {validation_error}. "
                "Return only this selected exercise kind, obey single-word transformation rules, use only grounded "
                "lesson/rule material, make every table cell valid, keep variant-selection choices in each group "
                "on the same visible sentence frame, and make the example unambiguous."
                + (f" First shape issue in your previous output: {shape_issue}. Fix that exact slot." if shape_issue else "")
            )
            result = blueprint_graph.invoke(state)
            proposal = GeneratedBlueprintProposal.model_validate(result["response"])
            if not proposal.can_generate:
                return {
                    "can_generate": False,
                    "assistant_message": proposal.assistant_message,
                    "unavailable_reason": proposal.unavailable_reason,
                }
            blueprint = proposal.blueprint.to_blueprint()
            if blueprint.kind != kind:
                raise ValueError("Agent returned a different exercise kind")
            blueprint.priority = body.candidate.priority
            blueprint.word_types = list(dict.fromkeys(body.candidate.word_types))
            blueprint.word_subtypes = list(dict.fromkeys(body.candidate.word_subtypes or []))
            if profile is not None:
                validate_blueprint_profile_parts(blueprint, profile)
            validate_blueprint_component_rules(db, rule_id, blueprint)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Exercise blueprint generation failed validation: {exc}") from exc
    return {
        "assistant_message": proposal.assistant_message,
        "blueprint": blueprint.model_dump(mode="json"),
    }


@router.put("/api/admin/exercise-templates/rules/{rule_id}/blueprints/{kind}")
def save_blueprint(
    rule_id: UUID,
    kind: ExerciseKind,
    body: SaveBlueprintRequest,
    _: Admin,
    db: DB,
):
    rule = db.get(GrammarRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Grammar rule not found")
    if body.blueprint.kind != kind:
        raise HTTPException(status_code=422, detail="Blueprint kind does not match the route")
    profile = get_profile(db, rule.language_id)
    try:
        validate_blueprint_profile_parts(body.blueprint, profile)
        validate_blueprint_component_rules(db, rule_id, body.blueprint)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    for category_slug in body.blueprint.word_types:
        allowed = profile.word_subtypes.get(category_slug)
        if allowed is not None:
            invalid = set(body.blueprint.word_subtypes) - set(allowed)
            if invalid:
                raise HTTPException(
                    status_code=422,
                    detail=f"Unsupported {category_slug} subtype(s) for this language: {', '.join(sorted(invalid))}",
                )
    saved = _current_template(db, rule_id, lock=True)
    _check_version(saved, body.expected_version)
    document = _document(saved, rule.name)
    old_blueprint = next((item for item in document.exercise_blueprints if item.kind == kind), None)

    # Image hints are optional suggestions: a hint without an uploaded image
    # saves normally and learners see its text label fallback. Confirm every
    # attached image, however, belongs to a hint and exists in storage.
    active_hint_targets = {hint.target_pointer for hint in body.blueprint.image_hints}
    for asset in body.blueprint.image_assets:
        try:
            UUID(asset.id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail="Image reference has an invalid ID") from exc
        if asset.target_pointer not in active_hint_targets:
            raise HTTPException(status_code=422, detail="Uploaded image does not match an active image hint")
        key = _storage_key(rule_id, kind, UUID(asset.id), asset.content_type)
        try:
            _storage_client().head_object(Bucket=IMAGE_BUCKET, Key=key)
        except ClientError as exc:
            raise HTTPException(status_code=422, detail="An image must be uploaded before this blueprint can be saved") from exc

    blueprints = [item for item in document.exercise_blueprints if item.kind != kind]
    blueprints.append(body.blueprint)
    document = ExerciseTemplateDocument(
        schema_version=1,
        learning_objective=body.learning_objective,
        exercise_blueprints=blueprints,
    )
    stale_assets = []
    if old_blueprint:
        keep = {asset.id for asset in body.blueprint.image_assets}
        stale_assets = [asset.model_dump(mode="json") for asset in old_blueprint.image_assets if asset.id not in keep]
    saved = _persist_document(db, rule_id, saved, document)
    _delete_image_objects(rule_id, kind, stale_assets)
    return {"saved": {"version": saved.version, "template": saved.template} if saved else None}


@router.delete("/api/admin/exercise-templates/rules/{rule_id}/blueprints/{kind}")
def delete_blueprint(
    rule_id: UUID,
    kind: ExerciseKind,
    expected_version: int,
    _: Admin,
    db: DB,
):
    rule = db.get(GrammarRule, rule_id)
    if rule is None:
        raise HTTPException(status_code=404, detail="Grammar rule not found")
    saved = _current_template(db, rule_id, lock=True)
    _check_version(saved, expected_version)
    if saved is None:
        raise HTTPException(status_code=404, detail="Saved exercise template not found")
    document = _document(saved, rule.name)
    blueprint = next((item for item in document.exercise_blueprints if item.kind == kind), None)
    if blueprint is None:
        raise HTTPException(status_code=404, detail="Exercise kind is not in this template")
    stale_assets = [asset.model_dump(mode="json") for asset in blueprint.image_assets]
    document.exercise_blueprints = [item for item in document.exercise_blueprints if item.kind != kind]
    saved = _persist_document(db, rule_id, saved, document)
    _delete_image_objects(rule_id, kind, stale_assets)
    return {"saved": {"version": saved.version, "template": saved.template} if saved else None}


@router.post("/api/admin/exercise-templates/rules/{rule_id}/blueprints/{kind}/images")
async def upload_template_image(
    rule_id: UUID,
    kind: ExerciseKind,
    _: Admin,
    db: DB,
    file: UploadFile = File(...),
    target_pointer: str = Form(...),
):
    if db.get(GrammarRule, rule_id) is None:
        raise HTTPException(status_code=404, detail="Grammar rule not found")
    if kind not in {"table", "wordTransformation", "sentenceTransformation", "variantSelection"}:
        raise HTTPException(status_code=422, detail="Images are only supported for table-based exercise hints")
    if not IMAGE_POINTER.fullmatch(target_pointer):
        raise HTTPException(status_code=422, detail="Images may target only a table row or column")
    content_type = (file.content_type or "").lower()
    if content_type not in IMAGE_EXTENSIONS:
        raise HTTPException(status_code=415, detail="Upload a PNG, JPEG, or WebP image")
    content = await file.read(MAX_IMAGE_BYTES + 1)
    if len(content) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Template hint images may not exceed 10 MiB")
    _validate_image_signature(content, content_type)
    content = _optimize_hint_image(content)
    content_type = "image/webp"
    image_id = uuid4()
    key = _storage_key(rule_id, kind, image_id, content_type)
    try:
        _storage_client().put_object(
            Bucket=IMAGE_BUCKET,
            Key=key,
            Body=content,
            ContentType=content_type,
            Metadata={"rule-id": str(rule_id), "exercise-kind": kind},
        )
    except ClientError as exc:
        raise HTTPException(status_code=502, detail="Unable to store template image") from exc
    return {
        "image": {
            "id": str(image_id),
            "target_pointer": target_pointer,
            "content_type": content_type,
            "file_name": f"{PurePath(file.filename or 'hint-image').stem or 'hint-image'}.webp",
        }
    }


@router.get("/api/admin/exercise-templates/images/{rule_id}/{kind}/{image_id}.{extension}")
def get_template_image(
    rule_id: UUID,
    kind: ExerciseKind,
    image_id: UUID,
    extension: str,
    _: Admin,
    db: DB,
):
    if db.get(GrammarRule, rule_id) is None:
        raise HTTPException(status_code=404, detail="Grammar rule not found")
    content_type = next((mime for mime, ext in IMAGE_EXTENSIONS.items() if ext == extension), None)
    if content_type is None:
        raise HTTPException(status_code=404, detail="Template image not found")
    key = _storage_key(rule_id, kind, image_id, content_type)
    try:
        stored = _fetch_storage_object(_storage_client(), {"Bucket": IMAGE_BUCKET, "Key": key})
        body = stored["Body"]
        try:
            content = body.read(MAX_IMAGE_BYTES + 1)
        finally:
            body.close()
    except HTTPException:
        raise
    if len(content) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="Template image exceeds the preview limit")
    return Response(content, media_type=content_type, headers={
        "Cache-Control": "private, max-age=300",
        "X-Content-Type-Options": "nosniff",
    })


@router.delete("/api/admin/exercise-templates/rules/{rule_id}/blueprints/{kind}/images/{image_id}.{extension}")
def delete_template_image(
    rule_id: UUID,
    kind: ExerciseKind,
    image_id: UUID,
    extension: str,
    _: Admin,
    db: DB,
):
    if db.get(GrammarRule, rule_id) is None:
        raise HTTPException(status_code=404, detail="Grammar rule not found")
    content_type = next((mime for mime, ext in IMAGE_EXTENSIONS.items() if ext == extension), None)
    if content_type is None:
        raise HTTPException(status_code=404, detail="Template image not found")
    saved = _current_template(db, rule_id)
    if saved and any(
        image.get("id") == str(image_id)
        for blueprint in saved.template.get("exercise_blueprints", [])
        for image in blueprint.get("image_assets", [])
    ):
        raise HTTPException(status_code=409, detail="Save the blueprint without this image before removing its stored asset")
    key = _storage_key(rule_id, kind, image_id, content_type)
    try:
        _storage_client().delete_object(Bucket=IMAGE_BUCKET, Key=key)
    except ClientError as exc:
        raise HTTPException(status_code=502, detail="Unable to remove template image") from exc
    return {"deleted": True}

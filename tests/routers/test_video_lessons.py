from io import BytesIO

from fastapi import HTTPException

from models.language_pairs import LanguagePair
from models.video_scenario_assets import VideoScenarioAsset
from models.video_scenario_steps import VideoScenarioStep
from models.video_scenario_step_timings import VideoScenarioStepTiming
from models.video_scenario_subtitle_tracks import VideoScenarioSubtitleTrack
from models.video_scenarios import VideoScenario
from routers.video_lessons import (
    get_video_lesson,
    get_video_lesson_html_asset,
    list_video_lessons,
    _asset_response,
)


def test_admin_can_list_lessons_with_language_pair(db_session, language_en, language_es, word_category):
    pair = LanguagePair(native_language_id=language_en.id, target_language_id=language_es.id)
    db_session.add(pair)
    db_session.flush()
    scenario = VideoScenario(language_pair_id=pair.pair_id, lesson_order=1, name="Lesson one")
    db_session.add(scenario)
    db_session.flush()
    db_session.add(VideoScenarioStep(
        scenario_id=scenario.id,
        word_category_id=word_category.id,
        step_key="chapter-1",
        step_number=1,
        title="Nouns",
    ))
    db_session.commit()

    response = list_video_lessons({}, db_session)

    assert response == [{
        "id": str(scenario.id),
        "name": "Lesson one",
        "lesson_order": 1,
        "description": None,
        "source_project_id": None,
        "native_language": {"code": "en", "name": "English"},
        "target_language": {"code": "es", "name": "Spanish"},
        "word_categories": [{"slug": "noun", "name": "Nouns"}],
    }]


def test_lesson_detail_includes_steps_timings_and_subtitle_url(
    db_session, language_en, language_es, word_category
):
    pair = LanguagePair(native_language_id=language_en.id, target_language_id=language_es.id)
    db_session.add(pair)
    db_session.flush()
    scenario = VideoScenario(language_pair_id=pair.pair_id, lesson_order=1, name="Lesson one")
    db_session.add(scenario)
    db_session.flush()
    step = VideoScenarioStep(
        scenario_id=scenario.id, word_category_id=word_category.id,
        step_key="chapter-1", step_number=1, title="Introduction",
    )
    subtitle = VideoScenarioAsset(
        scenario_id=scenario.id, asset_kind="subtitle", object_key="exports/lesson/subtitles.srt",
        original_relative_path="subtitles.srt", content_type="application/x-subrip",
    )
    db_session.add_all([step, subtitle])
    db_session.flush()
    db_session.add_all([
        VideoScenarioStepTiming(step_id=step.id, position=0, start_ms=1000, end_ms=5000),
        VideoScenarioSubtitleTrack(
            scenario_id=scenario.id, asset_id=subtitle.id, language_code="en",
            format="srt", position=0, is_default=True,
        ),
    ])
    db_session.commit()

    response = get_video_lesson(scenario.id, {}, db_session)

    result = response
    assert result["steps"][0]["timings"] == [{"position": 0, "start_ms": 1000, "end_ms": 5000}]
    assert result["subtitle_tracks"][0]["url"].endswith(f"/assets/{subtitle.id}")
    assert result["subtitle_tracks"][0]["format"] == "vtt"


def test_lesson_detail_returns_404_for_missing_lesson(db_session):
    import uuid

    try:
        get_video_lesson(uuid.uuid4(), {}, db_session)
    except HTTPException as error:
        assert error.status_code == 404
    else:
        raise AssertionError("Expected missing lesson to return 404")


def test_html_asset_lookup_falls_back_to_uploaded_webp_key(db_session, language_en, language_es, monkeypatch):
    pair = LanguagePair(native_language_id=language_en.id, target_language_id=language_es.id)
    db_session.add(pair)
    db_session.flush()
    scenario = VideoScenario(language_pair_id=pair.pair_id, lesson_order=1, name="Lesson")
    db_session.add(scenario)
    db_session.flush()
    asset = VideoScenarioAsset(
        scenario_id=scenario.id,
        asset_kind="html_asset",
        object_key="exports/project/scenario/assets/book.webp",
        original_relative_path="scenario/assets/book.png",
    )
    db_session.add(asset)
    db_session.commit()
    monkeypatch.setattr("routers.video_lessons._asset_response", lambda request, selected: selected.id)

    selected_id = get_video_lesson_html_asset(
        scenario.id,
        "assets/book.webp",
        object(),
        {},
        db_session,
    )

    assert selected_id == asset.id


def test_legacy_srt_asset_is_served_as_webvtt(monkeypatch):
    class Storage:
        def get_object(self, **_kwargs):
            data = b"1\n00:00:01,000 --> 00:00:02,000\nHola\n"
            return {"Body": BytesIO(data), "ContentLength": len(data)}

    monkeypatch.setattr("routers.video_lessons._storage_client", lambda: Storage())
    asset = VideoScenarioAsset(
        scenario_id="lesson", asset_kind="subtitle", object_key="subtitles.srt",
        original_relative_path="subtitles.srt", content_type="application/x-subrip",
    )

    response = _asset_response(type("Request", (), {"headers": {}})(), asset)

    assert response.media_type.startswith("text/vtt")
    assert response.body.startswith(b"WEBVTT\n\n")
    assert b"00:00:01.000 --> 00:00:02.000" in response.body


def test_html_entry_injects_base_url_for_package_assets(monkeypatch):
    class Storage:
        def get_object(self, **_kwargs):
            data = b"<html><head><title>Lesson</title></head><body><img src='assets/a.webp'></body></html>"
            return {"Body": BytesIO(data), "ContentLength": len(data)}

    monkeypatch.setattr("routers.video_lessons._storage_client", lambda: Storage())
    asset = VideoScenarioAsset(
        scenario_id="lesson", asset_kind="html_entry", object_key="index.html",
        content_type="text/html",
    )

    response = _asset_response(
        type("Request", (), {"headers": {}})(),
        asset,
        html=True,
        html_base="/api/admin/video-lessons/lesson/html/",
    )

    assert '<base href="/api/admin/video-lessons/lesson/html/">' in response.body.decode()
    assert "sandbox allow-same-origin;" in response.headers["content-security-policy"]
    assert "script-src 'none'" in response.headers["content-security-policy"]

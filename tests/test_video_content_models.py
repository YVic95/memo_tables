from models.grammar_rule_video_scenario_steps import GrammarRuleVideoScenarioStep
from models.video_scenario_assets import VideoScenarioAsset
from models.video_scenario_step_timings import VideoScenarioStepTiming
from models.video_scenario_steps import VideoScenarioStep
from models.video_scenario_subtitle_tracks import VideoScenarioSubtitleTrack
from models.video_scenarios import VideoScenario
from models.language_pairs import LanguagePair


def test_video_lesson_package_records(db_session, language_en, language_es, word_category, grammar_rule):
    language_pair = LanguagePair(
        native_language_id=language_en.id,
        target_language_id=language_es.id,
    )
    db_session.add(language_pair)
    db_session.flush()

    scenario = VideoScenario(
        language_pair_id=language_pair.pair_id,
        source_project_id="export-123",
        lesson_order=1,
        name="Present tense lesson",
    )
    db_session.add(scenario)
    db_session.flush()

    step = VideoScenarioStep(
        scenario_id=scenario.id,
        word_category_id=word_category.id,
        step_key="step-1-introduction",
        step_number=1,
        title="Introduction",
    )
    video_asset = VideoScenarioAsset(
        scenario_id=scenario.id,
        asset_kind="video",
        object_key=f"{scenario.id}/1/lesson.mp4",
        content_type="video/mp4",
    )
    subtitle_asset = VideoScenarioAsset(
        scenario_id=scenario.id,
        asset_kind="subtitle",
        object_key=f"{scenario.id}/1/subtitles/en.vtt",
        original_relative_path="subtitles/en.vtt",
        content_type="text/vtt",
    )
    db_session.add_all([step, video_asset, subtitle_asset])
    db_session.flush()

    db_session.add_all(
        [
            VideoScenarioStepTiming(
                step_id=step.id, position=0, start_ms=0, end_ms=25000
            ),
            VideoScenarioSubtitleTrack(
                scenario_id=scenario.id,
                asset_id=subtitle_asset.id,
                language_code="en",
                format="vtt",
                position=0,
                is_default=True,
            ),
            GrammarRuleVideoScenarioStep(grammar_rule_id=grammar_rule.id, step_id=step.id),
        ]
    )
    db_session.commit()

    assert db_session.query(VideoScenario).count() == 1
    assert db_session.query(VideoScenarioAsset).count() == 2
    assert db_session.query(VideoScenarioSubtitleTrack).count() == 1
    assert db_session.query(VideoScenarioStepTiming).count() == 1
    assert step.word_category_id == word_category.id
    assert db_session.query(GrammarRuleVideoScenarioStep).count() == 1
    assert video_asset.storage_bucket == "lesson-media"

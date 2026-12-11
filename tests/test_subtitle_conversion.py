from scripts.import_animated_exports import _convert_srt_to_vtt


def test_srt_conversion_produces_browser_ready_vtt(tmp_path):
    source = tmp_path / "subtitles.srt"
    destination = tmp_path / "subtitles.vtt"
    source.write_text(
        "1\n00:00:01,250 --> 00:00:02,500\nHello\n",
        encoding="utf-8",
    )

    _convert_srt_to_vtt(source, destination)

    assert destination.read_text(encoding="utf-8") == (
        "WEBVTT\n\n1\n00:00:01.250 --> 00:00:02.500\nHello\n"
    )
    assert source.read_text(encoding="utf-8").endswith("Hello\n")


def test_srt_conversion_rejects_files_without_timing_cues(tmp_path):
    source = tmp_path / "invalid.srt"
    source.write_text("No cues here", encoding="utf-8")

    try:
        _convert_srt_to_vtt(source, tmp_path / "invalid.vtt")
    except ValueError as error:
        assert "no valid SRT cue timestamps" in str(error)
    else:
        raise AssertionError("Expected invalid SRT to be rejected")

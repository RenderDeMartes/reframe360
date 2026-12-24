import pytest

from reframe360 import sound, speech

TALK = [{"start": 1.0, "end": 3.0, "text": "Hello there.", "words": [[1.0, "Hello"], [1.5, "there."]]},
        {"start": 6.0, "end": 8.0, "text": "This is the lake", "words": [[6.0, "This"], [6.3, "is"], [6.6, "the"], [7.0, "lake"]]}]


def test_pauses_are_where_nobody_talks():
    assert sound.pauses(TALK, 12.0) == [(0.0, 1.0), (2.7, 6.0), (8.0, 12.0)]
    assert sound.pauses([], 5.0) == [(0.0, 5.0)]


def test_captions_follow_the_cuts():
    lines = sound.captions(TALK)
    assert [x[2] for x in lines] == ["Hello there.", "This is the lake"]
    cut = sound.captions(TALK, [(5.0, 9.0, 2.0)])         # only the second sentence, twice as fast
    assert len(cut) == 1 and cut[0][0] == 0.5 and cut[0][2] == "This is the lake"


def test_srt():
    assert sound.srt([(0.5, 3661.25, "Hola")]) == "1\n00:00:00,500 --> 01:01:01,250\nHola\n\n"


def test_the_speech_model_is_fetched_once_and_failures_are_explained(monkeypatch, tmp_path):
    utils = pytest.importorskip("faster_whisper.utils")
    asked, said = [], []

    def fetch(name, local_files_only=False):
        asked.append(local_files_only)
        if local_files_only and not (tmp_path / "model.bin").exists():
            raise FileNotFoundError
        (tmp_path / "model.bin").touch()
        return str(tmp_path)
    monkeypatch.setattr(utils, "download_model", fetch)
    assert speech._folder(said.append) == str(tmp_path) and asked == [True, False] and "480 MB" in said[0]
    assert speech._folder(said.append) == str(tmp_path) and asked == [True, False, True] and len(said) == 1

    def offline(name, local_files_only=False):
        raise OSError("no route to host")
    monkeypatch.setattr(utils, "download_model", offline)
    with pytest.raises(RuntimeError, match="internet"):
        speech._folder(said.append)


def test_sentences_end_at_full_stops_and_pauses():
    words = [(0.0, 0.5, "Look"), (0.5, 1.5, "there."), (1.6, 2.0, "And"), (3.5, 4.0, "here")]
    assert [s["text"] for s in speech.sentences(words)] == ["Look there.", "And", "here"]

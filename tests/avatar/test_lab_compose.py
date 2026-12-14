import json
import shutil
import subprocess

import pytest

from avatar.lab import compose, timeline

pytestmark = pytest.mark.timeout(60)


def test_sections_cover_the_whole_script_in_order_without_gaps():
    found = compose.sections(timeline.timeline())
    assert [name for name, _, _ in found][:3] == ["rest", "turn left and right", "nod"], found[:3]
    assert found[0][1] == 0 and found[-1][2] == 27.0, f"expected 0 to 27 s, got {found[0][1]} to {found[-1][2]}"
    for (_, _, end), (name, start, _) in zip(found, found[1:]):
        assert start == end, f"gap or overlap before {name}: previous ends at {end}, it starts at {start}"


def test_the_graph_names_every_engine_and_escapes_text():
    graph = compose.filter_graph(["A: one", "B's"], timeline.timeline(), "50% test", "C:/Windows/Fonts/arialbd.ttf")
    assert "A\\: one" in graph, "a colon in a name must be escaped for drawtext"
    assert "'B's'" not in graph, "a plain apostrophe would end the drawtext string"
    assert "C\\:/Windows" in graph, "the drive colon of a Windows font path must be escaped"
    assert graph.count("overlay=") == 2


@pytest.mark.slow
def test_two_recordings_become_one_video_of_the_same_length(tmp_path):
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg is not installed")
    script = {"fps": 30, "frames": [{"section": "rest"}] * 15 + [{"section": "nod"}] * 15}
    clips = []
    for name, colour in (("a", "red"), ("b", "blue")):
        path = tmp_path / f"{name}.mp4"
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        f"color=c={colour}:s=720x960:r=30:d=1", "-pix_fmt", "yuv420p", str(path)], check=True)  # fmt: skip
        clips.append((name.upper(), path))
    out = tmp_path / "side.mp4"
    compose.compose(out, clips, script, "test")
    probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries",
                                       "stream=width,height,nb_read_frames", "-of", "json", str(out)],
                                      capture_output=True, text=True, check=True).stdout)["streams"][0]  # fmt: skip
    sizes = compose.layout(2)
    assert (probe["width"], probe["height"]) == (1920, sizes["height"]), probe
    assert sizes["height"] % 2 == 0 and sizes["panel_width"] % 2 == 0 and sizes["panel_height"] % 2 == 0, sizes
    assert int(probe["nb_read_frames"]) == 30, f"expected 30 frames, got {probe['nb_read_frames']}"
    with pytest.raises(FileNotFoundError, match="no recording"):
        compose.compose(out, [("X", tmp_path / "missing.mp4")], script, "test")


def test_a_long_engine_name_is_shrunk_to_fit_under_its_panel():
    names = ["Short", "A very long engine name that would overlap", "Third", "Fourth"]
    graph = compose.filter_graph(names, timeline.timeline(), "t", "f.ttf")
    assert "fontsize=30:x=" in graph, "a short name keeps the full size"
    assert any(f"fontsize={size}:x=" in graph for size in range(10, 30)), "a long name must get a smaller size"

"""Test suite: run with  <ENV_PY> -m pytest -q  (offline; uses the silent TTS engine)."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import auto_annotate  # noqa: E402
import parse_srt  # noqa: E402
import svg_scene  # noqa: E402
import timing  # noqa: E402
import tts  # noqa: E402
import wb_video  # noqa: E402
from render_stream_whiteboard import RenderOptions, SceneRenderer, build_pen_plan, render_scene  # noqa: E402

EXAMPLES = ROOT / "examples"
MONKEY_PNG = EXAMPLES / "scene-01-monkey-mountain-banana.png"
MONKEY_ANN = EXAMPLES / "scene-01-monkey-mountain-banana.annotation.json"
DEMO = EXAMPLES / "demo-bau-troi"
W = tts.Word


# ── SRT / text ───────────────────────────────────────────────
def test_parse_srt_and_grouping():
    srt = "﻿1\n00:00:00,000 --> 00:00:04,000\nMột\n\n2\n00:00:04.500 --> 00:00:31,000\nHai\nba\n\n" \
          "3\n00:00:31,000 --> 00:00:40,000\nBốn\n"
    cues = parse_srt.parse_srt(srt)
    assert [c["text"] for c in cues] == ["Một", "Hai ba", "Bốn"]
    assert cues[1]["startMs"] == 4500
    scenes = parse_srt.group_scenes(cues, 30, 25, 35)
    assert scenes[0]["cueRange"] == [1, 2] and scenes[1]["cueRange"] == [3, 3]


def test_align_handles_merged_and_split_words():
    spoken = [W("Bạn", 100, 400), W("biết", 400, 700), W("năm 2024", 900, 2600), W("có", 2600, 2750),
              W("365", 2750, 3000), W("25", 3000, 3300), W("ngày", 3300, 3600)]
    out = tts.align_to_text("Bạn biết, năm 2024 có 365,25 ngày.", spoken)
    assert [w.text for w in out] == ["Bạn", "biết,", "năm", "2024", "có", "365,25", "ngày."]
    assert out[2].startMs == 900 and out[3].endMs == 2600       # merged word split
    assert out[5].startMs == 2750 and out[5].endMs == 3300      # split word merged
    assert all(a.startMs <= b.startMs for a, b in zip(out, out[1:]))


def test_estimate_and_srt():
    ws = tts.estimate_words("Xin chào. Đây là một câu thử.", 0, 3000)
    assert ws[0].startMs == 0 and ws[-1].endMs <= 3000
    srt = tts.words_to_srt(ws)
    assert "00:00:00,000 -->" in srt and "Xin chào." in srt


# ── timing ───────────────────────────────────────────────────
def _words(text: str, step: int = 300) -> list:
    return [W(t, i * step, i * step + step - 50) for i, t in enumerate(text.split())]


def test_schedule_follows_say_phrases():
    words = _words("Đầu tiên là mặt trời. Sau đó có đám mây trôi. Cuối cùng một người đứng nhìn lên trời.")
    els = [{"sequence": 1, "say": "mặt trời"}, {"sequence": 2, "say": "đám mây"}, {"sequence": 3, "say": "người"}]
    total = timing.schedule(els, words, words[-1].endMs, timing.SyncOptions(first_start_ms=None))
    starts = [e["reveal"]["startMs"] for e in els]
    assert starts == sorted(starts)
    assert abs(starts[1] - (words[8].startMs - 250)) <= 1          # "đám" is word 8
    assert total >= words[-1].endMs
    assert all(900 <= e["reveal"]["durationMs"] <= 4500 for e in els)


def test_schedule_hook_starts_immediately():
    words = _words("Một hai ba bốn năm sáu bảy tám chín mười")
    els = [{"sequence": 1, "say": "năm"}, {"sequence": 2}]
    timing.schedule(els, words, words[-1].endMs)
    assert els[0]["reveal"]["startMs"] <= 150


def test_schedule_draws_in_spoken_order():
    words = _words("Một đứa bé đứng cạnh cái giếng sâu.")
    els = [{"sequence": 1, "say": "cái giếng"}, {"sequence": 2, "say": "đứa bé"}]   # listed out of order
    timing.schedule(els, words, words[-1].endMs, timing.SyncOptions(first_start_ms=None))
    well, kid = (e["reveal"] for e in els)
    assert kid["startMs"] < well["startMs"]                       # drawn when spoken, not in list order
    assert kid["sayMs"] == words[1].startMs and well["sayMs"] == words[5].startMs
    assert kid["startMs"] + kid["durationMs"] <= well["startMs"]


def test_schedule_hook_never_far_ahead_of_its_words():
    words = _words(" ".join(["chữ"] * 12) + " mặt trời", step=400)
    els = [{"sequence": 1, "say": "mặt trời"}]
    timing.schedule(els, words, words[-1].endMs)
    assert els[0]["reveal"]["startMs"] >= words[12].startMs - 250 - 1500


def test_sync_stats_reports_late_drawings():
    rows = {"s1": [{"label": "a", "sayMs": 1000, "drawStartMs": 750, "drawEndMs": 2000},
                   {"label": "b", "sayMs": 2000, "drawStartMs": 2900, "drawEndMs": 3500}]}
    import make_video
    st = make_video.sync_stats(rows)
    assert st["elements"] == 2 and st["late"] == 1 and st["maxLateMs"] == 900
    assert st["worst"][0]["label"] == "b"


def test_find_phrase_fuzzy():
    words = _words("hiện tượng tán xạ Rayleigh rất thú vị")
    assert timing.find_phrase(words, "tán xạ Rayleigh") == 2
    assert timing.find_phrase(words, "tan xa rayleig") == 2


# ── renderer ─────────────────────────────────────────────────
def test_pen_plan_travel_is_not_drawn():
    a = np.array([[0, 0], [10, 0]], np.float32)
    b = np.array([[100, 0], [110, 0]], np.float32)
    pts, draw, rad = build_pen_plan([a, b], spacing=2.0, travel_speed=3.0, radii=[3, 5])
    assert len(pts) == len(draw) == len(rad)
    assert draw[1] and not draw[2]                  # travel samples after the first stroke
    assert rad[-1] == 5 and rad[0] == 3


class _ListSink:
    def __init__(self):
        self.frames = []

    def write(self, f):
        self.frames.append(f.copy())


def test_render_exact_frames_and_mask_invariant():
    import cv2
    img = cv2.imread(str(MONKEY_PNG))
    ann = json.loads(MONKEY_ANN.read_text(encoding="utf-8"))
    opts = RenderOptions(width=480, height=270, fps=10, camera="none", verbose=False)
    r = SceneRenderer(img, ann, opts, bare_tip=True)
    sink = _ListSink()
    n = r.render(sink, total_ms=8600)
    assert n == len(sink.frames) == 86
    paper = r.paper.astype(int)
    # first frame: clean paper, nothing leaked
    assert np.abs(sink.frames[0].astype(int) - paper).max() <= 2
    # while element 1 draws, the last element's region is still blank paper
    last = ann["elements"][-1]
    x0, y0, x1, y1 = r._rect(last["region"])
    mid = sink.frames[int(1.5 * opts.fps)]
    assert np.abs(mid[y0:y1, x0:x1].astype(int) - paper).max() <= 2
    # last frame: full picture
    assert np.abs(sink.frames[-1].astype(int) - r.color[:270, :480].astype(int)).mean() < 1.0


def test_render_scene_writes_video(tmp_path):
    out = tmp_path / "s.mp4"
    act = tmp_path / "s.activity.json"
    opts = RenderOptions(width=320, height=180, fps=10, verbose=False, preset="ultrafast")
    render_scene(MONKEY_PNG, MONKEY_ANN, out, opts, total_ms=3000, activity_path=act)
    info = wb_video.probe_video(out)
    assert (info["width"], info["height"], info["frames"]) == (320, 180, 30)
    assert len(json.loads(act.read_text())["activity"]) == 30


# ── scene builders ───────────────────────────────────────────
def test_auto_annotate_finds_objects():
    ann = auto_annotate.annotate(MONKEY_PNG, k=4)
    assert len(ann["elements"]) == 4
    xs = [e["region"]["x"] for e in ann["elements"]]
    assert xs == sorted(xs)                          # reading order, left to right here
    assert ann["canvas"] == {"width": 1672, "height": 941}


def test_svg_scene_builds_strokes_and_masks(tmp_path):
    png, annp = svg_scene.build(DEMO / "scenes" / "scene-01.svg", tmp_path, width=960)
    ann = json.loads(annp.read_text(encoding="utf-8"))
    assert ann["canvas"] == {"width": 960, "height": 540}
    assert [e["id"] for e in ann["elements"]] == ["title", "sun", "sky", "person"]
    assert ann["elements"][1]["say"] == "mặt trời"
    title = ann["elements"][0]
    assert len(title["strokes"]) > 20               # text is hand-written glyph by glyph...
    assert title["strokes"][-1]["width"] < 6        # ...then the thin underline
    for e in ann["elements"]:
        for s in e["strokes"]:
            p = np.asarray(s["points"])
            assert p[:, 0].min() >= -5 and p[:, 0].max() <= 965 and p[:, 1].max() <= 545
    import cv2
    labels = cv2.imread(str(tmp_path / ann["maskFile"]), cv2.IMREAD_GRAYSCALE)
    assert set(np.unique(labels)) >= {0, 1, 2, 3, 4}



def test_svg_scene_sweep_mode_keeps_one_stroke_per_line(tmp_path):
    _, annp = svg_scene.build(DEMO / "scenes" / "scene-01.svg", tmp_path, width=960, text_mode="sweep")
    title = json.loads(annp.read_text(encoding="utf-8"))["elements"][0]
    assert len(title["strokes"]) == 2
    assert title["strokes"][0]["width"] > 20 and title["strokes"][1]["width"] < 10


def _text_alpha(word: str, size: int = 120) -> np.ndarray:
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 200">'
           f'<text x="40" y="150" font-size="{size}" fill="#000">{word}</text></svg>')
    return svg_scene.render_svg(svg, 800, 200, None)[:, :, 3]


def test_glyph_strokes_cover_the_ink_and_follow_reading_order():
    import cv2
    alpha = _text_alpha("bầu")
    lines = svg_scene.text_lines(alpha)              # a small render may split off the mark
    box = (min(b[0] for b in lines), min(b[1] for b in lines),
           max(b[2] for b in lines), max(b[3] for b in lines))
    strokes = svg_scene.glyph_strokes(alpha, box, 3.0)
    assert strokes and len(strokes) >= 4             # b, a, the marks, u
    ink = alpha > 20
    drawn = np.zeros(ink.shape, np.uint8)
    for s in strokes:
        pts = np.round(np.asarray(s["points"])).astype(np.int32)
        cv2.polylines(drawn, [pts], False, 1, int(s["width"]))
    assert (drawn[ink] > 0).mean() >= 0.9
    cx = [float(np.mean(np.asarray(s["points"])[:, 0])) for s in strokes]
    top = [float(np.max(np.asarray(s["points"])[:, 1])) for s in strokes]
    assert cx[0] == min(cx) and cx[-1] == max(cx)    # starts with "b", ends with "u"
    x0, y0, x1, y1 = box
    marks = [i for i, y in enumerate(top) if y < y0 + 0.4 * (y1 - y0)]
    assert marks and max(marks) < len(strokes) - 1   # the diacritic comes before "u"
    a_strokes = [i for i in range(len(strokes)) if i not in marks and cx[0] < cx[i] < cx[-1]]
    assert a_strokes and min(marks) > min(a_strokes) # ...and right after its base "a"


# ── audio ────────────────────────────────────────────────────
def test_loudness_and_normalize():
    t = np.arange(wb_video.SAMPLE_RATE * 2) / wb_video.SAMPLE_RATE
    a = (0.1 * np.sin(2 * np.pi * 1000 * t)).astype(np.float32)
    st = np.stack([a, a], 1)
    assert abs(wb_video.loudness_lufs(st) - (-20.0)) < 0.3
    assert abs(wb_video.loudness_lufs(wb_video.normalize_loudness(st, -14)) - (-14.0)) < 0.3


# ── end to end ───────────────────────────────────────────────
@pytest.fixture()
def demo_copy(tmp_path):
    d = tmp_path / "demo"
    shutil.copytree(DEMO, d, ignore=shutil.ignore_patterns("build", "out"))
    return d


def test_make_video_end_to_end_silent(demo_copy):
    import make_video
    proj = json.loads((demo_copy / "video.json").read_text(encoding="utf-8"))
    proj["scenes"] = proj["scenes"][:2]
    (demo_copy / "video.json").write_text(json.dumps(proj, ensure_ascii=False), encoding="utf-8")
    rep = make_video.run(demo_copy / "video.json", formats=["portrait", "landscape"], draft=True,
                         engine_override="silent", jobs=2)
    total = sum(s["sec"] for s in rep["scenes"])
    for o in rep["outputs"]:
        assert Path(o["video"]).exists() and Path(o["sheet"]).exists()
        assert abs(o["durationSec"] - total) < 0.1
        assert o["hasAudio"] and abs(o["audioSec"] - o["durationSec"]) < 0.15
    assert Path(rep["srt"]).read_text(encoding="utf-8").startswith("1\n")
    # second run is fully cached (no re-render)
    rep2 = make_video.run(demo_copy / "video.json", formats=["landscape"], draft=True, engine_override="silent")
    assert rep2["durationSec"] == rep["durationSec"]


def test_make_video_external_audio_and_srt(tmp_path):
    """Original workflow: recorded voice + SRT + hand-made annotation."""
    import make_video
    d = tmp_path / "p"
    d.mkdir()
    shutil.copy(MONKEY_PNG, d / "a.png")
    shutil.copy(MONKEY_ANN, d / "a.annotation.json")
    wb_video.save_wav(d / "voice.wav", (0.05 * np.random.default_rng(0).standard_normal((48000 * 6, 2))).astype(np.float32))
    (d / "voice.srt").write_text("1\n00:00:00,200 --> 00:00:02,500\nCon khỉ ngồi trên núi.\n\n"
                                 "2\n00:00:02,600 --> 00:00:05,500\nKhỉ lớn chạy tới cướp chuối.\n", encoding="utf-8")
    (d / "video.json").write_text(json.dumps({
        "title": "Khỉ", "voice": None, "audio": {"file": "voice.wav", "srt": "voice.srt"},
        "formats": ["landscape"], "scenes": [{"id": "s1", "image": "a.png"}]}), encoding="utf-8")
    rep = make_video.run(d / "video.json", draft=True)
    o = rep["outputs"][0]
    assert abs(o["durationSec"] - 6.0) < 0.1            # scene length == audio length (no drift)
    assert abs(o["audioSec"] - 6.0) < 0.15


def test_svg_scene_portrait_uses_long_edge(tmp_path):
    svg = tmp_path / "tall.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 1920">'
                   '<g id="a"><circle cx="540" cy="500" r="100" fill="none" stroke="#222" stroke-width="6"/></g></svg>')
    _, annp = svg_scene.build(svg, tmp_path, width=960)
    assert json.loads(annp.read_text(encoding="utf-8"))["canvas"] == {"width": 540, "height": 960}


def test_hand_exits_sideways_on_tall_frames():
    import cv2
    img = cv2.imread(str(MONKEY_PNG))
    ann = json.loads(MONKEY_ANN.read_text(encoding="utf-8"))
    r = SceneRenderer(img, ann, RenderOptions(width=270, height=480, fps=10, verbose=False))
    x, y = r._hand_rest()
    assert x >= r.W and y < r.H                       # off to the right, not through the caption band
    assert r.hand.h <= int(0.42 * 270) + 1            # hand scaled to the short side


@pytest.mark.parametrize("seed", [3, 4, 5])      # 4 and 5 start the first note before t=0
def test_generated_music(seed):
    import gen_music
    a = gen_music.generate(4.0, "calm", seed=seed)
    assert a.shape == (4 * wb_video.SAMPLE_RATE, 2)
    assert 0.5 < float(np.max(np.abs(a))) <= 0.81


def test_pen_timeline_human_pacing():
    from render_stream_whiteboard import pen_timeline
    # an L-shaped stroke (sharp corner at sample 20), then pen-up travel, then a straight stroke
    a = np.array([[i * 3, 0] for i in range(21)] + [[60, i * 3] for i in range(1, 21)], np.float32)
    b = np.array([[200 + i * 3, 100] for i in range(30)], np.float32)
    pts, draw, rad = build_pen_plan([a, b], spacing=3.0, travel_speed=3.5, radii=[2, 2])
    frames = 400
    idx, up = pen_timeline(pts, draw, frames)
    assert len(idx) == frames == len(up) and idx[-1] == len(pts) - 1
    assert np.all(np.diff(idx) >= 0)                               # never goes back
    per_frame = np.diff(np.concatenate([[0], idx]))
    at = lambda k: int(np.searchsorted(idx, k))                     # noqa: E731  frame reaching sample k
    assert at(23) - at(17) > 1.3 * (at(13) - at(7))               # slower through the corner
    assert at(4) - at(1) > at(10) - at(7)                          # accelerates out of pen-down
    assert up[draw[idx] == 0].mean() > up[draw[idx] == 1].mean()  # hand lifted while travelling
    flat, _ = pen_timeline(pts, draw, frames, human=False)
    assert flat[-1] == len(pts) - 1 and per_frame.sum() == len(pts) - 1


def test_share_video_parts_rebuild_original(tmp_path):
    import hashlib
    import re

    import share_video
    src = tmp_path / "clip.mp4"
    data = np.random.default_rng(3).integers(0, 256, 2_500_000, dtype=np.uint8).tobytes()
    src.write_bytes(data)
    out = tmp_path / "share"
    assert share_video.main([str(src), "--title", "Thử <b>&", "--out-dir", str(out), "--chunk-mb", "1"]) == 0
    page = (out / "index.html").read_text(encoding="utf-8")
    assert "<title>Thử &lt;b&gt;&amp;</title>" in page
    m = json.loads(re.search(r'id="manifest">(.*?)</script>', page, re.S).group(1))
    assert m["size"] == len(data) and m["sha256"] == hashlib.sha256(data).hexdigest()
    assert [p["path"] for p in m["parts"]] == [f"parts/part-{i:02d}.mp4" for i in (1, 2, 3)]
    rebuilt = b"".join((out / p["path"]).read_bytes() for p in m["parts"])
    assert rebuilt == data and all(p["size"] <= 1024 * 1024 for p in m["parts"])


def test_share_video_splits_big_files_over_pages(tmp_path):
    import hashlib
    import re

    import share_video
    src = tmp_path / "long.mp4"
    data = np.random.default_rng(4).integers(0, 256, 5_000_000, dtype=np.uint8).tobytes()
    src.write_bytes(data)
    out = tmp_path / "share"
    assert share_video.main([str(src), "--out-dir", str(out), "--chunk-mb", "1", "--page-mb", "2"]) == 0
    assert not (out / "index.html").exists()
    pages = sorted(out.glob("page-*/index.html"))
    assert [q.parent.name for q in pages] == ["page-1", "page-2", "page-3"]
    ms = [json.loads(re.search(r'id="manifest">(.*?)</script>', q.read_text(encoding="utf-8"), re.S).group(1))
          for q in pages]
    segs = ms[0]["segments"]
    assert all(m["segments"] == segs and m["pages"] == 3 and m["page"] == k for k, m in enumerate(ms, 1))
    assert ms[-1]["sha256"] == hashlib.sha256(data).hexdigest() and ms[-1]["size"] == len(data)
    joined = b""
    for q, m, g in zip(pages, ms, segs):
        seg = b"".join((q.parent / p["path"]).read_bytes() for p in m["parts"])
        assert len(seg) == g["size"] <= 2 * 1024 * 1024 and hashlib.sha256(seg).hexdigest() == g["sha256"]
        joined += seg
    assert joined == data and segs[0]["filename"] == "long-phan-1-of-3.mp4"


def test_hand_leaves_during_pauses_and_fillers_use_them(tmp_path):
    import cv2
    from render_stream_whiteboard import load_label_map
    svg = tmp_path / "s.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 540">'
                   '<g id="a"><path d="M80 270 L260 270" stroke="#222" stroke-width="6" fill="none"/></g>'
                   '<g id="b"><path d="M700 270 L880 270" stroke="#222" stroke-width="6" fill="none"/></g>'
                   '<g id="star" data-filler="1"><circle cx="480" cy="120" r="40" fill="none" stroke="#c33" '
                   'stroke-width="5"/></g></svg>')
    _, annp = svg_scene.build(svg, tmp_path, width=960)
    ann = json.loads(annp.read_text(encoding="utf-8"))
    assert [e.get("filler", False) for e in ann["elements"]] == [False, False, True]
    words = [W("vẽ", 0, 300), W("đường", 300, 600), W("thứ", 5200, 5500), W("hai.", 5500, 5900)]
    ann["elements"][0]["say"], ann["elements"][1]["say"] = "vẽ đường", "thứ hai"
    total = timing.schedule(ann["elements"], words, 5900)
    assert ann["elements"][2]["reveal"]["startMs"] >= 5900     # left for the renderer to place
    img = cv2.imread(str(tmp_path / "s.png"))
    fps = 10
    r = SceneRenderer(img, ann, RenderOptions(width=960, height=540, fps=fps, camera="none", verbose=False),
                      label_map=load_label_map(ann, tmp_path))
    hands, emit = [], r._emit
    r._emit = lambda sink, xy, *a, **k: (hands.append(xy), emit(sink, xy, *a, **k))
    sink = _ListSink()
    assert r.render(sink, total) == len(sink.frames) == round(total * fps / 1000)
    paper = r.paper.astype(int)
    blank = lambda f, el: np.abs(f[r.labels[:540, :960] == el["maskIndex"]].astype(int) - paper).max() <= 2  # noqa: E501,E731
    b, star = ann["elements"][1], ann["elements"][2]
    b_start = int(b["reveal"]["startMs"] * fps / 1000)
    # line "a" takes well under a second, then the hand steps away until "b" is due
    off = [i for i in range(12, b_start - 5) if hands[i] is None]
    assert len(off) >= 10
    assert all(blank(f, b) for f in sink.frames[:b_start])                # invariant: b not before its turn
    first_star = next(i for i, f in enumerate(sink.frames) if not blank(f, star))
    assert 5 < first_star < b_start and not blank(sink.frames[b_start - 1], star)  # doodled in the pause
    assert np.abs(sink.frames[-1].astype(int) - r.color[:540, :960].astype(int)).mean() < 1.0


def test_pen_scratch_is_off_unless_enabled(tmp_path):
    import make_video
    import storyboard
    fps, nf = 30, 60
    voices = [make_video.SceneVoice(None, [], 0)]
    act = [np.ones(nf, np.float32)]                                    # the pen is busy the whole scene
    silent = make_video.build_audio(voices, [nf], fps, {}, tmp_path, act)
    assert silent is None                                              # no voice, no music, no pen -> no track
    on = make_video.build_audio(voices, [nf], fps, {"sfx": {"pen": True}}, tmp_path, act)
    assert on is not None and float(np.max(np.abs(on))) > 1e-3         # opting in still gives the scratch
    assert storyboard._BASE["sfx"]["pen"] is False                     # new storyboard projects start silent

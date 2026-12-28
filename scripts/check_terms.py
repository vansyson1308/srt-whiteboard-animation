#!/usr/bin/env python3
"""Soát cách đọc thuật ngữ trước khi thu giọng.

    $ENV_PY scripts/check_terms.py <dự án>/video.json      # mọi từ nước ngoài trong lời thoại
    $ENV_PY scripts/check_terms.py "NVIDIA" "vi đê ô"      # thử nhanh vài cách viết

Mỗi dòng: từ trên màn hình -> chữ đưa cho máy đọc -> âm vị. Cờ:
  EN   máy vẫn đọc theo giọng Anh (thêm vào lexicon theo cách người Việt hay đọc)
  CỤT  một âm tiết không có nguyên âm (ví dụ "gi")
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vi_terms import TERMS  # noqa: E402
from voice_studio import apply_lexicon, lexicon_entries  # noqa: E402

EN_SIGNS = re.compile(r"[ɚɝθðʊæʌɑɡʒ]|(?<!ə)ɪ|oʊ|dʒ|juː|sː")   # "ây" của tiếng Việt là əɪ
VOWEL = re.compile(r"[aeiouyəɛɔɜɪʊʌæɑ]")
FOREIGN = re.compile(r"[A-Z]{2,}|[A-Za-z][a-z]*[A-Z]|[fjwzFJWZ]|[A-Za-z]+-?\d")


def phonemes(text: str) -> str:
    from vieneu_utils.phonemize_text import phonemize_text
    return " ".join(phonemize_text(f"bạn {text} ạ").split()[1:-1])


def flags(ph: str) -> str:
    out = []
    if EN_SIGNS.search(ph):
        out.append("EN")
    if any(not VOWEL.search(s) for s in ph.split()):
        out.append("CỤT")
    return " ".join(out)


def report(term: str, spoken: str) -> bool:
    ph = phonemes(spoken)
    fl = flags(ph)
    print(f"{fl or 'ok':7} {term:22} -> {spoken:30} {ph}")
    return bool(fl)


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    if len(argv) == 1 and argv[0].endswith(".json"):
        cfg = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
        user = cfg.get("voice", {}).get("lexicon") or {}
        text = " ".join(re.sub(r"\[[^\]]*\]", " ", s["narration"]) for s in cfg["scenes"])
    else:
        user, text = {}, None
    entries = lexicon_entries(user if text else TERMS)
    if text is None:
        return int(any([report(t, apply_lexicon(t, entries)) for t in argv]))
    bad = 0
    known = sorted(user, key=len, reverse=True)
    rest = text
    for k in known:
        pat = re.compile(rf"(?<!\w){re.escape(k)}(?!\w)")
        if pat.search(rest):
            bad += report(k, apply_lexicon(k, entries))
            rest = pat.sub(" ", rest)
    words = sorted({w.strip(",.;:!?()\"'“”…") for w in rest.split()} - {""}, key=str.lower)
    for w in words:
        if not re.search(r"[A-Za-z]", w) or not all(ord(c) < 128 for c in w):
            continue
        spoken = apply_lexicon(w, entries)
        ph = phonemes(spoken)
        if FOREIGN.search(w) or EN_SIGNS.search(ph):
            bad += report(w, spoken)
    bad += in_context(cfg, entries)
    print(f"cần xem lại: {bad}")
    return 0


def in_context(cfg: dict, entries: list) -> int:
    """Đọc cả câu: từ tiếng Việt không dấu (an, so, to, do...) có khi bị máy hiểu là tiếng Anh."""
    from vieneu_utils.phonemize_text import phonemize_text
    bad = 0
    for i, sc in enumerate(cfg["scenes"], 1):
        text = re.sub(r"\[[^\]]*\]", " ", sc["narration"])
        for sent in re.split(r"(?<=[.!?:;])\s+", text):
            spoken = apply_lexicon(sent, entries)
            ws, ph = spoken.split(), phonemize_text(spoken).split()
            hits = [k for k, s in enumerate(ph) if EN_SIGNS.search(s) or not VOWEL.search(s)]
            for k in hits:
                near = ws[max(0, k - 2):k + 3] if len(ws) == len(ph) else ws[:12]
                print(f"CÂU     cảnh {i:<3} {ph[k]:14} ... {' '.join(near)}")
                bad += 1
    return bad


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

"""Cách người Việt đọc thuật ngữ công nghệ và tên riêng nước ngoài.

Dùng trong ``lexicon`` của dự án:

    from vi_terms import lexicon_for
    LEXICON = lexicon_for({"VAI-1.3": "vi ây ai một chấm ba"})     # mục riêng của dự án thắng

``spell("VMLU")`` đánh vần chữ viết tắt theo tên chữ cái kiểu Việt: "vi em eo iu".
Mọi cách viết ở đây đã được dò qua bộ phiên âm của VieNeu. Ba bẫy đã gặp:
  - "gi" đứng riêng bị đọc thành "z" cụt, mất nguyên âm: viết "di".
  - "tr" đọc giọng Bắc thành "ch" ("Nemotron" nghe ra "nê mô chon"): tách thành "tờ r", tức "nê mô tờ ron".
  - "vin", "un", "oép", "síc" bị đọc sai dấu hoặc tách đôi: xem ``python scripts/check_terms.py "từ"``.
"""
from __future__ import annotations

import re

LETTERS = {
    "A": "ây", "B": "bi", "C": "xi", "D": "đi", "E": "i", "F": "ép", "G": "di", "H": "hát", "I": "ai", "J": "giây",
    "K": "cây", "L": "eo", "M": "em", "N": "en", "O": "ô", "P": "pi", "Q": "kiu", "R": "a", "S": "ét", "T": "ti",
    "U": "iu", "V": "vi", "W": "đắp liu", "X": "ích", "Y": "quai", "Z": "dét",
}
DIGITS = dict(zip("0123456789", "không một hai ba bốn năm sáu bảy tám chín".split()))

# Tên và từ đọc thành tiếng (không đánh vần); chữ viết tắt thông thường thì để spell() lo.
TERMS = {
    "NVIDIA": "en vi đi ây", "AMD": "ây em đi", "Intel": "in teo", "Qualcomm": "quan com",
    "OpenAI": "ô pần ây ai", "Anthropic": "an thờ rô pích", "Google": "gu gồ", "Microsoft": "mai cờ rô xóp",
    "Meta": "mê ta", "Alibaba": "a li ba ba", "Apple": "áp pồ", "Amazon": "a ma dôn",
    "ChatGPT": "chát di pi ti", "GPT": "di pi ti", "GPT-OSS": "di pi ti ô ét ét", "Gemini": "giem mi nai", "Gemma": "giem ma",
    "Claude": "cờ lốt", "Qwen": "quen", "DeepSeek": "đíp xích", "Llama": "la ma", "Kimi": "ki mi", "Mistral": "mít tờ ran",
    "Nemotron": "nê mô tờ ron", "Super": "xu pơ", "Ultra": "ân tờ ra", "Flash": "phờ lát",
    "GPU": "di pi iu", "CPU": "xi pi iu", "TPU": "ti pi iu", "GLM": "di eo em", "KV cache": "cây vi cát",
    "MMLU": "em em eo iu", "AIME": "ây ai em i", "JPEG": "giây péc",
    "token": "tô ken", "chatbot": "chát bót", "video": "vi đê ô", "camera": "ca mê ra", "bit": "bít",
    "gigabyte": "ghi ga bai", "megabyte": "mê ga bai", "chip": "chíp", "laptop": "láp tóp", "startup": "xờ tát ắp",
    "Viettel": "viết teo", "VinSmart": "vinn xờ mát", "MISA": "mi sa", "FPT": "ép pê tê",
    "Singapore": "xinh ga po", "New York": "niu oóc", "Stanford": "xờ tan phót", "Hugging Face": "hắc ghinh phây",
}


def spell(term: str) -> str:
    """Đánh vần chữ viết tắt kiểu Việt; số 0-9 đọc rời, dấu chấm giữa hai số đọc "chấm"."""
    out = []
    for m in re.finditer(r"\d+\.\d+|\d+|[A-Za-z]", term):
        s = m.group(0)
        if s[0].isdigit():
            whole, _, frac = s.partition(".")
            out.append(whole if len(whole) > 1 else DIGITS[whole])
            if frac:
                out.append("chấm " + " ".join(DIGITS[c] for c in frac))
        else:
            out.append(LETTERS[s.upper()])
    return " ".join(out)


def lexicon_for(extra: dict | None = None) -> dict:
    """Từ điển chung + mục của dự án (mục của dự án thắng)."""
    return {**TERMS, **(extra or {})}

"""Turn 人物#N phrases in a knowledge sentence into names or placeholders."""

from __future__ import annotations

import re

UNNAMED = "某位常出现的人"
STEMS = "甲乙丙丁戊己庚辛壬癸"

_CHUNK = re.compile(
    r"人物#(\d+)\s*至\s*#(\d+)|人物#(\d+)((?:、#\d+)+)|人物#(\d+)"
)
_HASH = re.compile(r"#(\d+)")


def mention_numbers(text: str) -> list[int]:
    numbers: list[int] = []
    for _, _, nums in _chunks(text):
        numbers.extend(nums)
    return numbers


def render_text(text: str, names: dict[int, str]) -> str:
    body = text or ""
    chunks = _chunks(body)
    unnamed: list[int] = []
    for _, _, nums in chunks:
        for number in nums:
            if _given(names, number) or number in unnamed:
                continue
            unnamed.append(number)
    multi = len(unnamed) >= 2
    index = {number: pos for pos, number in enumerate(unnamed)}
    parts: list[str] = []
    prev = 0
    for start, end, nums in chunks:
        parts.append(body[prev:start])
        parts.append("、".join(_label(number, names, multi, index) for number in nums))
        prev = end
    parts.append(body[prev:])
    return "".join(parts)


def _chunks(text: str) -> list[tuple[int, int, list[int]]]:
    found: list[tuple[int, int, list[int]]] = []
    for match in _CHUNK.finditer(text or ""):
        if match.group(1) is not None:
            start_n = int(match.group(1))
            end_n = int(match.group(2))
            nums = list(range(start_n, end_n + 1)) if start_n <= end_n else [start_n, end_n]
        elif match.group(3) is not None:
            nums = [int(match.group(3))] + [int(n) for n in _HASH.findall(match.group(4))]
        else:
            nums = [int(match.group(5))]
        found.append((match.start(), match.end(), nums))
    return found


def _given(names: dict[int, str], number: int) -> str:
    raw = names.get(number)
    if not isinstance(raw, str):
        return ""
    return raw.strip()


def _label(number: int, names: dict[int, str], multi: bool, index: dict[int, int]) -> str:
    name = _given(names, number)
    if name:
        return name
    if not multi:
        return UNNAMED
    pos = index[number]
    if pos < len(STEMS):
        return f"{UNNAMED}（{STEMS[pos]}）"
    return f"{UNNAMED}（{pos + 1}）"

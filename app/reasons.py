"""Why something did not work, in words for the person at the window.

Pillow, PyMuPDF and Python explain themselves in English, with full paths.
"""
from __future__ import annotations

import re

_KNOWN = (
    (r"cannot identify image", "этот формат программа не читает. Сохраните картинку "
                               "как PNG или JPEG и вставьте снова."),
    (r"decompression bomb", "картинка слишком большая, уменьшите её и вставьте снова."),
    (r"encrypted|needs? password", "файл закрыт паролем. Снимите пароль и откройте снова."),
    (r"no space left|errno 28|winerror 112", "на диске не осталось места."),
    (r"errno 21|is a directory", "под этим именем уже есть папка."),
    (r"permission denied|errno 13|winerror (5|32|33)\b|being used by another",
     "нет доступа. Файл открыт в другой программе или папка закрыта для записи."),
    (r"no such file|errno 2\b|winerror [23]\b|cannot find",
     "файл или папка не нашлись: их перенесли, удалили или отключён диск."),
    (r"truncated|failed to open file|broken|unrecognized data|corrupt|not a pdf",
     "файл повреждён или скачан не до конца."),
)
_QUOTED = re.compile(r"'[^']*'|\"[^\"]*\"")


def plain(error: Exception | str) -> str:
    """The reason as the end of a phrase: it starts with a small letter."""
    words = _QUOTED.sub("", str(error))  # a path may say anything
    for pattern, reason in _KNOWN:
        if re.search(pattern, words, re.IGNORECASE):
            return reason
    if re.search("[а-яё]", words, re.IGNORECASE):
        return str(error)  # our own, or of a Russian Windows
    last = (str(error).strip().splitlines() or [type(error).__name__])[-1]
    return f"неожиданный сбой. Подробности: {last}"


def sentence(error: Exception | str) -> str:
    text = plain(error)
    return text[:1].upper() + text[1:]

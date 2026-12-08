"""Hashes determinísticos para auditoria e reprodutibilidade.

Todo resultado gravado é ligado a: hash dos dados + hash dos parâmetros +
versão do código + semente. Mesma entrada => mesmo hash => mesmo resultado.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


def stable_json(obj: Any) -> str:
    """JSON canônico (chaves ordenadas, sem espaços) para hash estável."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def hash_obj(obj: Any) -> str:
    return hashlib.sha256(stable_json(obj).encode("utf-8")).hexdigest()


def hash_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        while block := fh.read(chunk):
            h.update(block)
    return h.hexdigest()

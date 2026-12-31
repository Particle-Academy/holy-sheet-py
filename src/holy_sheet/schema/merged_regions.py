"""The same merge-address contract at validation and at reader export."""
from __future__ import annotations

import re
from typing import Any

from ..helpers.php import is_list, type_of
from ..workbook.cell_address import CellAddress

_HINT = 'A merged region is an object: {"start":"A1","end":"D1"}. Use A1 cell addresses on this sheet.'


def is_address(value: Any) -> bool:
    # Check the literal A1 spelling before the runtimes trim or uppercase it.
    if not isinstance(value, str) or len(value) > 40 or re.fullmatch(r"[A-Za-z]+[0-9]+", value) is None:
        return False
    cell = CellAddress.parse(value)
    return cell is not None and cell[0] <= 16383 and 1 <= cell[1] <= 1048576


def problems(regions: Any) -> list[tuple[str, str, str, Any, str]]:
    # PHP decodes both [] and {} as its empty array, as for dataValidations.
    if not (is_list(regions) or (isinstance(regions, dict) and not regions)):
        return [("", "a list of merged regions", type_of(regions), regions,
                 'mergedRegions is a list: [{"start":"A1","end":"D1"}].')]
    out = []
    for k, merge in enumerate(regions if is_list(regions) else []):
        if not isinstance(merge, dict) and not (is_list(merge) and not merge):
            out.append((f"[{k}]", "object {start, end}", type_of(merge), merge, _HINT))
            continue
        for key in ("start", "end"):
            address = merge.get(key) if isinstance(merge, dict) else None
            if not is_address(address):
                out.append((f"[{k}].{key}", "an A1 cell address", type_of(address), address, _HINT))
    return out

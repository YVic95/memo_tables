"""Canonical content hashing for learner exercises (plan §6 Step 8).

The writer (Phase 3) hashes exercise *content* before inserting an
``exercises`` row so retries are idempotent: the unique constraint
``uq_exercises_rule_kind_content_hash`` turns a duplicate insert into
"already generated — reuse". The hash preimage is the canonical JSON of
the content mapping with generated ids removed, and it must include
``scenario_step_id`` so the same content generated for two different
linked steps (fan-out, plan §11.5) does not collide.
"""

import hashlib
import json
import uuid
from collections.abc import Mapping
from typing import Any

_STRIPPED_KEYS = {"id", "content_hash"}


def _canonicalize(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            key: _canonicalize(value[key])
            for key in sorted(value)
            if key not in _STRIPPED_KEYS
        }
    if isinstance(value, (list, tuple)):
        return [_canonicalize(item) for item in value]
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def compute_content_hash(content: Mapping[str, Any]) -> str:
    """SHA-256 hex digest of the canonical JSON encoding of ``content``.

    Keys are sorted recursively, ``id``/``content_hash`` keys are removed
    at every level (generated database ids are not content), list order is
    significant (positions encode order), and the input is not mutated.
    """
    canonical = json.dumps(
        _canonicalize(content),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

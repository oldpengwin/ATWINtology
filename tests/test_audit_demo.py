from __future__ import annotations

import pytest

from atwintology.demo import seed_demo
from atwintology.errors import ConflictError


def test_real_owner_without_observations_cannot_be_seeded_or_reset(runtime):
    runtime.service.define(
        owner="real",
        scope="human",
        term="private",
        definition="not a demo owner",
    )
    for reset in (False, True):
        with pytest.raises(ConflictError):
            seed_demo(runtime, owner="real", reset=reset)


def test_demo_flag_delete_is_exact(runtime):
    runtime.service.db.meta_set("demo_owner:demo", "1")
    runtime.service.db.meta_set("demo_owner:demo_extra", "1")
    seed_demo(runtime, owner="demo", reset=True)
    assert runtime.service.db.meta_get("demo_owner:demo_extra") == "1"

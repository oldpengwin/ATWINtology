from __future__ import annotations

import pytest

from atwintology.api import _path_int
from atwintology.errors import NotFoundError
from test_api import request, serve


def test_path_int_refuses_non_ascii_and_over_limit_digits():
    for tail in ("\u00b2", "9" * 5000):
        with pytest.raises(NotFoundError):
            _path_int(f"/api/v1/clarifications/{tail}")


def test_invalid_path_int_stays_a_404_not_a_500(runtime):
    with serve(runtime) as port:
        status, _, payload, _ = request(
            port, "GET", "/api/v1/clarifications/%C2%B2"
        )
        assert status == 404, payload


def test_unparseable_request_target_does_not_escape_the_handler(runtime):
    with serve(runtime) as port:
        status, _, payload, _ = request(port, "GET", "//[")
        assert status in {400, 404}, (status, payload)

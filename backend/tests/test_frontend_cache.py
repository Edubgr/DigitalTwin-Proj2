"""Frontend updates must not mix old shared state with new control scripts."""

import main
import pytest
from fastapi.testclient import TestClient


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/urdf",
        "/robot",
        "/static/js/dashboard/state.js",
        "/static/js/dashboard/telemetry.js",
        "/static/js/gripper.js",
        "/static/js/viewer/app.js",
        "/static/css/index.css",
    ],
)
def test_frontend_cache_is_revalidated_even_for_unchanged_assets(path):
    # No lifespan: these HTTP checks must not connect to the physical robot.
    client = TestClient(main.app)
    response = client.get(path)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["etag"]

    conditional = client.get(path, headers={"If-None-Match": response.headers["etag"]})
    assert conditional.headers["cache-control"] == "no-cache"
    assert conditional.status_code == (304 if path.startswith("/static/") else 200)

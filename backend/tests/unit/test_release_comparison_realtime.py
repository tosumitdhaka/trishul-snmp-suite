"""Exercise the historical benchmark without images, packets, or credentials."""
from pathlib import Path
import runpy
from types import SimpleNamespace

import pytest


@pytest.mark.parametrize("version", ["1.4.1", "2.0.0", "2.5.3", "modern-override"])
def test_historical_comparison_skips_only_realtime(monkeypatch, version):
    script = Path(__file__).resolve().parents[3] / "scripts/benchmark_release_comparison.py"
    bench = runpy.run_path(str(script))
    env = bench["benchmark_release"].__globals__
    spec = bench["ReleaseSpec"]("old_line", "fixture", f"fixture:{version}", 8000, "unused", "unused")
    monkeypatch.setitem(env, "wait_for_http", lambda *a, **kw: (0, {"version": version}))
    for fn in ("docker_remove_container", "docker_remove_volume", "docker_logs", "docker_image_size_bytes", "run"):
        monkeypatch.setitem(env, fn, lambda *a, **kw: None)
    if version not in {"1.4.1", "2.0.0"}:
        class WrongMarker:
            async def __aenter__(self):
                return SimpleNamespace(subprotocol=None)
            async def __aexit__(self, *args):
                pass
        monkeypatch.setattr(env["websockets"], "connect", lambda *a, **kw: WrongMarker())
    else:
        monkeypatch.setitem(env, "measure_ws_handshake", lambda *a, **kw: pytest.fail("legacy WS attempted"))
    monkeypatch.setitem(env, "measure_ws_trap_delivery", lambda *a, **kw: pytest.fail("legacy WS attempted"))
    monkeypatch.setitem(env, "time_request", lambda *a, **kw: ([1.0], [{"token": "fixture"}]))
    class Response:
        def __init__(self, payload):
            self.payload = payload
        def raise_for_status(self):
            pass
        def json(self):
            return self.payload
    class Session:
        headers = {}
        pages = iter([{"data": []}, {"data": [{}]}, {}])
        def get(self, *a, **kw):
            return Response(next(self.pages))
    monkeypatch.setattr(env["requests"], "Session", Session)
    result = bench["benchmark_release"](spec, [])
    if version not in {"1.4.1", "2.0.0"}:
        assert result["status"] == "failed"
        assert "did not select the trishul-auth" in result["error"]
        assert "trap" not in result
        return
    assert result.get("error") is None
    assert result["status"] == "incomplete"
    assert result["websocket"]["status"] == "unsupported"
    assert result["trap"]["ws_status"] == "unsupported"
    assert result["trap"]["after_count"] == 1
    assert "delivery_ms" not in result["trap"]
    assert "mib_upload" in result and "stats" in result
    assert bench["realtime_capability"]({"version": "2.5.3"}, spec.image) is None

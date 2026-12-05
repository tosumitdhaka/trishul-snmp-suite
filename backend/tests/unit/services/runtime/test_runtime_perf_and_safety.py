from __future__ import annotations

import asyncio
import time

import pytest

pytestmark = pytest.mark.unit


def _activate_runtime_bundle(isolated_db):
    from app.services.bundles import BundleCompileRequest, BundleService

    service = BundleService(isolated_db["settings"])
    result = service.compile_bundle(
        BundleCompileRequest(
            mib_names=["SNMPv2-MIB", "IF-MIB"],
            activate=True,
        )
    )
    return result["activation"]["bundle"]


def test_bundle_state_tracks_id_and_load_active_bundle_uses_in_memory_cache(
    isolated_db,
    monkeypatch,
):
    from app.services import bundle_state, runtime as runtime_module
    from trishul_snmp.mib import load_bundle

    active_bundle = _activate_runtime_bundle(isolated_db)
    service = runtime_module.RuntimeService(isolated_db["settings"])

    # Clear cache and verify first load uses lazy=True and populates bundle_state.
    bundle_state.set_bundle(None)
    assert bundle_state.get_bundle_with_id() == (None, None)

    disk_calls: list[tuple[str, bool]] = []

    def tracking_loader(path, *, lazy=False):
        disk_calls.append((str(path), bool(lazy)))
        return load_bundle(path, lazy=lazy)

    monkeypatch.setattr(runtime_module, "load_bundle", tracking_loader)

    first_bundle, first_identity = service._load_active_bundle()
    assert first_bundle is not None
    assert first_identity["id"] == active_bundle["id"]
    assert disk_calls == [(active_bundle["storage_path"], True)]
    assert bundle_state.get_bundle_with_id() == (first_bundle, active_bundle["id"])

    # Second call must return the cached in-memory MibBundle with zero disk I/O.
    second_bundle, second_identity = service._load_active_bundle()
    assert second_bundle is first_bundle
    assert second_identity["id"] == active_bundle["id"]
    assert len(disk_calls) == 1

    # Backward-compatible set_bundle(bundle) without bundle_set_id still hits cache by source path.
    bundle_state.set_bundle(first_bundle)
    assert bundle_state.get_bundle_with_id() == (first_bundle, None)
    third_bundle, _ = service._load_active_bundle()
    assert third_bundle is first_bundle
    assert len(disk_calls) == 1


def test_client_pool_is_reused_across_manager_ops_and_closed_on_shutdown(
    isolated_db,
    monkeypatch,
):
    from app.services import runtime as runtime_module
    from trishul_snmp.types import ErrorStatus, IntegerValue, Response, VarBind

    _activate_runtime_bundle(isolated_db)

    vb = VarBind(oid=(1, 3, 6, 1, 2, 1, 1, 1, 0), value=IntegerValue(1))
    resp = Response(request_id=1, error_status=ErrorStatus.NO_ERROR, error_index=0, varbinds=(vb,))

    class FakePool:
        instances: list["FakePool"] = []

        def __init__(self, *, bundle=None):
            self._bundle = bundle
            self.opened = 0
            self.closed = 0
            self.calls: list[tuple[str, tuple]] = []
            FakePool.instances.append(self)

        async def open(self):
            self.opened += 1

        async def close(self):
            self.closed += 1

        async def get(self, host, *targets, **kwargs):
            self.calls.append(("get", (host, targets, kwargs)))
            return resp

        async def get_next(self, host, *targets, **kwargs):
            self.calls.append(("get_next", (host, targets, kwargs)))
            return resp

        async def get_bulk(self, host, *targets, **kwargs):
            self.calls.append(("get_bulk", (host, targets, kwargs)))
            return resp

        async def iter_walk(self, host, root, **kwargs):
            self.calls.append(("iter_walk", (host, root, kwargs)))
            for i in range(5):
                yield VarBind(oid=(1, 3, 6, 1, 2, 1, 1, i), value=IntegerValue(i))

    monkeypatch.setattr(runtime_module, "SnmpClientPool", FakePool)
    monkeypatch.setattr(runtime_module, "V2cManager", None)

    async def scenario():
        service = runtime_module.RuntimeService(isolated_db["settings"])
        await service.manager_get(host="127.0.0.1", port=1161, community="public", targets=["1.3.6.1.2.1.1.1.0"])
        await service.manager_get_next(host="127.0.0.1", port=1161, community="public", targets=["1.3.6.1.2.1.1.1.0"])
        await service.manager_get_bulk(host="127.0.0.1", port=1161, community="public", targets=["1.3.6.1.2.1.1.1.0"])
        walk_res = await service.manager_walk(
            host="127.0.0.1",
            port=1161,
            community="public",
            root="1.3.6.1.2.1.1",
            max_oids=3,
        )
        assert walk_res["count"] == 3
        assert walk_res["truncated"] is True
        assert len(FakePool.instances) == 1
        assert FakePool.instances[0].opened == 1
        assert len(FakePool.instances[0].calls) == 4

        await service.shutdown()
        assert FakePool.instances[0].closed == 1

    asyncio.run(scenario())


def test_manager_walk_enforces_wall_clock_timeout_and_catches_tsnmp_errors(
    isolated_db,
    monkeypatch,
):
    from app.services import runtime as runtime_module
    from trishul_snmp import ErrorStatus, InvalidOidError, WalkError

    class SlowPool:
        def __init__(self, *, bundle=None):
            self._bundle = bundle

        async def open(self):
            return None

        async def close(self):
            return None

        async def iter_walk(self, host, root, **kwargs):
            del host, root, kwargs
            await asyncio.sleep(5)
            if False:
                yield  # pragma: no cover

    monkeypatch.setattr(runtime_module, "SnmpClientPool", SlowPool)
    monkeypatch.setattr(runtime_module, "V2cManager", None)

    async def timeout_scenario():
        service = runtime_module.RuntimeService(isolated_db["settings"])
        try:
            with pytest.raises(runtime_module.RuntimeServiceError, match="timed out"):
                await service.manager_walk(
                    host="127.0.0.1",
                    port=1161,
                    community="public",
                    root="1.3.6.1.2.1.1",
                    walk_timeout=0.05,
                )
        finally:
            await service.shutdown()

    asyncio.run(timeout_scenario())

    class ErrorPool:
        def __init__(self, *, bundle=None):
            self._bundle = bundle

        async def open(self):
            return None

        async def close(self):
            return None

        async def get(self, host, *targets, **kwargs):
            del host, targets, kwargs
            raise InvalidOidError("bad oid")

        async def iter_walk(self, host, root, **kwargs):
            del host, root, kwargs
            raise WalkError("oid not increasing", error_status=ErrorStatus.GEN_ERR, error_index=1)
            if False:
                yield  # pragma: no cover

    monkeypatch.setattr(runtime_module, "SnmpClientPool", ErrorPool)

    async def error_scenario():
        service = runtime_module.RuntimeService(isolated_db["settings"])
        try:
            with pytest.raises(runtime_module.RuntimeServiceError, match="bad oid"):
                await service.manager_get(
                    host="127.0.0.1",
                    port=1161,
                    community="public",
                    targets=["1.3.6.1.2.1.1.1.0"],
                )
            with pytest.raises(runtime_module.RuntimeServiceError, match="oid not increasing"):
                await service.manager_walk(
                    host="127.0.0.1",
                    port=1161,
                    community="public",
                    root="1.3.6.1.2.1.1",
                )
        finally:
            await service.shutdown()

    asyncio.run(error_scenario())


def test_set_responder_objects_replace_clears_source_and_reapplies_rules(isolated_db):
    from app.services.runtime import RuntimeRuleSpec, RuntimeService
    from trishul_snmp import CounterRule, InMemoryObjectSource
    from trishul_snmp.types import Counter32Value, IntegerValue

    service = RuntimeService(isolated_db["settings"])
    source = InMemoryObjectSource()
    old_oid = (1, 3, 6, 1, 2, 1, 1, 1, 0)
    new_oid = (1, 3, 6, 1, 2, 1, 1, 5, 0)
    rule_oid = (1, 3, 6, 1, 2, 1, 2, 2, 1, 10, 1)

    rule = CounterRule(start=42, increment=1, value_type=Counter32Value)
    source.set_object(old_oid, IntegerValue(1))
    source.set_object(rule_oid, rule)
    service._responder_source = source
    service._responder_rules = [
        RuntimeRuleSpec(
            target="1.3.6.1.2.1.2.2.1.10.1",
            oid=rule_oid,
            kind="counter",
            definition={"kind": "counter"},
            rule=rule,
        )
    ]

    asyncio.run(
        service.set_responder_objects(
            objects=[{"target": "1.3.6.1.2.1.1.5.0", "value": {"type": "integer", "value": 99}}],
            replace=True,
        )
    )
    assert source.lookup_exact(old_oid) is None
    assert source.lookup_exact(new_oid).value == 99
    assert source.lookup_exact(rule_oid).value == 42


def test_same_address_checks_wildcard_existing_binding(isolated_db):
    from app.services.runtime import RuntimeBinding, RuntimeService

    service = RuntimeService(isolated_db["settings"])
    service._responder_binding = RuntimeBinding(host="0.0.0.0", port=1161, communities=None, bundle_set_id=None)
    service._listener_binding = RuntimeBinding(host="", port=1162, communities=None, bundle_set_id=None)

    assert asyncio.run(service._same_responder_address(host="127.0.0.1", port=1161)) is True
    assert asyncio.run(service._same_responder_address(host="127.0.0.1", port=1162)) is False
    assert asyncio.run(service._same_listener_address(host="127.0.0.1", port=1162)) is True
    assert asyncio.run(service._same_listener_address(host="127.0.0.1", port=1163)) is False


def test_serialize_event_preserves_rfc3584_v1_trap_fields_and_oid(isolated_db):
    from app.services.runtime import RuntimeService
    from trishul_snmp.notify import NotificationEvent

    service = RuntimeService(isolated_db["settings"])

    # Generic trap (linkDown = 2)
    v1_generic = NotificationEvent(
        request_id=0,
        community="public",
        source_address=("192.0.2.10", 50000),
        pdu_type="trap-v1",
        varbinds=(),
        notification_oid=None,
        notification_name=None,
        notification_description=None,
        uptime=None,
        enterprise=(1, 3, 6, 1, 4, 1, 8072),
        agent_addr="192.0.2.10",
        generic_trap=2,
        specific_trap=0,
        timestamp=12345,
    )
    serialized_generic = service._serialize_event(v1_generic, direction="received")
    assert serialized_generic["notification_oid"] == "1.3.6.1.6.3.1.1.5.3"
    assert serialized_generic["uptime"] == 12345
    assert serialized_generic["enterprise"] == "1.3.6.1.4.1.8072"
    assert serialized_generic["agent_addr"] == "192.0.2.10"
    assert serialized_generic["generic_trap"] == 2
    assert serialized_generic["specific_trap"] == 0
    assert serialized_generic["timestamp"] == 12345

    # Enterprise-specific trap (generic_trap = 6, specific_trap = 7) -> enterprise.0.7
    v1_enterprise = NotificationEvent(
        request_id=0,
        community="public",
        source_address=("192.0.2.10", 50000),
        pdu_type="trap-v1",
        varbinds=(),
        notification_oid=None,
        notification_name=None,
        notification_description=None,
        uptime=None,
        enterprise=(1, 3, 6, 1, 4, 1, 9999),
        agent_addr="192.0.2.10",
        generic_trap=6,
        specific_trap=7,
        timestamp=54321,
    )
    serialized_ent = service._serialize_event(v1_enterprise, direction="received")
    assert serialized_ent["notification_oid"] == "1.3.6.1.4.1.9999.0.7"
    assert serialized_ent["enterprise"] == "1.3.6.1.4.1.9999"


def test_recent_events_clear_and_remove_and_stats_broadcast_throttling(
    isolated_db,
    monkeypatch,
):
    from app.services import runtime as runtime_module
    from trishul_snmp.types import IntegerValue, NullValue
    from trishul_snmp.wire.message import SnmpMessage
    from trishul_snmp.wire.pdu import Pdu, PduType, RawVarBind

    service = runtime_module.RuntimeService(isolated_db["settings"])
    service._recent_events.append({"event_id": 1, "direction": "received"})
    service._recent_events.append({"event_id": 2, "direction": "sent"})
    service._recent_events.append({"event_id": 3, "direction": "received"})

    service.remove_recent_event(1)
    assert [e["event_id"] for e in service._recent_events] == [2, 3]

    service.clear_recent_events(direction="received")
    assert [e["event_id"] for e in service._recent_events] == [2]

    broadcast_calls: list[float] = []
    monkeypatch.setattr(
        runtime_module,
        "schedule_stats_broadcast",
        lambda *, settings: broadcast_calls.append(time.monotonic()),
    )

    request = SnmpMessage(
        version=1,
        community="public",
        pdu=Pdu(
            pdu_type=PduType.GET,
            request_id=1,
            error_status=0,
            error_index=0,
            varbinds=(RawVarBind(oid=(1, 3, 6, 1, 2, 1, 1, 1, 0), value=NullValue()),),
        ),
    )
    response = SnmpMessage(
        version=1,
        community="public",
        pdu=Pdu(
            pdu_type=PduType.RESPONSE,
            request_id=1,
            error_status=0,
            error_index=0,
            varbinds=(RawVarBind(oid=(1, 3, 6, 1, 2, 1, 1, 1, 0), value=IntegerValue(1)),),
        ),
    )

    async def burst():
        service._stats_broadcast_interval = 0.1
        for _ in range(10):
            service._record_responder_request(request, response)
        # Only 1 immediate broadcast during the burst; trailing flush is pending.
        assert len(broadcast_calls) == 1
        await asyncio.sleep(0.15)
        assert len(broadcast_calls) == 2
        await service.shutdown()

    asyncio.run(burst())


def test_run_responder_and_listener_close_on_unexpected_exception(isolated_db):
    from app.services.runtime import RuntimeService

    class FailingResponder:
        def __init__(self):
            self.closed = False

        async def serve_forever(self):
            raise RuntimeError("boom responder")

        async def close(self):
            self.closed = True

    class FailingListener:
        def __init__(self):
            self.closed = False

        def __aiter__(self):
            return self

        async def __anext__(self):
            raise RuntimeError("boom listener")

        async def close(self):
            self.closed = True

    async def scenario():
        service = RuntimeService(isolated_db["settings"])
        resp = FailingResponder()
        service._responder = resp
        await service._run_responder(resp)
        assert resp.closed is True
        assert service._responder is None
        assert service._responder_last_error == "boom responder"

        lst = FailingListener()
        service._listener = lst
        await service._run_listener(lst)
        assert lst.closed is True
        assert service._listener is None
        assert service._listener_last_error == "boom listener"

    asyncio.run(scenario())


def test_set_responder_objects_restores_previous_objects_on_live_update_error(isolated_db):
    from app.services.runtime import RuntimeObjectSpec, RuntimeService, RuntimeServiceError
    from trishul_snmp.types import IntegerValue

    service = RuntimeService(isolated_db["settings"])
    original_spec = RuntimeObjectSpec(
        target="1.3.6.1.2.1.1.1.0",
        oid=(1, 3, 6, 1, 2, 1, 1, 1, 0),
        value=IntegerValue(1),
    )
    service._responder_objects = [original_spec]

    class FailingResponder:
        def __init__(self) -> None:
            self.objects = [("1.3.6.1.2.1.1.1.0", IntegerValue(1))]
            self.fail_next = True

        def clear_objects(self) -> None:
            self.objects = []

        def set_objects(self, items) -> None:
            if self.fail_next:
                self.fail_next = False
                raise RuntimeError("live responder update failed")
            self.objects = list(items)

    responder = FailingResponder()
    service._responder = responder

    with pytest.raises(RuntimeServiceError, match="live responder update failed"):
        asyncio.run(
            service.set_responder_objects(
                objects=[{"target": "1.3.6.1.2.1.1.5.0", "value": {"type": "integer", "value": 99}}],
                replace=True,
            )
        )

    assert service._responder_objects == [original_spec]
    assert len(responder.objects) == 1
    assert responder.objects[0][0] == "1.3.6.1.2.1.1.1.0"

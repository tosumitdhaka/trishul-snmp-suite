from __future__ import annotations

import pytest

pytestmark = pytest.mark.unit


def test_validate_upload_batch_rejects_non_mib_oid_dump_and_enables_partial_compile(isolated_db):
    from app.services import mibs_service
    from app.services.bundles import BundleService
    from app.services.state_store import get_state_store

    settings = isolated_db["settings"]
    state = get_state_store()
    bundle_service = BundleService(settings)

    valid_mib = (
        "CERAGON-SAMPLE-MIB DEFINITIONS ::= BEGIN\n"
        "IMPORTS OBJECT-TYPE FROM SNMPv2-SMI;\n"
        "END\n"
    ).encode("utf-8")
    oid_dump = (
        "genEquipLastCfgTimeStamp .1.3.6.1.4.1.2281.10.1.1.1 (ASN_INTEGER)\n"
        "genEquipRealTimeandDate .1.3.6.1.4.1.2281.10.1.1.2 (ASN_OCTET_STR)\n"
    ).encode("utf-8")

    payload = mibs_service.validate_upload_batch(
        [("CERAGON-SAMPLE-MIB.mib", valid_mib), ("NG-MIB.mib", oid_dump)],
        source_group="Ceragon",
        settings=settings,
        state=state,
        bundle_service=bundle_service,
    )
    assert payload["can_upload"] is False
    assert "DEFINITIONS ::= BEGIN" in str(payload["upload_blocked_reason"])
    assert "NG-MIB.mib" in str(payload["upload_blocked_reason"])

    by_file = {entry["filename"]: entry for entry in payload["files"]}
    assert by_file["CERAGON-SAMPLE-MIB.mib"]["valid"] is True
    assert by_file["NG-MIB.mib"]["valid"] is False
    assert "DEFINITIONS ::= BEGIN" in by_file["NG-MIB.mib"]["errors"][0]
    assert payload["partial_compile"]["can_partial_compile"] is True
    assert payload["partial_compile"]["ready_mibs"] == ["CERAGON-SAMPLE-MIB"]


def test_upload_per_module_error_attribution_does_not_blame_healthy_mibs(isolated_db):
    from app.services import mibs_service
    from app.services.bundles import BundleService, BundleServiceError
    from app.services.state_store import get_state_store

    settings = isolated_db["settings"]
    state = get_state_store()

    class FailingBundleService(BundleService):
        def compile_bundle(self, request):
            del request
            raise BundleServiceError(
                "BAD-VENDOR-MIB: Failed to parse MIB at line 10",
                result_rows=[
                    {
                        "name": "BAD-VENDOR-MIB",
                        "status": "failed",
                        "status_label": "invalid",
                        "error": "Failed to parse MIB at line 10",
                        "missing_dependencies": [],
                    },
                ],
            )

    good_mib = b"GOOD-VENDOR-MIB DEFINITIONS ::= BEGIN\nEND\n"
    bad_mib = b"BAD-VENDOR-MIB DEFINITIONS ::= BEGIN\nBROKEN\nEND\n"

    payload = mibs_service.upload(
        [("GOOD-VENDOR-MIB.mib", good_mib), ("BAD-VENDOR-MIB.mib", bad_mib)],
        source_group="Ceragon",
        settings=settings,
        state=state,
        bundle_service=FailingBundleService(settings),
    )
    by_mod = {row["mib_name"]: row for row in payload["results"]}
    assert by_mod["BAD-VENDOR-MIB"]["status"] == "failed"
    assert "line 10" in by_mod["BAD-VENDOR-MIB"]["error"]
    assert by_mod["GOOD-VENDOR-MIB"]["status"] == "skipped"
    assert "Compiled cleanly" in by_mod["GOOD-VENDOR-MIB"]["error"]
    assert "BAD-VENDOR-MIB" in by_mod["GOOD-VENDOR-MIB"]["error"]

from __future__ import annotations

from pathlib import Path

from model_benchmark.declarations.functional_v1 import (
    CONDITIONS,
    SCENARIOS,
    FunctionalV1Manifest,
)

_REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
_MANIFEST_PATH = _REPOSITORY_ROOT / "functional-v1-hy3.yaml"


def test_published_hy3_manifest_loads_with_sealed_projection() -> None:
    manifest = FunctionalV1Manifest.load(_MANIFEST_PATH)

    assert str(manifest.identity) == (
        "functional-v1-manifest:sha256:"
        "a60a89a01d5a08b08530d506e9fc2fe35f88b1d9d8e892ac99a37bc803cca7ee"
    )
    assert str(manifest.resolved_identity) == (
        "resolved-v1-manifest:sha256:"
        "f8ee412586de11babee9aa755329717832c64874dd2505066c0bc963f91513a4"
    )
    assert manifest.identity_value["provider"] == {
        "base_url": "https://opencode.ai/zen/go/v1",
        "protocol": "openai-chat-completions",
        "model": "hy3",
        "pricing": {
            "schema_version": 3,
            "billing_basis": "opencode-go-catalog",
            "currency": "USD",
            "unit": "usd-per-million-tokens",
            "input_usd_per_million_tokens": "0.14",
            "output_usd_per_million_tokens": "0.58",
            "cache_read_usd_per_million_tokens": "0.035",
            "tiers": [],
            "effective_from_utc": "2026-07-22T00:00:00Z",
            "effective_until_utc": "2026-09-01T00:00:00Z",
            "source_url": "https://models.dev/api.json",
            "source_snapshot_sha256": (
                "sha256:"
                "c50ea37f8d7ac1b667e8e488743d059749fca6108b673b4434035418249e421d"
            ),
            "retrieved_at_utc": "2026-07-23T21:27:46Z",
            "identity": (
                "pricing-record:sha256:"
                "7ef79d1c1b4d392168572d0f7ebd7b10e624a64e371d813aca7ffe15e8dbce84"
            ),
        },
    }
    assert tuple(manifest.identity_value["scenarios"]) == SCENARIOS
    assert tuple(manifest.identity_value["conditions"]) == CONDITIONS
    assert len(SCENARIOS) * len(CONDITIONS) == 16
    assert manifest.identity_value["limits"] == {
        "requests_per_trial": 64,
        "provider_tokens_per_trial": 600_000,
        "stop_after_cost_usd_per_trial": "5.00",
        "wall_time_seconds_per_trial": 1_800,
        "cpu_cores_per_trial": 2,
        "memory_mib_per_trial": 4_096,
        "writable_disk_mib_per_trial": 8_192,
    }
    assert manifest.identity_value["execution"] == {
        "max_parallel": 3,
        "network_policy": "proxy-only-v1",
    }

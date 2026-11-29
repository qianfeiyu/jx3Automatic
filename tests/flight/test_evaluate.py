"""评估：离线指标与落点误差。"""

from __future__ import annotations

import json

import pytest

from jx3auto.features.flight.evaluate import landing_error, offline_metrics


def test_offline_metrics_known_values():
    preds = {"action": [0, 1, 2], "t": [0.1, 0.2, 0.3]}
    targets = {"action": [0, 1, 3], "t": [0.2, 0.2, 0.4]}
    m = offline_metrics(preds, targets)
    assert m["action_acc"] == pytest.approx(2 / 3)
    assert m["time_mae"] == pytest.approx(0.2 / 3)
    assert m["time_p90"] == pytest.approx(0.1)


def test_landing_error_uses_last_coord(tmp_path):
    ep = tmp_path / "ep"
    ep.mkdir()
    rows = [
        {"x": 0.0, "y": 0.0, "z": 50.0, "ts": 0.0},
        {"x": 30.0, "y": 40.0, "z": 0.0, "ts": 3.0},
    ]
    (ep / "coords.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8"
    )
    assert landing_error(ep, target=(0.0, 0.0)) == pytest.approx(50.0)

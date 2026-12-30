"""tools/menpai_all.py 的纯逻辑单测（不碰游戏）。"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location("menpai_all", ROOT / "tools" / "menpai_all.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["menpai_all"] = module
    spec.loader.exec_module(module)
    return module


menpai_all = _load()


def test_parse_progress_reads_xiuxing_line():
    lines = [("勤修不辍·纯阳【日常】", (2400, 840)), ("回纯阳宫找到柒柒完成三次门派修行：2/3", (2400, 860))]
    assert menpai_all.parse_progress(lines) == "2/3"


def test_parse_progress_ignores_subquest_counts():
    lines = [("纯阳·东来紫气满函关【日常】", (2400, 886)), ("静坐参悟：0/1", (2400, 910))]
    assert menpai_all.parse_progress(lines) == ""


def test_parse_progress_treats_handin_ready_as_3_of_3():
    lines = [
        ("勤修不辍·纯阳【可交】", (2400, 822)),
        ("在纯阳找柒柒交任务。", (2400, 842)),
    ]
    assert menpai_all.parse_progress(lines) == "3/3"


def test_parse_progress_does_not_treat_other_quest_as_3_of_3():
    lines = [("封石之能 · 伍", (2400, 800)), ("可交", (2400, 820))]
    assert menpai_all.parse_progress(lines) == ""


def test_dialog_open_recognizes_final_qinxiu_only_dialog():
    lines = [
        ("柒柒", (60, 170)),
        ("叔叔，什么时候会来接柒柒回去呢？", (120, 200)),
        ("勤修不辍·纯阳", (140, 230)),
    ]
    assert menpai_all.dialog_open(lines)


def test_dialog_open_ignores_npc_nameplate():
    # 2026-12-28：场景里的「<纯阳·守卫>」名牌被划进对话区域，误判对话已开
    lines = [
        ("清虚弟子", (456, 267)),
        ("<纯阳·守卫>", (456, 290)),
        ("64201/64201", (234, 90)),
    ]
    assert not menpai_all.dialog_open(lines)


def test_detect_subquest_by_keyword():
    lines = [("纯阳·若兰逝处若兰忆", (168, 225)), ("任务目标：", (121, 289))]
    item, center = menpai_all.detect_subquest(lines)
    assert item is not None and item["chain"] == "ruolan"
    assert center == (168, 225)


def test_detect_subquest_requires_chunyang_prefix_line():
    # 任务描述里出现「若兰」不能当任务条目
    lines = [("任务描述：听说若兰当年……", (200, 400))]
    item, _center = menpai_all.detect_subquest(lines)
    assert item is None


def test_detect_subquest_each_known():
    cases = {
        "砚墨拓临": "menpai_beiwen",
        "一夜袭风": "menpai_snow",
        "沁芳诱灵": "menpai_wugui",
        "东来紫气": "menpai_ziqi",
        "灵笔挥毫": "menpai_fujian",
        "若兰逝处": "ruolan",
    }
    for keyword, chain in cases.items():
        item, _center = menpai_all.detect_subquest([(f"纯阳·{keyword}某地", (100, 200))])
        assert item is not None and item["chain"] == chain, keyword


def test_dry_run_plan_lists_subquests():
    text = menpai_all.dry_run_plan(3, skip_open=False)
    assert "menpai" in text
    for item in menpai_all.SUBQUESTS:
        assert item["chain"] in text
    assert "3/3" in text


def test_run_log_writes_latest_and_state(tmp_path):
    latest = tmp_path / "debug" / "menpai_all.log"
    log = menpai_all.RunLog(root=tmp_path, latest=latest)
    log.log("hello")
    log.set_state(phase="测试", status="running")
    assert "hello" in log.run_path.read_text(encoding="utf-8")
    assert "hello" in latest.read_text(encoding="utf-8")
    assert log.latest_state.exists()
    assert "测试" in log.latest_state.read_text(encoding="utf-8")


def test_handin_still_pending_detects_unsubmitted_quest():
    lines = [
        ("勤修不辍·纯阳【可交】", (2403, 884)),
        ("在纯阳找柒柒交任务。", (2410, 905)),
    ]
    assert menpai_all.handin_still_pending(lines, "勤修不辍")
    assert not menpai_all.handin_still_pending(lines, "砚墨拓临")


def test_handin_still_pending_false_after_handin():
    lines = [
        ("封石之能·伍", (2449, 822)),
        ("勤修不辍·纯阳【日常】", (2404, 885)),
        ("回纯阳宫找到柒柒完成三次门派修行：0/3", (2345, 905)),
    ]
    assert not menpai_all.handin_still_pending(lines, "勤修不辍")

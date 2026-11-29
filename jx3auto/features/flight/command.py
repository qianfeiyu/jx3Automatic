"""flight 子命令：坐标探针、示教采集、阶段标注、训练。"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path


def register(subparsers, root: Path) -> None:
    parser = subparsers.add_parser("flight", help="大轻功学习：坐标 / 采集 / 标注 / 训练")
    parser.add_argument("--coords", action="store_true", help="按 ~10Hz 打印角色坐标")
    parser.add_argument("--record", action="store_true", help="采集一段示教")
    parser.add_argument("--seconds", type=float, default=20.0, help="采集时长（秒）")
    parser.add_argument("--fps", type=float, default=None, help="采集帧率（默认读配置）")
    parser.add_argument("--countdown", type=int, default=3, help="开录前倒计时秒数")
    parser.add_argument("--out", default=None, help="输出路径")
    parser.add_argument("--label", default=None, help="给某一集写 events.json / stages.json")
    parser.add_argument("--label-all", action="store_true", help="给 data 下所有集做标注")
    parser.add_argument("--step", type=int, default=1, help="标注时每隔几帧读一次阶段字")
    parser.add_argument("--no-ocr", action="store_true", help="标注时不用 OCR（只走模板）")
    parser.add_argument("--template-dir", default=None, help="阶段模板目录")
    parser.add_argument("--train", action="store_true", help="用 data 里的 episode 训练")
    parser.add_argument("--data", default=None, help="示教数据目录（默认 data/flights）")
    parser.add_argument("--epochs", type=int, default=20, help="训练轮数")
    parser.set_defaults(func=lambda args: run(args, root))


def flight_config(root: Path) -> dict:
    try:
        from jx3auto.core.config import load_config

        cfg = load_config(root / "config.yaml")
        return cfg.get("flight", {}) or {}
    except Exception:  # noqa: BLE001 - 配置缺失不该拦住录制
        return {}


def data_dir(args, root: Path) -> Path:
    raw = args.data or flight_config(root).get("data_dir") or "data/flights"
    path = Path(raw)
    return path if path.is_absolute() else root / path


def run(args, root: Path) -> int:
    if args.train:
        return _train(args, root)

    if args.label or args.label_all:
        return _label(args, root)

    if args.coords:
        from jx3auto.core.capture import grab_window
        from jx3auto.core.window import find_window
        from jx3auto.features.flight.coords import read_coords

        try:
            info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
        except Exception as error:  # noqa: BLE001
            print(f"没找到游戏窗口：{str(error).splitlines()[0]}")
            return 2

        deadline = time.time() + args.seconds
        last = None
        while time.time() < deadline:
            try:
                frame = grab_window(info)
            except Exception:  # noqa: BLE001 - 抓不到帧就只走文件通道
                frame = None
            coord = read_coords(frame)
            if coord != last:
                print("coords:", coord)
                last = coord
            time.sleep(0.1)
        if last is None:
            print("读不到坐标：检查 config.yaml 的 flight.coord_file / coord_log")
            return 2
        return 0

    if args.record:
        return _record(args, root)

    print("用 --coords / --record / --label / --train")
    return 1


# --- 采集 -----------------------------------------------------------------
def _record(args, root: Path) -> int:
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import find_window
    from jx3auto.features.flight.coords import read_coords
    from jx3auto.features.flight.keys import KeySource
    from jx3auto.features.flight.recorder import FlightRecorder

    cfg = flight_config(root)
    fps = float(args.fps or cfg.get("fps") or 10.0)
    strip_height = int(cfg.get("strip_height") or 200)

    try:
        info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    except Exception as error:  # noqa: BLE001 - 没开游戏是最常见的失败
        reason = str(error).splitlines()[0] if str(error) else "未找到"
        print(f"没找到游戏窗口（{reason}）：先把游戏开到 2560×1351 全屏")
        return 2
    print(f"窗口 {info.title} 客户端 {info.width}×{info.height}")
    if (info.width, info.height) != (2560, 1351):
        print("⚠ 分辨率不是 2560×1351，坐标与模板都可能对不上（仍继续）")

    coord = read_coords()
    if coord is None:
        print("⚠ 坐标通道没通：这一集将没有 coords.jsonl，训练会用不了（先补插件）")
    else:
        print(f"坐标通道 OK：x={coord.x:.1f} y={coord.y:.1f} z={coord.z:.1f}")

    out = Path(args.out) if args.out else data_dir(args, root) / time.strftime("%Y%m%d-%H%M%S")

    _countdown(args.countdown, info)

    keys = KeySource()
    recorder = FlightRecorder(
        frame_fn=lambda: grab_window(info),
        key_events=lambda: keys.poll(),
        coord_fn=read_coords,
        fps=fps,
        strip_height=strip_height,
    )
    recorder.start(out)
    print(f"录制中 → {out}（{args.seconds:.0f}s @ {fps:.0f}fps）Ctrl+C 可提前结束")

    deadline = time.time() + args.seconds
    period = 1.0 / fps
    try:
        while time.time() < deadline:
            started = time.time()
            if not recorder.tick():
                break
            print(f"\r  {recorder.frames} 帧", end="", flush=True)
            sleep = period - (time.time() - started)
            if sleep > 0:
                time.sleep(sleep)
    except KeyboardInterrupt:
        print("\n中断，保存已采到的部分")
    meta = recorder.stop()
    print()

    return _report(out, meta)


def _countdown(seconds: int, info) -> None:
    if seconds <= 0:
        return
    try:
        import winsound

        winsound.Beep(880, 120)
    except Exception:  # noqa: BLE001 - 没声也不影响
        pass
    for left in range(int(seconds), 0, -1):
        print(f"\r切回游戏，{left} 秒后开录…", end="", flush=True)
        time.sleep(1.0)
    print("\r开始！现在起飞                     ")


def _report(out: Path, meta: dict) -> int:
    keys_file = out / "keys.jsonl"
    coords_file = out / "coords.jsonl"
    key_rows = keys_file.read_text(encoding="utf-8").splitlines() if keys_file.exists() else []
    coord_rows = coords_file.read_text(encoding="utf-8").splitlines() if coords_file.exists() else []
    strips = list((out / "strips").glob("*.jpg")) if (out / "strips").is_dir() else []

    print("── 采集结果 ──")
    print(f"  帧 {meta['frames']}，条带 {len(strips)}，按键事件 {len(key_rows)}，坐标 {len(coord_rows)}")
    print(f"  平均帧差 {meta['mean_frame_diff']}（低于 2 视为没动）")
    if meta["invalid"]:
        print("  ✗ 这一集是静止的（黑屏/失焦/站着没飞），训练会跳过")
        return 2
    if not key_rows:
        print("  ✗ 没收到任何按键：确认是真实键盘按下（不是注入），且游戏在前台")
    if not coord_rows:
        print("  ✗ 没坐标：插件通道还没接上，先读 docs/flight/README.md 的「坐标通道」")
    if len(key_rows) and len(coord_rows):
        print("  ✓ 键 + 坐标 + 画面都齐了，可以再录几集")
    print(f"  目录：{out}")
    return 0


# --- 标注 -----------------------------------------------------------------
def _label(args, root: Path) -> int:
    from jx3auto.features.flight.label import label_episode
    from jx3auto.features.flight.stage import StageReader

    cfg = flight_config(root)
    base = data_dir(args, root)
    if args.label:
        episodes = [Path(args.label)]
    else:
        episodes = sorted(p for p in base.glob("*") if (p / "frames").is_dir())

    template_dir = Path(args.template_dir or cfg.get("stage_templates") or root / "templates/flight/stage")
    region = cfg.get("stage_region") or [0, int(cfg.get("strip_height") or 200)]
    reader = StageReader(
        template_dir,
        region=tuple(int(v) for v in region),
        allow_ocr=not args.no_ocr,
    )
    if not reader.templates:
        print(f"⚠ {template_dir} 里没有阶段模板，改走 OCR（矩形框内只做识别，不慢）")

    for episode in episodes:
        summary = label_episode(episode, reader, step=max(1, args.step))
        align = summary.get("stage_alignment") or {}
        print(f"{episode.name}: 帧 {summary['frames']} 键 {summary['key_downs']} "
              f"坐标 {summary['coords']} 跳变 {summary['stage_transitions']} "
              f"不匹配 {align.get('unmatched_stages', 0)}/{align.get('unmatched_keys', 0)}")
    if not episodes:
        print(f"{base} 里没有 episode")
        return 1
    return 0


# --- 训练 -----------------------------------------------------------------
def _train(args, root: Path) -> int:
    import torch
    from torch.utils.data import DataLoader

    from jx3auto.features.flight.dataset import FlightDataset, split_episodes
    from jx3auto.features.flight.model import FlightNet
    from jx3auto.features.flight.train import (
        class_weights,
        evaluate,
        press_pos_weight,
        train_one_epoch,
    )

    base = data_dir(args, root)
    episodes = sorted(p for p in base.glob("*") if (p / "frames").is_dir())
    if not episodes:
        print(f"{base} 里没有 episode")
        return 1
    train_eps, val_eps = split_episodes(episodes, val_ratio=0.2)
    train_ds = FlightDataset(train_eps)
    val_ds = FlightDataset(val_eps)
    if len(train_ds) == 0:
        print("训练集为空（检查坐标/按键数据）")
        return 1
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = FlightNet().to(device)
    opt = torch.optim.Adam(model.parameters(), lr=1e-3)
    train_loader = DataLoader(train_ds, batch_size=32, shuffle=True)
    weights = class_weights(train_ds)
    pos_weight = press_pos_weight(train_loader)
    print("类别权重:", [round(float(w), 2) for w in weights], "press pos_weight:", round(pos_weight, 2))
    for epoch in range(args.epochs):
        stats = train_one_epoch(
            model, train_loader, opt, device=device, weights=weights, pos_weight=pos_weight
        )
        print(
            f"epoch {epoch + 1}/{args.epochs} loss={stats['loss']:.4f} "
            f"acc={stats['action_acc']:.3f} bal={stats['balanced_acc']:.3f} "
            f"mae={stats['time_mae']:.3f} "
            f"press P={stats['press_precision']:.2f} R={stats['press_recall']:.2f} "
            f"({stats['press_pred']} predicted / {stats['press_pos']} real)"
        )
    val_loader = DataLoader(val_ds, batch_size=32)
    report = evaluate(model, val_loader, device=device)
    print(
        f"验证集 press: F1={report['f1']:.2f} P={report['precision']:.2f} R={report['recall']:.2f} "
        f"阈值={report['threshold']}（正样本 {report['positives']}/{report['samples']}）"
    )
    out = Path(args.out) if args.out else root / "models" / "flight.pt"
    out.parent.mkdir(parents=True, exist_ok=True)
    torch.save({"model": model.state_dict(), "input": [3, 180, 320]}, out)
    print(f"已保存 {out}（device={device}，验证集 {len(val_ds)} 样本）")
    return 0


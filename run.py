import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from zminify.mesh import PART_IDS


PROJECT_ROOT = Path(__file__).resolve().parent


def read_config(config_path: Path) -> tuple[dict, dict[str, Path]]:
    config = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(config, dict) or type(config.get("schema_version")) is not int:
        raise ValueError("配置必须是含整数 schema_version 的 JSON 对象。")
    if config["schema_version"] != 1:
        raise ValueError("当前配置版本必须为 1。")

    triangle_budget = config.get("triangle_budget")
    if type(triangle_budget) is not int or triangle_budget <= 0:
        raise ValueError("triangle_budget 必须是正整数。")

    asset = config.get("asset")
    if not isinstance(asset, dict):
        raise ValueError("asset 必须是 JSON 对象。")
    if asset.get("front_axis") != "+Y" or asset.get("up_axis") != "+Z":
        raise ValueError("分件坐标约定为 +Y 朝前、+Z 向上。")
    parts = asset.get("parts")
    if not isinstance(parts, dict) or set(parts) != set(PART_IDS):
        raise ValueError("asset.parts 必须包含这 8 个实体：" + ", ".join(PART_IDS))

    part_paths = {}
    for part_id in PART_IDS:
        value = parts[part_id]
        if not isinstance(value, str):
            raise ValueError(f"{part_id} 的路径必须是字符串。")
        relative = Path(value)
        if relative.anchor or ".." in relative.parts or relative.suffix.lower() != ".ply":
            raise ValueError(f"{part_id} 必须指向项目内相对路径下的 .ply 文件。")
        part_paths[part_id] = (PROJECT_ROOT / relative).resolve()
    if len(set(part_paths.values())) != len(PART_IDS):
        raise ValueError("八个实体需要各自独立的 .ply 文件。")

    return config, part_paths


def run_destination(config: dict, run_id: str | None, stage: str) -> Path:
    if run_id is None:
        run_id = datetime.now(timezone.utc).strftime(f"stage-{stage.lower()}-%Y%m%dT%H%M%S%fZ")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", run_id):
        raise ValueError("--run-id 只接受英文字母、数字、下划线和连字符，并且须以字母或数字开头。")

    value = config.get("output_dir")
    if not isinstance(value, str) or not value.strip():
        raise ValueError("output_dir 必须是项目内相对目录。")
    relative = Path(value)
    root = (PROJECT_ROOT / relative).resolve()
    if relative.anchor or ".." in relative.parts or not root.is_relative_to(PROJECT_ROOT):
        raise ValueError("output_dir 必须是项目内相对目录。")
    return root / run_id


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ZMinify 家具网格降面实验")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check-config", help="检查配置版本、面数预算和分件路径")
    probe = commands.add_parser("probe", help="运行阶段 A 单件降面与评分")
    stage_b = commands.add_parser("stage-b", help="运行四组四档的穷举、投影与搜索验收")
    replay = commands.add_parser("replay-b-search", help="保留阶段 B 结果并复跑原搜索与改进搜索")
    pilot = commands.add_parser("stage-c-pilot", help="校准八实体六档实验参数")
    stage_c = commands.add_parser("stage-c", help="使用先导锁定配置运行正式实验")
    command_parsers = {
        "check-config": check, "probe": probe, "stage-b": stage_b, "replay-b-search": replay,
        "stage-c-pilot": pilot, "stage-c": stage_c,
    }
    for command in command_parsers.values():
        command.add_argument(
            "--config",
            type=Path,
            default=PROJECT_ROOT / "configs" / "chair.example.json",
            help="JSON 配置路径，默认使用项目样例",
        )
    check.add_argument("--require-assets", action="store_true", help="要求八个分件文件均已就位")
    for command in (probe, stage_b, replay, pilot, stage_c):
        command.add_argument("--run-id", help="运行目录名称，默认使用 UTC 时间戳")
    replay.add_argument("--baseline-run", default="stage-b-chair", help="现有阶段 B 运行目录名称")
    args = parser.parse_args(argv)

    active_command = command_parsers[args.command]
    try:
        config, part_paths = read_config(args.config)
        if args.command == "check-config":
            missing = [path for path in part_paths.values() if not path.is_file()]
            if args.require_assets and missing:
                check.error("缺少分件文件：" + ", ".join(str(path) for path in missing))
            found = len(part_paths) - len(missing)
            print(f"基础配置通过，三角面预算 {config['triangle_budget']}，已找到分件 {found}/{len(part_paths)}。")
            return 0

        if args.command == "probe":
            stage = "A"
            destination = run_destination(config, args.run_id, stage)
            settings = config.get("phase_a")
            if not isinstance(settings, dict) or settings.get("part") not in PART_IDS:
                raise ValueError("phase_a.part 必须指定一个已配置的实体。")
            part_path = part_paths[settings["part"]]
            if not part_path.is_file():
                raise ValueError(f"缺少阶段 A 的输入网格 {part_path}")

            from zminify.probe import run_probe

            run_probe(part_path, config, destination)
        elif args.command == "replay-b-search":
            stage = "B-search-replay"
            destination = run_destination(config, args.run_id, stage)
            source = run_destination(config, args.baseline_run, stage)

            from zminify.search_replay import run_search_replay

            run_search_replay(source, config, destination)
        elif args.command == "stage-b":
            stage = "B"
            destination = run_destination(config, args.run_id, stage)
            missing = [path for path in part_paths.values() if not path.is_file()]
            if missing:
                raise ValueError("缺少阶段 B 的分件文件：" + ", ".join(str(path) for path in missing))

            from zminify.stage_b import run_stage_b

            run_stage_b(part_paths, config, destination)
        else:
            is_pilot = args.command == "stage-c-pilot"
            stage = "C-pilot" if is_pilot else "C"
            stage_options = config.get("phase_c")
            if not isinstance(stage_options, dict):
                raise ValueError("缺少阶段 C 的配置。")
            if not is_pilot and not isinstance(stage_options.get("frozen"), dict):
                raise ValueError("阶段 C 正式实验需要先导运行生成的已冻结配置。")
            destination = run_destination(config, args.run_id, stage)
            missing = [path for path in part_paths.values() if not path.is_file()]
            if missing:
                raise ValueError("缺少阶段 C 的分件文件：" + ", ".join(str(path) for path in missing))

            from zminify.stage_c import run_stage_c, run_stage_c_pilot

            runner = run_stage_c_pilot if is_pilot else run_stage_c
            runner(part_paths, config, destination)
    except (OSError, ValueError) as error:
        active_command.error(str(error))
    except ModuleNotFoundError as error:
        active_command.error(f"项目环境缺少 {error.name}。请先安装 requirements.txt 中的依赖。")
    print(f"阶段 {stage} 结果已保存到 {destination}")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if not stream.isatty():
            stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())

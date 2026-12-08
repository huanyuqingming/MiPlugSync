from __future__ import annotations

import argparse
import getpass
import ipaddress
import json
import os
import sys
from pathlib import Path

from . import __version__
from .config import Config, ConfigError
from .controller import LocalPlugController
from .ipc import ipc_call
from .logging_setup import configure_logging, event
from .power import fast_startup_enabled
from .secrets import SecretError, load_device, protect_file, save_device


def _admin() -> bool:
    if os.name != "nt":
        return False
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except (AttributeError, OSError):
        return False


def _require_admin(action: str) -> None:
    if os.name != "nt" or not _admin():
        raise RuntimeError(f"{action} requires an elevated Administrator terminal on Windows")


def _print_json(value: object) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2))


def setup_command(config: Config, args: argparse.Namespace) -> int:
    _require_admin("setup")
    print("米家插座初始化：请输入 Xiaomi-cloud-tokens-extractor 获取的设备信息。")
    ip = (args.ip or input("插座 IP 地址: ")).strip()
    try:
        ipaddress.ip_address(ip)
    except ValueError as exc:
        raise ConfigError("Invalid plug IP address") from exc
    model = (args.model or input("设备型号 [cuco.plug.v3]: ")).strip() or "cuco.plug.v3"
    if args.token_env:
        token = os.environ.get(args.token_env, "").strip()
        if not token:
            raise ConfigError(f"Environment variable {args.token_env} is empty")
    elif args.token_stdin:
        token = sys.stdin.readline().strip()
    else:
        token = getpass.getpass("32 位 Token（输入不回显）: ").strip()
    device = {"ip": ip, "model": model, "token": token}
    config.apply_device(device)
    controller = LocalPlugController(config)
    result = controller.status(config.plug["request_timeout_seconds"])
    if not result.ok:
        raise SecretError(f"Local MIoT validation failed: {result.message}")
    config.save_public()
    save_device(config, device)
    print(f"初始化成功：{ip} 当前状态={'开启' if result.value else '关闭'}，Token 已通过 ACL 限制为 SYSTEM/管理员可读。")
    return 0


def cloud_login_command(config: Config) -> int:
    _require_admin("cloud-login")
    try:
        from mijiaAPI import mijiaAPI
    except ImportError as exc:
        raise RuntimeError("Install requirements-cloud.txt before cloud-login") from exc
    auth_path = config.data_dir / "cloud_auth.json"
    config.data_dir.mkdir(parents=True, exist_ok=True)
    if not auth_path.exists():
        auth_path.write_text("{}\n", encoding="utf-8")
    protect_file(auth_path)
    print("请使用米家 App 扫描终端中的二维码完成云端登录。")
    api = mijiaAPI(str(auth_path))
    api.login()
    protect_file(auth_path)
    print(f"云端登录凭据已保存到 {auth_path}")
    return 0


def direct_action(config: Config, action: str) -> dict:
    from .controller import RoutedPlugController

    controller = RoutedPlugController(config)
    if action == "status":
        result = controller.status(config.plug["request_timeout_seconds"])
    else:
        result = controller.set_power(action == "on", config.plug["request_timeout_seconds"])
    return {"ok": result.ok, "result": result.__dict__, "direct": True}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Synchronize Windows power state with a Mijia smart plug")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--data-dir", help="Override the MiPlugSync data directory")
    parser.add_argument("--dry-run", action="store_true", help="Log power commands without sending them")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--data-dir",
        help="Override the MiPlugSync data directory",
        default=argparse.SUPPRESS,
    )
    common.add_argument(
        "--dry-run",
        action="store_true",
        help="Log power commands without sending them",
        default=argparse.SUPPRESS,
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    setup_parser = subparsers.add_parser("setup", parents=[common], help="Configure IP/token and validate local MIoT")
    setup_parser.add_argument("--ip", help="Plug IP address for non-interactive setup")
    setup_parser.add_argument("--model", help="Plug model, default cuco.plug.v3")
    setup_source = setup_parser.add_mutually_exclusive_group()
    setup_source.add_argument("--token-stdin", action="store_true", help="Read the token from standard input")
    setup_source.add_argument("--token-env", metavar="NAME", help="Read the token from an environment variable")
    subparsers.add_parser("cloud-login", parents=[common], help="QR-code login for optional cloud control")
    subparsers.add_parser("service", parents=[common], help="Run the Windows service entry point")
    gui_parser = subparsers.add_parser("gui", parents=[common], help="Run the PySide6 tray and main window")
    gui_parser.add_argument("--minimized", action="store_true", help="Start hidden in the system tray")
    subparsers.add_parser("tray", parents=[common], help="Run the GUI minimized in the system tray")
    subparsers.add_parser("check-config", parents=[common], help="Validate configuration and show system checks")
    subparsers.add_parser("ping", parents=[common], help="Check service IPC availability")
    for name in ("status", "on", "off"):
        subparser = subparsers.add_parser(name, parents=[common], help=f"{name} via the running service")
        subparser.add_argument("--direct", action="store_true", help="Bypass IPC and control the plug directly")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command in {"gui", "tray"}:
        from .appid import set_app_user_model_id

        set_app_user_model_id()
        from .gui import run_gui

        return run_gui(minimized=args.command == "tray" or bool(getattr(args, "minimized", False)))
    data_dir = Path(args.data_dir).expanduser() if args.data_dir else None
    try:
        config = Config.load(data_dir=data_dir)
        if args.dry_run:
            config.data["dry_run"] = True
        if args.command == "setup":
            return setup_command(config, args)
        if args.command == "cloud-login":
            return cloud_login_command(config)
        if args.command == "service":
            from .service import run_service

            run_service()
            return 0
        if args.command == "check-config":
            _require_admin("check-config")
            logger = configure_logging(config, console=True)
            device = load_device(config)
            event(
                logger,
                "configuration_check",
                config_path=str(config.config_path),
                ip=device["ip"],
                token_configured=bool(device["token"]),
                fast_startup_enabled=fast_startup_enabled(),
            )
            _print_json(config.public_view())
            return 0
        response = ipc_call({"command": args.command, "dry_run": bool(args.dry_run)}, timeout=7.0)
        if not response.get("ok") and args.command in {"status", "on", "off"} and getattr(args, "direct", False):
            response = direct_action(config, args.command)
        _print_json(response)
        return 0 if response.get("ok") else 1
    except (ConfigError, SecretError, RuntimeError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""一键启动脚本：环境检查 → 配置初始化 → 依赖安装 → 源码校验 → 启动服务。

适用于 Windows / Linux / macOS，可重复执行：
- 虚拟环境与依赖未变化时直接复用；
- 本地配置已存在时不覆盖；
- 服务已在运行时不重复启动（除非显式 --restart）。

用法：python start.py --help，或阅读 README「4.10 一键启动脚本」。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parent
PID_FILE = ROOT / ".launcher.pid"
LOG_FILE = ROOT / "launcher.log"
LAUNCH_CONFIG = ROOT / "launch.json"
REGISTRY_CONFIG = ROOT / "registry_config.json"
REQUIREMENTS = ROOT / "requirements.txt"
CORE_MODULES = ("app.py", "registry_config.py", "official_images.py")
MIN_PYTHON = (3, 10)

DEFAULTS: Dict[str, Any] = {
    "port": 7860,
    "host": "0.0.0.0",
    "env": "prod",
    "background": False,
    "browser": True,
    "install": True,
    "test": False,
    "verbose": False,
    "venv": ".venv",
    "output_dir": "downloads",
    "registry": "",
    "config_file": "",
}

ENV_KEYS = {
    "port": "DOCKER_PULL_PORT",
    "host": "DOCKER_PULL_HOST",
    "env": "DOCKER_PULL_ENV",
    "background": "DOCKER_PULL_BACKGROUND",
    "browser": "DOCKER_PULL_INBROWSER",
    "install": "DOCKER_PULL_INSTALL",
    "test": "DOCKER_PULL_TEST",
    "verbose": "DOCKER_PULL_VERBOSE",
    "venv": "DOCKER_PULL_VENV",
    "registry": "DOCKER_PULL_REGISTRY",
    "config_file": "DOCKER_PULL_CONFIG_FILE",
}


class LaunchError(Exception):
    """可直接展示给用户的启动错误，附带可操作的修复建议。"""


def log(level: str, message: str) -> None:
    print(f"[{level}] {message}", flush=True)


def resolve_path(value: str) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else ROOT / path


def coerce(key: str, value: Any) -> Any:
    """按 DEFAULTS 中的类型把配置值转换为目标类型。"""
    expected = DEFAULTS[key]
    if isinstance(expected, bool):
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        if text in {"1", "true", "yes", "on"}:
            return True
        if text in {"0", "false", "no", "off", ""}:
            return False
        raise LaunchError(f"配置项 {key} 应为布尔值（true/false），实际为 {value!r}")
    if isinstance(expected, int):
        try:
            return int(str(value).strip())
        except ValueError as exc:
            raise LaunchError(f"配置项 {key} 应为整数，实际为 {value!r}") from exc
    return "" if value is None else str(value)


def load_config(path: Optional[Path], overrides: Dict[str, Any]) -> Dict[str, Any]:
    """按 默认值 < 配置文件 < 环境变量 < 命令行 的优先级合并配置。"""
    cfg = dict(DEFAULTS)
    if path:
        if not path.exists():
            raise LaunchError(
                f"指定的配置文件不存在：{path}。可先执行 python start.py --init-config 生成模板。"
            )
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise LaunchError(f"配置文件 {path} 不是合法 JSON：{exc}。请修正后重试。") from exc
        if not isinstance(data, dict):
            raise LaunchError(f"配置文件 {path} 的根节点必须是 JSON 对象。")
        for key, value in data.items():
            if key in DEFAULTS and value is not None:
                cfg[key] = coerce(key, value)

    for key, env_name in ENV_KEYS.items():
        if env_name in os.environ:
            cfg[key] = coerce(key, os.environ[env_name])

    for key, value in overrides.items():
        if value is not None:
            cfg[key] = coerce(key, value)

    if not 1 <= cfg["port"] <= 65535:
        raise LaunchError(f"端口 {cfg['port']} 不合法，请设置 1~65535 之间的值。")
    if cfg["env"] not in {"dev", "prod"}:
        raise LaunchError(f"运行环境 env 只能是 dev 或 prod，实际为 {cfg['env']!r}。")
    return cfg


def port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def pid_alive(pid: int) -> bool:
    if os.name == "nt":
        result = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True, check=False
        )
        return str(pid) in result.stdout
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def read_pid() -> Optional[Dict[str, Any]]:
    if not PID_FILE.exists():
        return None
    try:
        data = json.loads(PID_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and isinstance(data.get("pid"), int) else None
    except (json.JSONDecodeError, OSError):
        return None


def venv_paths(cfg: Dict[str, Any]):
    venv = resolve_path(str(cfg["venv"]))
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return venv, python


def run_command(command, hint: str, *, quiet: bool = True) -> None:
    display = " ".join(str(part) for part in command)
    try:
        subprocess.run(command, cwd=ROOT, check=True, stdout=subprocess.DEVNULL if quiet else None)
    except FileNotFoundError as exc:
        raise LaunchError(f"找不到命令：{display}。建议：{hint}") from exc
    except subprocess.CalledProcessError as exc:
        raise LaunchError(f"命令执行失败（退出码 {exc.returncode}）：{display}\n建议：{hint}") from exc


def check_environment() -> None:
    log("STEP", "1/5 环境与依赖检查")
    if sys.version_info[:2] < MIN_PYTHON:
        raise LaunchError(
            f"当前 Python {platform.python_version()} 过低，Gradio 6 需要 Python >= 3.10。"
            "请安装 Python 3.11+ 后重新运行：https://www.python.org/downloads/"
        )
    missing = [name for name in (*CORE_MODULES, "requirements.txt") if not (ROOT / name).is_file()]
    if missing:
        raise LaunchError(
            f"项目文件不完整，缺少：{', '.join(missing)}。请在项目根目录执行本脚本（当前目录：{ROOT}）。"
        )
    log("OK", f"Python {platform.python_version()} / {platform.system()} 满足要求，项目文件完整")


def init_configuration(cfg: Dict[str, Any]) -> Dict[str, str]:
    log("STEP", "2/5 配置初始化")
    output_dir = resolve_path(str(cfg["output_dir"]))
    output_dir.mkdir(parents=True, exist_ok=True)
    log("OK", f"镜像输出目录就绪：{output_dir}")

    if REGISTRY_CONFIG.exists():
        log("INFO", "registry_config.json 已存在，保持原配置不变")
    else:
        REGISTRY_CONFIG.write_text("{}\n", encoding="utf-8")
        log("OK", "已生成 registry_config.json（空配置，沿用内置默认仓库）")

    config_file = str(cfg["config_file"] or "").strip()
    if config_file and not resolve_path(config_file).exists():
        raise LaunchError(
            f"指定的仓库配置文件不存在：{resolve_path(config_file)}。"
            "请检查路径，或参考 registry_config.example.json 创建。"
        )

    env = os.environ.copy()
    # Windows 控制台默认 GBK，服务启动日志含 emoji，统一使用 UTF-8 避免编码错误
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"
    env["DOCKER_PULL_PORT"] = str(cfg["port"])
    env["DOCKER_PULL_HOST"] = str(cfg["host"])
    env["DOCKER_PULL_ENV"] = str(cfg["env"])
    env["DOCKER_PULL_INBROWSER"] = "1" if cfg["browser"] else "0"
    if cfg["registry"]:
        env["DOCKER_PULL_REGISTRY"] = str(cfg["registry"])
    if config_file:
        env["DOCKER_PULL_CONFIG_FILE"] = str(resolve_path(config_file))
    log("OK", f"运行参数：端口 {cfg['port']} / 监听 {cfg['host']} / 环境 {cfg['env']}")
    return env


def ensure_dependencies(cfg: Dict[str, Any]):
    log("STEP", "3/5 依赖安装")
    venv, python = venv_paths(cfg)
    if not python.exists():
        log("INFO", f"未发现虚拟环境，正在创建：{venv}")
        run_command(
            [sys.executable, "-m", "venv", str(venv)],
            "确认已安装 venv 模块（Linux 可能需要 python3-venv），或手动执行 python -m venv .venv",
        )
    else:
        log("OK", f"复用虚拟环境：{venv}")

    if not cfg["install"]:
        log("WARN", "已按配置跳过依赖检查，若缺少模块服务可能无法启动")
        return python

    def imports_ok() -> bool:
        result = subprocess.run(
            [str(python), "-c", "import gradio, requests, urllib3"],
            cwd=ROOT, capture_output=True, check=False,
        )
        return result.returncode == 0

    digest = hashlib.sha256(REQUIREMENTS.read_bytes()).hexdigest()
    marker = venv / ".deps-ok"
    if marker.exists() and marker.read_text(encoding="utf-8").strip() == digest and imports_ok():
        log("OK", "依赖清单未变化且模块可导入，跳过安装")
        return python

    log("INFO", "安装运行依赖（首次运行或依赖清单发生变化）...")
    command = [str(python), "-m", "pip", "install", "-r", str(REQUIREMENTS)]
    if not cfg["verbose"]:
        command.append("--quiet")
    run_command(
        command,
        "检查网络与代理设置；国内环境可使用 -i https://pypi.tuna.tsinghua.edu.cn/simple；"
        "若提示 ensurepip 缺失，请先执行 python -m ensurepip --upgrade",
        quiet=False,
    )
    if not imports_ok():
        raise LaunchError(
            "依赖安装后仍无法导入 gradio/requests。请检查虚拟环境解释器与 pip 日志，"
            f"或手动执行 {python} -m pip install -r requirements.txt"
        )
    marker.write_text(digest + "\n", encoding="utf-8")
    log("OK", "依赖安装完成并已记录清单校验值")
    return python


def check_source(cfg: Dict[str, Any], python: Path) -> None:
    log("STEP", "4/5 项目构建与校验")
    log("INFO", "本项目为纯 Python B/S 服务，无前端打包或 EXE 构建；本阶段执行源码语法校验")
    script = (
        "import ast, sys; "
        "[ast.parse(open(path, encoding='utf-8').read(), filename=path) for path in sys.argv[1:]]"
    )
    run_command(
        [str(python), "-c", script, *(str(ROOT / name) for name in CORE_MODULES)],
        "根据报错行号修复语法错误；可用 python -m py_compile <文件> 定位问题",
    )
    log("OK", f"{len(CORE_MODULES)} 个核心模块语法校验通过")

    if cfg["test"]:
        log("INFO", "运行项目单元测试...")
        result = subprocess.run(
            [str(python), "-c", "import pytest"], cwd=ROOT, capture_output=True, check=False
        )
        if result.returncode != 0:
            raise LaunchError(
                "未安装 pytest。请先执行 " + str(python) + " -m pip install -r requirements-dev.txt，"
                "或去掉 --test 仅启动服务"
            )
        run_command(
            [str(python), "-m", "pytest", "-q"],
            "查看失败用例输出；默认集成测试会跳过，需联网测试请按 README 设置环境变量",
            quiet=False,
        )
        log("OK", "单元测试通过")


def build_env_command(cfg: Dict[str, Any], python: Path):
    command = [str(python), str(ROOT / "app.py")]
    if os.name == "nt" and cfg["background"]:
        pythonw = python.with_name("pythonw.exe")
        if pythonw.exists():
            command[0] = str(pythonw)
    return command


def stop_service() -> None:
    info = read_pid()
    if info is None:
        log("WARN", "未找到由本脚本启动的服务记录，无需停止")
        log("HINT", "若服务由其它方式启动，请在对应终端按 Ctrl+C，或按端口结束进程")
        return
    pid = int(info["pid"])
    if not pid_alive(pid):
        log("INFO", f"进程 {pid} 已退出，清理启动记录")
        PID_FILE.unlink(missing_ok=True)
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=False)
    else:
        try:
            os.killpg(os.getpgid(pid), signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
    for _ in range(20):
        if not pid_alive(pid):
            break
        time.sleep(0.3)
    PID_FILE.unlink(missing_ok=True)
    log("OK", f"已停止服务进程 {pid}")


def show_status(cfg: Dict[str, Any]) -> None:
    info = read_pid()
    port = int(info.get("port", cfg["port"])) if info else int(cfg["port"])
    listening = port_in_use(port)
    log("INFO", f"端口 {port}：{'已监听' if listening else '空闲'}")
    if info:
        log("INFO", f"脚本记录：PID {info['pid']}，监听 {info.get('host', '-')}")
    else:
        log("INFO", "无本脚本启动记录（服务可能由其它方式启动）")


def start_service(cfg: Dict[str, Any], python: Path, env: Dict[str, str], restart: bool) -> None:
    log("STEP", "5/5 启动服务")
    port = int(cfg["port"])
    display_host = "127.0.0.1" if cfg["host"] in {"0.0.0.0", "::"} else cfg["host"]
    url = f"http://{display_host}:{port}"

    if port_in_use(port):
        info = read_pid()
        if info and int(info.get("port", 0)) == port and pid_alive(int(info["pid"])):
            if not restart:
                log("OK", f"服务已在运行（PID {info['pid']}）：{url}")
                log("HINT", "使用 --restart 可重启，使用 --stop 可停止")
                return
            log("INFO", "检测到已有实例，按 --restart 先停止旧进程")
            stop_service()
        else:
            raise LaunchError(
                f"端口 {port} 已被占用，且不是本脚本启动的实例。"
                f"可改用其他端口：python start.py --port {port + 1}；"
                f"Windows 用 netstat -ano | findstr :{port} 查找进程，"
                f"Linux/macOS 用 lsof -i :{port} 查找进程。"
            )

    command = build_env_command(cfg, python)
    if cfg["background"]:
        log("INFO", f"后台启动，日志追加到 {LOG_FILE.name}")
        with open(LOG_FILE, "a", encoding="utf-8") as log_file:
            kwargs: Dict[str, Any] = {
                "cwd": ROOT, "env": env, "stdin": subprocess.DEVNULL,
                "stdout": log_file, "stderr": subprocess.STDOUT,
            }
            if os.name == "nt":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
                    subprocess, "DETACHED_PROCESS", 0
                )
            else:
                kwargs["start_new_session"] = True
            process = subprocess.Popen(command, **kwargs)
        PID_FILE.write_text(
            json.dumps(
                {"pid": process.pid, "port": port, "host": str(cfg["host"]), "at": time.time()},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        deadline = time.time() + 30
        while time.time() < deadline:
            if port_in_use(port):
                log("OK", f"服务已就绪：{url}")
                log("INFO", f"后台 PID {process.pid}，停止命令：python start.py --stop")
                return
            if process.poll() is not None:
                raise LaunchError(
                    f"服务进程提前退出（退出码 {process.returncode}）。请查看 {LOG_FILE.name} 末尾日志定位原因。"
                )
            time.sleep(0.5)
        raise LaunchError(
            f"等待端口 {port} 就绪超时。请查看 {LOG_FILE.name} 末尾日志，"
            "必要时执行 python start.py --stop 清理进程。"
        )

    log("INFO", "前台启动，按 Ctrl+C 停止服务")
    try:
        subprocess.run(command, cwd=ROOT, env=env, check=True)
    except subprocess.CalledProcessError as exc:
        raise LaunchError(
            f"服务异常退出（退出码 {exc.returncode}）。请检查上方堆栈或先运行 python -m pytest 定位问题。"
        ) from exc


def write_launch_config() -> None:
    if LAUNCH_CONFIG.exists():
        raise LaunchError(
            f"{LAUNCH_CONFIG.name} 已存在，未覆盖。如需重新生成，请先备份并删除该文件。"
        )
    LAUNCH_CONFIG.write_text(
        json.dumps(DEFAULTS, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    log("OK", f"已生成配置模板 {LAUNCH_CONFIG.name}，可按需修改后重新运行")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="一键检查、安装并启动 Docker 镜像离线拉取器 Web 服务（跨平台，可重复执行）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例：\n"
            "  python start.py                         # 前台启动，端口 7860\n"
            "  python start.py --background           # 后台无窗口启动\n"
            "  python start.py --port 9000 --env dev  # 指定端口与开发环境\n"
            "  python start.py --config launch.json   # 使用配置文件\n"
            "  python start.py --status | --stop      # 查看状态 / 停止后台服务\n"
            "  python start.py --init-config          # 生成配置模板"
        ),
    )
    parser.add_argument("--port", type=int, default=None, help="监听端口，默认 7860")
    parser.add_argument("--host", default=None, help="监听地址，默认 0.0.0.0")
    parser.add_argument("--env", choices=["dev", "prod"], default=None, help="运行环境，默认 prod")
    parser.add_argument(
        "--background", action=argparse.BooleanOptionalAction, default=None,
        help="后台无窗口启动（默认否）",
    )
    parser.add_argument(
        "--browser", action=argparse.BooleanOptionalAction, default=None,
        help="启动时自动打开浏览器（默认开启；后台模式建议 --no-browser）",
    )
    parser.add_argument(
        "--install", action=argparse.BooleanOptionalAction, default=None,
        help="检查并安装依赖（默认开启）",
    )
    parser.add_argument(
        "--test", action=argparse.BooleanOptionalAction, default=None,
        help="启动前运行 pytest（默认关闭）",
    )
    parser.add_argument("--verbose", action="store_true", default=None, help="显示 pip 等命令的详细输出")
    parser.add_argument("--config", default=None, help="启动配置文件路径，默认 launch.json（若存在）")
    parser.add_argument("--venv", default=None, help="虚拟环境目录，默认 .venv")
    parser.add_argument("--output-dir", default=None, help="镜像输出目录，默认 downloads")
    parser.add_argument("--registry", default=None, help="默认镜像仓库别名或地址（写入环境变量）")
    parser.add_argument("--registry-config", default=None, help="仓库配置文件路径")
    parser.add_argument("--restart", action="store_true", help="若实例已在运行则先停止再启动")
    parser.add_argument("--stop", action="store_true", help="停止由本脚本启动的后台服务并退出")
    parser.add_argument("--status", action="store_true", help="查看服务状态并退出")
    parser.add_argument("--init-config", action="store_true", help="生成 launch.json 配置模板并退出")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        if args.init_config:
            write_launch_config()
            return 0

        config_path = Path(args.config).expanduser() if args.config else (
            LAUNCH_CONFIG if LAUNCH_CONFIG.exists() else None
        )
        cfg = load_config(config_path, {
            "port": args.port,
            "host": args.host,
            "env": args.env,
            "background": args.background,
            "browser": args.browser,
            "install": args.install,
            "test": args.test,
            "verbose": args.verbose,
            "venv": args.venv,
            "output_dir": args.output_dir,
            "registry": args.registry,
            "config_file": args.registry_config,
        })

        if args.status:
            show_status(cfg)
            return 0
        if args.stop:
            stop_service()
            return 0

        log("INFO", f"一键启动开始（配置文件：{config_path or '默认配置'}）")
        check_environment()
        env = init_configuration(cfg)
        python = ensure_dependencies(cfg)
        check_source(cfg, python)
        start_service(cfg, python, env, args.restart)
        return 0
    except LaunchError as exc:
        log("ERROR", str(exc))
        return 1
    except KeyboardInterrupt:
        log("WARN", "用户取消操作")
        return 130
    except OSError as exc:
        log("ERROR", f"文件系统或进程操作失败：{exc}")
        log("HINT", "检查目录权限与磁盘空间；若端口异常可尝试 --port 指定其他端口")
        return 1


if __name__ == "__main__":
    sys.exit(main())

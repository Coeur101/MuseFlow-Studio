"""MuseFlow 本机启动器。"""
import argparse
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import venv
import webbrowser

ROOT = Path(__file__).resolve().parent
API = ROOT / "apps/api"
WORK = ROOT / "apps/workflow"
ENV = ROOT / ".venv"
PY = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def setup():
    if not PY.exists():
        print("正在创建独立运行环境", flush=True)
        venv.EnvBuilder(with_pip=True).create(ENV)
    check = subprocess.run([str(PY), "-c", "import fastapi,uvicorn,requests,websocket,multipart,playwright,PIL,pydantic;assert pydantic.VERSION.startswith('2.')"], capture_output=True)
    if check.returncode:
        print("正在安装 Python 依赖", flush=True)
        uv = shutil.which("uv")
        cmd = [uv, "pip", "install", "--python", str(PY)] if uv else [str(PY), "-m", "pip", "install"]
        subprocess.run([*cmd, "-r", str(ROOT / "requirements.txt")], check=True)
    if not (WORK / "web/dist/index.html").is_file():
        npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
        if not npm:
            raise RuntimeError("从源码构建界面需要 Node.js 和 npm")
        for args in (["ci", "--no-audit", "--no-fund"], ["run", "build"]):
            subprocess.run([npm, *args], cwd=WORK / "frontend", check=True)
    for name in ("ffmpeg", "ffprobe", "agy"):
        if not shutil.which(name):
            print(f"未发现 {name}，请在生成前安装对应工具或配置替代工具", flush=True)


def key():
    path = ROOT / ".runtime/api.key"
    path.parent.mkdir(mode=0o700, exist_ok=True)
    if not path.exists():
        with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as f:
            f.write("mf_" + secrets.token_hex(24))
    value = path.read_text(encoding="utf-8").strip()
    if len(value) < 24 or not value.isascii() or not value.isprintable():
        raise RuntimeError("本机密钥文件无效")
    return value


def request(url, token=""):
    headers = {"Authorization": "Bearer " + token} if token else {}
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=3) as response:
        return json.load(response)


def acquire_instance(filename="studio.lock"):
    # 防止两个启动器同时写入同一套任务记录和浏览器配置。
    directory = ROOT / ".runtime"
    directory.mkdir(mode=0o700, exist_ok=True)
    lock = (directory / filename).open("a+b")
    try:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        raise RuntimeError("本目录中的 MuseFlow 已在运行，请勿重复启动") from None
    return lock


def supervise(services, processes, start):
    """恢复退出的进程，保留另一侧的服务和运行中任务。"""
    failures = {cwd: 0 for cwd in services}
    retry_at = {cwd: 0.0 for cwd in services}
    while True:
        time.sleep(1)
        for cwd in services:
            child = processes[cwd]
            code = child.poll()
            if code is None or time.monotonic() < retry_at[cwd]:
                continue
            print(f"{cwd.name} 进程 {child.pid} 已退出，退出码 {code}，正在原端口恢复", flush=True)
            try:
                start(cwd)
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                failures[cwd] += 1
                delay = min(60, 5 * failures[cwd])
                retry_at[cwd] = time.monotonic() + delay
                print(f"{exc}，{delay} 秒后重试，其他服务保持运行", flush=True)
            else:
                failures[cwd] = 0
                retry_at[cwd] = time.monotonic() + 5
                print(f"{cwd.name} 已恢复，进程 {processes[cwd].pid}", flush=True)


def main():
    with acquire_instance():
        run()


def run(*, api_action=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args([] if api_action else None)
    def available(default):
        for port in (default, default + 10000, default + 20000, default + 30000):
            with socket.socket() as sock:
                try:
                    sock.bind(("127.0.0.1", port))
                    return port
                except OSError:
                    continue
        raise RuntimeError(f"端口 {default} 和备用端口均被占用")

    api_port, work_port = available(18610), available(18625)
    base, studio = f"http://127.0.0.1:{api_port}", f"http://127.0.0.1:{work_port}"
    if not api_action:
        setup()
    token = key()
    env = dict(os.environ, PYTHONUTF8="1", MUSEFLOW_MANAGED="1",
               MUSE2API_HOME=str(API), MUSE2API_PROFILE_ROOT=str(API / "data/profiles"),
               MUSE2API_KEY=token, MUSE2API_HOST="127.0.0.1", MUSE2API_PORT=str(api_port),
               MUSE2API_BASE_URL=base, WORKBENCH_PORT=str(work_port))
    ticket = secrets.token_urlsafe(32)
    services = {
        API: (["-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(api_port), "--no-access-log"], base + "/healthz", api_port),
        WORK: (["server.py"], studio + "/api/health", work_port),
    }
    processes = {}

    def start(cwd):
        cmd, url, port = services[cwd]
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", port))
            except OSError as exc:
                raise RuntimeError(f"{cwd.name} 原端口 {port} 正被占用，不切换端口") from exc
        child_env = env.copy()
        if cwd == API:
            child_env["MUSEFLOW_TICKET"] = ticket if cwd not in processes else ""
        executable = str(PY)
        if os.name == "nt":
            # 直接管理 Python 实际进程，避免停止启动器后遗留子进程。
            executable = subprocess.check_output([str(PY), "-c", "import sys;print(sys._base_executable)"], text=True).strip()
            child_env["PYTHONPATH"] = str(ENV / "Lib/site-packages")
            child_env["PYTHONNOUSERSITE"] = "1"
        p = subprocess.Popen([executable, "-u", *cmd], cwd=cwd, env=child_env)
        processes[cwd] = p
        for _ in range(160):
            if p.poll() is not None:
                raise RuntimeError(f"{cwd.name} 意外退出")
            try:
                request(url)
                if p.poll() is None:
                    return
                raise RuntimeError(f"{cwd.name} 启动进程已退出")
            except (OSError, ValueError):
                time.sleep(0.25)
        else:
            p.terminate()
            p.wait(timeout=8)
            raise RuntimeError(f"{cwd.name} 启动超时")

    try:
        if api_action:
            start(API)
            return api_action(base, token)
        for cwd in services:
            start(cwd)
        (ROOT / ".runtime/api.port").write_text(str(api_port), encoding="ascii")
        ids = [m["id"] for m in request(base+"/v1/models", token)["data"]]
        if not {"gemini-omni-1.2-flash","muse-video-2.0"}.issubset(ids) or not request(studio+"/api/settings")["has_api_key"]:
            raise RuntimeError("模型或鉴权检查失败")
        print(f"服务管理  {base}\n节点工作流  {studio}\n两个服务已就绪，按 Ctrl+C 停止", flush=True)
        if args.check:
            return
        if not args.no_browser:
            webbrowser.open(base + "/#login=" + ticket)
            webbrowser.open(studio)
        supervise(services, processes, start)
    finally:
        for p in reversed(list(processes.values())):
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("已停止")
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        print(f"启动失败，{error}", file=sys.stderr)
        sys.exit(1)


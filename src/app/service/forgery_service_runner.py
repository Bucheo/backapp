"""백엔드가 켜질 때 이미지 위조 판별 서비스(image-verification)를 함께 실행합니다.

- 서비스 코드나 FORGERY_API_KEY 가 없으면 건너뜁니다. 실패해도 백엔드 시작은 막지 않습니다.
- FORGERY_PYTHON: torch·timm 이 설치된 Python 경로(없으면 백엔드와 같은 Python).
- FORGERY_SERVICE_DIR: api.py 가 있는 폴더(없으면 backapp 옆의 image-verification 저장소).
"""
import asyncio
import os
import socket
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_DIR = Path(__file__).resolve().parents[4] / "image-verification" / "ai-training" / "serving"


def _port_in_use(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def start_forgery_service():
    """서비스 프로세스를 띄워 반환합니다. 띄우지 않았으면 None."""
    url = urlsplit(os.environ.get("FORGERY_SERVICE_URL", "http://127.0.0.1:8765"))
    host, port = url.hostname, url.port or 8765
    if host not in ("127.0.0.1", "localhost"):
        return None  # 다른 서버의 서비스를 쓰는 설정
    directory = Path(os.environ.get("FORGERY_SERVICE_DIR") or DEFAULT_DIR)
    if not (directory / "api.py").is_file():
        print("위조 판별 서비스 건너뜀: 서비스 코드가 없습니다.")
        return None
    if not os.environ.get("FORGERY_API_KEY"):
        print("위조 판별 서비스 건너뜀: FORGERY_API_KEY 가 없습니다.")
        return None
    if _port_in_use(host, port):
        print(f"위조 판별 서비스 건너뜀: {port} 포트가 이미 사용 중입니다.")
        return None

    python = os.environ.get("FORGERY_PYTHON") or sys.executable
    env = os.environ.copy()
    # 다른 conda 환경의 Python 을 쓸 때 그 환경의 DLL 을 먼저 찾게 합니다.
    home = Path(python).parent
    env["PATH"] = os.pathsep.join([str(home), str(home / "Library" / "bin"), env.get("PATH", "")])
    try:
        process = subprocess.Popen(
            [python, "-m", "uvicorn", "api:app", "--host", host, "--port", str(port)],
            cwd=directory, env=env,
        )
    except OSError as e:
        print(f"위조 판별 서비스 실행 실패: {e.__class__.__name__}")
        return None
    print(f"위조 판별 서비스 시작 중 (포트 {port}, 모델 로딩에 시간이 걸립니다)")
    return process


def stop_forgery_service(process) -> None:
    if process is None or process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


@asynccontextmanager
async def run_forgery_service():
    process = start_forgery_service()
    try:
        yield
    finally:
        await asyncio.to_thread(stop_forgery_service, process)

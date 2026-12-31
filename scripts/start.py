"""启动 ORION 服务"""
import subprocess
import sys

if __name__ == "__main__":
    subprocess.run([sys.executable, "-m", "uvicorn", "backend.main:app",
                    "--host", "0.0.0.0", "--port", "8000", "--reload"], cwd=".")

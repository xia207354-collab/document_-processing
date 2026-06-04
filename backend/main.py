import os
import sys
import logging
from pathlib import Path

from dotenv import load_dotenv

# 在 PyInstaller 打包的环境中，需要特殊处理路径和工作目录
if getattr(sys, "frozen", False):
    # 打包后的环境：使用可执行文件所在目录
    exe_dir = Path(sys.executable).resolve().parent
    base_dir = exe_dir
    # 静态文件在 PyInstaller 的临时解压目录中
    resource_dir = Path(sys._MEIPASS)
    project_root = str(base_dir)

    # 关键：切换工作目录到 EXE 所在目录（确保能找到 .env 等配置文件）
    # 这样双击 EXE 时，工作目录就是 dist 目录，.env 文件应该放在这里
    os.chdir(str(exe_dir))

    # 如果是双击启动，添加启动提示信息
    try:
        if not sys.stdin.isatty():
            print("=" * 60)
            print("多源数据处理系统")
            print("=" * 60)
            print(f"工作目录: {os.getcwd()}")
            print(f"EXE 目录: {exe_dir}")
            print("=" * 60)
    except:
        pass
else:
    # 开发环境：使用文件路径计算
    base_dir = Path(__file__).resolve().parent  # backend目录
    resource_dir = base_dir
    project_root = str(base_dir.parent)

if project_root not in sys.path:
    sys.path.insert(0, project_root)
if str(base_dir) not in sys.path:
    sys.path.insert(0, str(base_dir))

# 加载 .env 文件（必须在导入 core.conf 之前，因为 conf.py 依赖环境变量）
load_dotenv()

load_dotenv(dotenv_path=base_dir / ".env")

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from app.multi_source_data_handler.router import (
    router as multi_source_data_handler_router,
)
from app.multi_source_data_handler.services.request_log_store import (
    install_request_log_handler,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    force=True,
)
install_request_log_handler()

app = FastAPI(
    title="多源数据处理系统",
    description="PDF、图片（png/jpg/jpeg/jp2/webp/gif/bmp）、Doc、Docx、Ppt、PPTx:多源数据处理",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 挂载静态文件
frontend_dir = resource_dir / "static"

if not frontend_dir.exists():
    frontend_dir = base_dir / "static"

# /static 直接映射到 frontend_dir（其下有 css/ 和 js/ 子目录）
if frontend_dir.exists():
    app.mount(
        "/static", StaticFiles(directory=str(frontend_dir)), name="static"
    )


@app.get("/")
async def index():
    index_path = frontend_dir / "index.html"
    if index_path.exists():
        return FileResponse(str(index_path))
    return {"error": "前端文件未找到"}


@app.get("/manifest.json")
async def manifest():
    manifest_path = frontend_dir / "manifest.json"
    if manifest_path.exists():
        return FileResponse(str(manifest_path))
    return {"error": "Manifest 清单文件未找到"}


@app.get("/asset-manifest.json")
async def asset_manifest():
    asset_path = frontend_dir / "asset-manifest.json"
    if asset_path.exists():
        return FileResponse(str(asset_path))
    return {"error": "Asset 资源清单文件未找到"}


@app.get("/favicon.ico")
async def favicon():
    favicon_path = frontend_dir / "favicon.ico"
    if favicon_path.exists():
        return FileResponse(str(favicon_path))
    return {"error": "网站图标未找到"}


# 包含业务路由（必须在 catch-all 之前注册，避免路由冲突）
app.include_router(multi_source_data_handler_router)


@app.get("/{filename:path}")
async def serve_root_static(filename: str):
    """提供 frontend 根目录下的其他静态文件（logo192.png 等）"""
    # 跳过 static/ 目录的请求（已由 StaticFiles 挂载处理）
    if filename.startswith("static/"):
        return {"error": "请使用 /static/ 路径"}
    file_path = frontend_dir / filename
    if file_path.exists() and file_path.is_file():
        return FileResponse(str(file_path))
    return {"error": f"文件未找到: {filename}"}

if __name__ == "__main__":
    try:
        print("=" * 60)
        print("多源数据处理系统")
        print("=" * 60)
        print(f"正在启动服务器...")
        print(f"访问地址: http://127.0.0.1:8201")
        print(f"按 CTRL+C 停止服务器")
        print("=" * 60)

        if getattr(sys, "frozen", False):
            uvicorn.run(
                app,
                host="127.0.0.1",
                port=8201,
                reload=False,
                log_level="info",
            )
        else:
            uvicorn.run(
                "main:app",
                host="127.0.0.1",
                port=8201,
                reload=True,
                log_level="info",
            )
    except KeyboardInterrupt:
        print("\n服务器已停止")
    except Exception as e:
        print(f"\n启动失败: {e}")
        import traceback
        traceback.print_exc()
        if getattr(sys, "frozen", False):
            input("\n按 Enter 键退出...")
        raise

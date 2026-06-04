@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================================
echo 多源数据处理系统
echo ============================================================
echo 正在启动 document_processing.exe
echo.

if exist "document_processing.exe" (
    document_processing.exe
) else (
    echo 错误: 未找到 document_processing.exe
    echo 请在 backend 目录运行: pyinstaller --clean document_processing.spec
    pause
    exit /b 1
)

if errorlevel 1 (
    echo.
    echo 程序异常退出，错误代码: %errorlevel%
    echo 如果提示端口被占用，请关闭已运行的程序或修改端口
    pause
)

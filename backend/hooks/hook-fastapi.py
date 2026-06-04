from PyInstaller.utils.hooks import collect_all, copy_metadata


datas = []
binaries = []
hiddenimports = ["multipart"]

for package_name in ("fastapi", "starlette", "uvicorn"):
    pkg_datas, pkg_binaries, pkg_hiddenimports = collect_all(package_name)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hiddenimports

for distribution_name in (
    "fastapi",
    "starlette",
    "uvicorn",
    "python-multipart",
):
    datas += copy_metadata(distribution_name)

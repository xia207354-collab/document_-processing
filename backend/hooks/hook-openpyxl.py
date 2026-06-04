from PyInstaller.utils.hooks import collect_all, copy_metadata


datas, binaries, hiddenimports = collect_all("openpyxl")
datas += copy_metadata("openpyxl")

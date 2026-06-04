from PyInstaller.utils.hooks import collect_all, copy_metadata


datas, binaries, hiddenimports = collect_all("opencc")
datas += copy_metadata("opencc-python-reimplemented")

from PyInstaller.utils.hooks import collect_all, copy_metadata

# Pandas 3.x contains compiled extension modules such as
# `pandas._libs._cyutility` that are easy to miss with manual hiddenimports.
# Let PyInstaller collect pandas' submodules, data files, and binaries.
datas, binaries, hiddenimports = collect_all("pandas")
datas += copy_metadata("pandas")

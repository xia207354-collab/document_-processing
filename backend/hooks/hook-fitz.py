from PyInstaller.utils.hooks import collect_all, copy_metadata


datas, binaries, hiddenimports = collect_all("pymupdf")
hiddenimports += ["fitz"]
datas += copy_metadata("PyMuPDF")

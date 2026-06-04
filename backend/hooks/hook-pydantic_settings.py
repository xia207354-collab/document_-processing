from PyInstaller.utils.hooks import collect_all, copy_metadata


datas, binaries, hiddenimports = collect_all("pydantic_settings")
datas += copy_metadata("pydantic-settings")
datas += copy_metadata("python-dotenv")

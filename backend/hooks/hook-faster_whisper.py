from PyInstaller.utils.hooks import collect_all, collect_dynamic_libs, copy_metadata


datas = []
binaries = []
hiddenimports = []

for package_name in (
    "faster_whisper",
    "ctranslate2",
    "huggingface_hub",
    "tokenizers",
):
    pkg_datas, pkg_binaries, pkg_hiddenimports = collect_all(package_name)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hiddenimports

binaries += collect_dynamic_libs("onnxruntime")
hiddenimports += ["onnxruntime"]

for distribution_name in (
    "faster-whisper",
    "ctranslate2",
    "huggingface_hub",
    "tokenizers",
    "onnxruntime",
):
    datas += copy_metadata(distribution_name)

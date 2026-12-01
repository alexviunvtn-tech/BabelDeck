"""Download and convert translation models into models/ and merge their hashes into models/manifest.json.

Run in a separate venv (tools\\.venv-convert) with: ctranslate2 transformers torch sentencepiece protobuf.
This is the only place that downloads from the internet.

    python tools/convert_models.py                    # opus-mt (default)
    python tools/convert_models.py --engine tcbig     # opus-mt tc-big
    python tools/convert_models.py --engine hymt2     # Hy-MT2 1.8B GGUF from tencent
    python tools/convert_models.py --engine tgemma4b  # TranslateGemma 4B -> GGUF Q4_K_M, asks for a Hugging Face token
"""
import argparse
import getpass
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
BUILD = ROOT / "tools" / ".build"  # git-ignored: llama.cpp checkout, its binaries, f16 intermediate

# llama.cpp tag vendored by llama-cpp-python 0.3.38 (pyproject extra "llm"), so the GGUF matches the loader.
LLAMA_CPP_TAG = "b12651"
LLAMA_BIN_ZIP = f"llama-{LLAMA_CPP_TAG}-bin-win-cpu-x64.zip"
LLAMA_BIN_SHA256 = "b2d794fa7587aba29f654d717ff9b73e31caeabf50a7766692903008bbe0855d"
LLAMA_RUNTIME = f"llama-cpp-{LLAMA_CPP_TAG}"  # folder in models/ with the DLLs the app loads
LLAMA_RUNTIME_DLLS = {"llama.dll", "ggml.dll", "ggml-base.dll", "mtmd.dll", "libomp.dll"}  # + every ggml-cpu-*.dll

CT2 = {
    "opus": {"opus-mt-ru-en": "Helsinki-NLP/opus-mt-ru-en", "opus-mt-en-ru": "Helsinki-NLP/opus-mt-en-ru"},
    "tcbig": {"opus-mt-tc-big-zle-en": "Helsinki-NLP/opus-mt-tc-big-zle-en",
              "opus-mt-tc-big-en-zle": "Helsinki-NLP/opus-mt-tc-big-en-zle"},
}
HYMT2 = ("tencent/Hy-MT2-1.8B-GGUF", "a0c709d9fac510f2c807aa3af52872340dc37a4a", "Hy-MT2-1.8B-Q8_0.gguf")
TGEMMA = ("google/translategemma-4b-it", "10042cb0e6e7fdce748996a71dc3dc432a4e0c89",
          "translategemma-4b-it-Q4_K_M.gguf")
LICENSES = {
    "opus": "https://huggingface.co/Helsinki-NLP/opus-mt-ru-en (model card, License)",
    "tcbig": "https://huggingface.co/Helsinki-NLP/opus-mt-tc-big-en-zle (model card, License: CC-BY 4.0)",
    "hymt2": f"https://huggingface.co/{HYMT2[0]}/blob/{HYMT2[1]}/LICENSE.txt",
    "tgemma4b": "https://ai.google.dev/gemma/terms (Gemma Terms of Use)",
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def merge_manifest(old: dict | None, engine_files: dict[str, str], prefixes=()) -> dict:
    """Engine's new hashes over the old manifest; old entries under `prefixes` (this engine) are dropped."""
    files = {k: v for k, v in ((old or {}).get("files") or {}).items() if not k.startswith(tuple(prefixes))}
    return {"files": {**files, **engine_files}}


def accept_license(engine: str) -> None:
    print(f"License for {engine}: {LICENSES[engine]}")
    if input("Read it. Do you accept it? [y/N] ").strip().lower() not in {"y", "yes", "д", "да"}:
        sys.exit("License not accepted: nothing downloaded.")


def run(*args) -> None:
    subprocess.run([str(a) for a in args], check=True)


def fetch_ct2(engine: str) -> list[str]:
    import ctranslate2

    for name, repo in CT2[engine].items():
        print(f"converting {repo} -> models/{name}")
        conv = ctranslate2.converters.TransformersConverter(repo, copy_files=["source.spm", "target.spm"])
        conv.convert(str(MODELS / name), quantization="int8", force=True)
    return list(CT2[engine])


def llama_bins() -> Path:
    """Official llama.cpp release binaries at LLAMA_CPP_TAG, sha256-pinned."""
    bins = BUILD / f"llama-bin-{LLAMA_CPP_TAG}"
    if not bins.is_dir():
        BUILD.mkdir(parents=True, exist_ok=True)
        zip_path = BUILD / LLAMA_BIN_ZIP
        url = f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_CPP_TAG}/{LLAMA_BIN_ZIP}"
        urllib.request.urlretrieve(url, zip_path)
        if sha256(zip_path) != LLAMA_BIN_SHA256:
            zip_path.unlink()
            sys.exit(f"{LLAMA_BIN_ZIP}: sha256 mismatch, deleted.")
        with zipfile.ZipFile(zip_path) as z:
            z.extractall(bins)
        zip_path.unlink()
    return bins


def fetch_llama_runtime() -> str:
    """The wheel's own DLLs are built for the CI runner's CPU (illegal instruction on AVX2-only CPUs, see
    Docs/llm-probe-notes.md). The app loads these official ones via LLAMA_CPP_LIB_PATH; ggml picks the CPU variant."""
    bins, dst = llama_bins(), MODELS / LLAMA_RUNTIME
    dst.mkdir(exist_ok=True)
    for dll in bins.rglob("*.dll"):
        if dll.name in LLAMA_RUNTIME_DLLS or dll.name.startswith("ggml-cpu-"):
            shutil.copy2(dll, dst / dll.name)
    return LLAMA_RUNTIME


def fetch_hymt2() -> list[str]:
    from huggingface_hub import hf_hub_download

    repo, rev, name = HYMT2
    hf_hub_download(repo, name, revision=rev, local_dir=MODELS)
    return [name, fetch_llama_runtime()]


def fetch_tgemma4b() -> list[str]:
    from huggingface_hub import snapshot_download

    token = os.environ.get("HF_TOKEN") or getpass.getpass("Hugging Face token (Read access, not shown, not saved): ")
    repo, rev, name = TGEMMA
    hf_dir = snapshot_download(repo, revision=rev, token=token)
    src = BUILD / f"llama.cpp-{LLAMA_CPP_TAG}"
    if not src.is_dir():
        run("git", "clone", "--depth", "1", "--branch", LLAMA_CPP_TAG, "https://github.com/ggml-org/llama.cpp", src)
    f16 = BUILD / "translategemma-4b-it-f16.gguf"
    run(sys.executable, src / "convert_hf_to_gguf.py", hf_dir, "--outtype", "f16", "--outfile", f16)
    run(next(llama_bins().rglob("llama-quantize.exe")), f16, MODELS / name, "Q4_K_M")
    f16.unlink()
    return [name, fetch_llama_runtime()]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", choices=["opus", "tcbig", "tgemma4b", "hymt2"], default="opus")
    engine = ap.parse_args(argv).engine
    accept_license(engine)
    MODELS.mkdir(exist_ok=True)
    names = {"hymt2": fetch_hymt2, "tgemma4b": fetch_tgemma4b}.get(engine, lambda: fetch_ct2(engine))()
    paths = [p for n in names for p in ([MODELS / n] if (MODELS / n).is_file() else sorted((MODELS / n).rglob("*")))]
    files = {p.relative_to(MODELS).as_posix(): sha256(p) for p in paths if p.is_file()}
    manifest = MODELS / "manifest.json"
    old = json.loads(manifest.read_text(encoding="utf-8")) if manifest.is_file() else None
    prefixes = [n + ("" if (MODELS / n).is_file() else "/") for n in names]
    manifest.write_text(json.dumps(merge_manifest(old, files, prefixes), indent=2), encoding="utf-8")
    print(f"{engine}: {len(files)} files in manifest")
    return 0


if __name__ == "__main__":
    sys.exit(main())

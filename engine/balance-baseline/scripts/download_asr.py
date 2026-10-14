"""Download the small multilingual Whisper model using the existing ModelScope SDK."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT.parent / ".cache"
(CACHE / "tmp").mkdir(parents=True, exist_ok=True)
os.environ.setdefault("MODELSCOPE_CACHE", str(CACHE / "modelscope"))
os.environ.setdefault("HF_HOME", str(CACHE / "huggingface"))
os.environ.setdefault("TMPDIR", str(CACHE / "tmp"))

if __name__ == "__main__":
    from modelscope import snapshot_download
    print(snapshot_download("pengzhendong/faster-whisper-small",
                            local_dir=str(ROOT / "models" / "faster-whisper-small")))

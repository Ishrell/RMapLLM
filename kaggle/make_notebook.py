"""Writes kaggle/rmapllm_kaggle.ipynb. Edit the cells here, then run:  python kaggle/make_notebook.py"""
import json
from pathlib import Path

MD, CODE = "markdown", "code"

cells = [
(MD, """# RMapLLM on Kaggle

Runs the RMapLLM evaluation on a Kaggle GPU with a local llama.cpp server, sending several
requests at once. Results are written to `/kaggle/working/RMapLLM/results/` and appear in the
notebook's **Output** tab when the run finishes (or after **Save Version**).

**Before running**

1. Settings: **Accelerator: GPU T4 x2** (or P100) and **Internet: on** (needs a phone-verified account).
2. Upload one private Kaggle Dataset holding **`rmapllm_code.zip`** (the pipeline; Kaggle unpacks it) and
   your **`.gguf` model file**, and attach it with **Add Input**. The notebook finds both by itself and
   checks the model's fingerprint (`MODEL_SHA256`), so the weights match your local runs.
   No GitHub access is needed. Without the code zip it clones `REPO`; without a `.gguf` it downloads `MODEL_URL`.
3. Edit the settings cell if needed, then **Run All**.

A session can run at most 12 hours. Runs are resumable: to continue an unfinished run in a new
session, attach the previous version's output as an input and set `RESUME_FROM`.
"""),
(CODE, """# ---------- settings ----------
REPO = "https://github.com/Ishrell/RMapLLM.git"   # used only if no code is attached
LLAMA_BUILD = "b12445"          # same llama.cpp build as the laptop runs

MODEL_PATH = ""                 # "" = use the .gguf found in the attached inputs
MODEL_URL = ""                  # used only if no .gguf is attached and MODEL_PATH is empty
MODEL_SHA256 = "676c35070db6dbe52f93e9c864ee0fba4eddea94b9c875d9cb10daff453fbaee"  # laptop's Gemma 4 E4B Q4_0; "" to skip
MODEL_BYTES = 5154941280        # size of that file, to tell a different file from an incomplete upload
MODEL_NAME = "gemma-4-E4B-q4"   # label stored in every results row

THINKING = True                 # False = thinking off, as in the main results
WORKERS = 4                     # requests at once = server slots; 4 fits a 16 GB T4 with this model
SPLIT = "dev"                   # dev only until prompts are frozen
LIMIT = None                    # e.g. 20 for a quick pilot; None = whole split
CONDITIONS = "direct,gold,cot,extract,map"   # all: direct,cot,cot_brief,restate,extract,extract_compare,gold,gold_cot,map,direct_shuf,gold_shuf
RESUME_FROM = ""                # path to a results .jsonl from an earlier session, to continue it

CAP = 6000 if THINKING else None   # thinking needs room: it counts against the reply cap
SLOT_CTX = 8192                     # context per request slot (prompt + reply)
OUT = f"results/{MODEL_NAME}-{'thinking' if THINKING else 'nothinking'}-kaggle.jsonl"
"""),
(CODE, """import subprocess
print(subprocess.run(["nvidia-smi"], capture_output=True, text=True).stdout)
"""),
(MD, "## 1. Get the pipeline (attached code first, GitHub otherwise)"),
(CODE, """import glob, os, shutil, subprocess, zipfile
os.chdir("/kaggle/working")
if not os.path.isdir("RMapLLM"):
    found = glob.glob("/kaggle/input/**/relmap/evaluate.py", recursive=True)
    zips = glob.glob("/kaggle/input/**/rmapllm_code*.zip", recursive=True)
    if found:
        src = os.path.dirname(os.path.dirname(found[0]))
        shutil.copytree(src, "RMapLLM")
        print("using attached code from", src)
    elif zips:
        zipfile.ZipFile(zips[0]).extractall("RMapLLM")
        print("using attached code from", zips[0])
    else:
        subprocess.run(["git", "clone", "--depth", "1", REPO, "RMapLLM"], check=True)
        print("using code from", REPO)
os.chdir("/kaggle/working/RMapLLM")
assert os.path.exists("relmap/evaluate.py") and os.path.exists("data/questions.jsonl"), "pipeline files missing"
if RESUME_FROM:
    os.makedirs("results", exist_ok=True)
    subprocess.run(["cp", RESUME_FROM, OUT], check=True)
    print("resuming from", RESUME_FROM)
"""),
(MD, """## 2. Install llama.cpp

Uses the official Linux CUDA build of the same version as the laptop. If it cannot see the GPU
(for example a driver too old for CUDA 12.8), it builds the same version from source instead (about 15 to 25 minutes)."""),
(CODE, """import glob, os, subprocess, urllib.request, tarfile

def fetch(url, dest):
    if not os.path.exists(dest):
        print("downloading", url)
        urllib.request.urlretrieve(url, dest)

base = f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_BUILD}"
os.makedirs("/kaggle/llama", exist_ok=True)
for name in (f"llama-{LLAMA_BUILD}-bin-ubuntu-cuda-12.8-x64.tar.gz",
             f"cudart-llama-{LLAMA_BUILD}-bin-ubuntu-cuda-12.8-x64.tar.gz"):
    path = f"/kaggle/llama/{name}"
    fetch(f"{base}/{name}", path)
    with tarfile.open(path) as t:
        t.extractall("/kaggle/llama/bin")

servers = glob.glob("/kaggle/llama/bin/**/llama-server", recursive=True)
SERVER = servers[0] if servers else None
lib_dirs = sorted({os.path.dirname(p) for p in glob.glob("/kaggle/llama/bin/**/*.so*", recursive=True)})
ENV = dict(os.environ, LD_LIBRARY_PATH=":".join(lib_dirs + [os.environ.get("LD_LIBRARY_PATH", "")]))

def sees_gpu(server):
    if not server:
        return False
    os.chmod(server, 0o755)
    out = subprocess.run([server, "--list-devices"], capture_output=True, text=True, env=ENV)
    print(out.stdout[-800:], out.stderr[-800:])
    return "CUDA" in out.stdout + out.stderr

if not sees_gpu(SERVER):
    print("prebuilt binary cannot use the GPU; building from source")
    subprocess.run(["git", "clone", "--depth", "1", "--branch", LLAMA_BUILD,
                    "https://github.com/ggml-org/llama.cpp", "/kaggle/llama/src"], check=True)
    subprocess.run(["cmake", "-S", "/kaggle/llama/src", "-B", "/kaggle/llama/build", "-DGGML_CUDA=ON",
                    "-DCMAKE_CUDA_ARCHITECTURES=60;75", "-DLLAMA_CURL=OFF"], check=True)
    subprocess.run(["cmake", "--build", "/kaggle/llama/build", "--target", "llama-server", "-j", str(os.cpu_count())], check=True)
    SERVER, ENV = "/kaggle/llama/build/bin/llama-server", dict(os.environ)
    assert sees_gpu(SERVER), "llama-server still does not see a GPU: check the accelerator setting"
print("using", SERVER)
"""),
(MD, "## 3. Get the model and check it is the expected file"),
(CODE, """import glob, hashlib, os, urllib.request
attached = glob.glob("/kaggle/input/**/*.gguf", recursive=True)
for p in attached:
    print("attached:", p, os.path.getsize(p), "bytes")
if MODEL_PATH:
    MODEL = MODEL_PATH
elif attached:
    same_size = [p for p in attached if os.path.getsize(p) == MODEL_BYTES]
    MODEL = (same_size or attached)[0]
    if len(attached) > 1:
        print("several .gguf files attached; using", MODEL, "(set MODEL_PATH to choose)")
else:
    assert MODEL_URL, "attach a .gguf file, or set MODEL_PATH or MODEL_URL in the settings cell"
    MODEL = "/kaggle/model.gguf"
    if not os.path.exists(MODEL):
        print("downloading model...")
        urllib.request.urlretrieve(MODEL_URL, MODEL)
size = os.path.getsize(MODEL)
print(MODEL, size, "bytes")
if MODEL_SHA256 and MODEL_BYTES and size != MODEL_BYTES:
    why = ("smaller: the upload is probably incomplete, upload it again" if size < MODEL_BYTES
           else "larger: this is a different file")
    raise AssertionError(f"model is {size} bytes, expected {MODEL_BYTES} ({why}). "
                         "Set MODEL_SHA256 = '' only if you accept different weights from the laptop runs.")
if MODEL_SHA256:
    h = hashlib.sha256()
    with open(MODEL, "rb") as f:
        for block in iter(lambda: f.read(1 << 24), b""):
            h.update(block)
    assert h.hexdigest() == MODEL_SHA256, (f"model fingerprint differs: {h.hexdigest()}. Same size but different "
        "content: a different release of the same quantization, or a damaged upload. "
        "Set MODEL_SHA256 = '' only if you accept different weights from the laptop runs.")
    print("model fingerprint matches")
"""),
(MD, "## 4. Start the server"),
(CODE, """import subprocess, time, urllib.request
cmd = [SERVER, "-m", MODEL, "--host", "127.0.0.1", "--port", "8080", "-ngl", "99",
       "-c", str(SLOT_CTX * WORKERS), "--parallel", str(WORKERS)]
if not THINKING:
    cmd += ["--reasoning", "off"]
log = open("/kaggle/working/server.log", "w")
server = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=dict(ENV, CUDA_VISIBLE_DEVICES="0"))
for _ in range(300):
    try:
        if urllib.request.urlopen("http://127.0.0.1:8080/health").status == 200:
            print("server ready"); break
    except Exception:
        time.sleep(2)
else:
    print(open("/kaggle/working/server.log").read()[-3000:])
    raise RuntimeError("server did not start; see the log above")
"""),
(MD, "## 5. Check, then run"),
(CODE, """import json, subprocess
flags = ["--model", MODEL_NAME, "--base-url", "http://127.0.0.1:8080/v1",
         "--extra-body", json.dumps({"chat_template_kwargs": {"enable_thinking": THINKING}})]
if CAP:
    flags += ["--answer-cap", str(CAP), "--reasoning-cap", str(CAP)]
subprocess.run(["python", "-m", "relmap.evaluate", "check", *flags, "--n", "2"], check=True)
"""),
(CODE, """import subprocess, time
run = ["python", "-m", "relmap.evaluate", "run", *flags, "--split", SPLIT, "--conditions", CONDITIONS,
       "--workers", str(WORKERS), "--out", OUT]
if LIMIT:
    run += ["--limit", str(LIMIT)]
start = time.time()
subprocess.run(run, check=True)
if "extract" in CONDITIONS.split(","):
    # re-read: a second request only where code could not match the stored extract lists
    subprocess.run([*run[:run.index("--conditions") + 1], "reread", *run[run.index("--conditions") + 2:]], check=True)
print(f"finished in {(time.time() - start) / 3600:.2f} hours; results in /kaggle/working/RMapLLM/{OUT}")
"""),
(MD, """## 6. Compare and stop

Download the results file from the **Output** tab. To compare with another results file
(for example the thinking-off run), put both in `results/` and run
`python -m relmap.evaluate compare <file A> <file B>`."""),
(CODE, """server.terminate()
print("server stopped")
"""),
]

nb = {
    "cells": [
        {"cell_type": kind, "metadata": {}, "source": text.strip("\n").splitlines(keepends=True),
         **({"execution_count": None, "outputs": []} if kind == CODE else {})}
        for kind, text in cells
    ],
    "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                 "language_info": {"name": "python"},
                 "kaggle": {"accelerator": "nvidiaTeslaT4", "isInternetEnabled": True, "isGpuEnabled": True}},
    "nbformat": 4, "nbformat_minor": 5,
}
out = Path(__file__).with_name("rmapllm_kaggle.ipynb")
out.write_text(json.dumps(nb, indent=1), encoding="utf-8")
print("wrote", out)

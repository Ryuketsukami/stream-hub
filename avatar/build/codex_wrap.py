"""Runs the real Codex CLI, then puts the generated picture where the caller expects it.

Over SSH the Codex sandbox cannot start its shell, so Codex draws the picture but cannot copy it
into the job folder. Codex stays read-only; this wrapper does the copy from Codex's own
generated_images folder for exactly the session it just ran.
"""
import glob
import os
import re
import shutil
import subprocess
import sys

# The real Codex CLI: $CODEX_REAL, else `codex` from PATH (on Windows that is codex.cmd from npm).
REAL_CODEX = os.environ.get("CODEX_REAL") or shutil.which("codex") or "codex"

arguments = sys.argv[1:]
prompt = sys.stdin.buffer.read() if "-" in arguments else b""
finished = subprocess.run([REAL_CODEX] + arguments, input=prompt, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
sys.stdout.buffer.write(finished.stdout)
sys.stdout.flush()

if "exec" in arguments and "-C" in arguments:
    job_folder = arguments[arguments.index("-C") + 1]
    input_names = {arguments[i + 1].lower() for i, a in enumerate(arguments[:-1]) if a == "-i"}
    prompt_text = prompt.decode("utf-8", "replace")
    named = re.search(r"([A-Za-z0-9_\-]+)\.png\s*という名前で保存", prompt_text)
    candidates = [named.group(1)] if named else [
        name for name in re.findall(r"([A-Za-z0-9_\-]+)\.png", prompt_text) if (name + ".png").lower() not in input_names
    ]
    session = re.search(r"session id:\s*([0-9a-f\-]{36})", finished.stdout.decode("utf-8", "replace"))
    if candidates and session:
        target = os.path.join(job_folder, candidates[0] + ".png")
        pictures = sorted(
            glob.glob(os.path.join(os.path.expanduser("~"), ".codex", "generated_images", session.group(1), "*.png")),
            key=os.path.getmtime,
        )
        if not os.path.isfile(target) and pictures:
            shutil.copy(pictures[-1], target)
            print("[codex_wrap] copied %s -> %s (%d picture(s) in the session)" % (pictures[-1], target, len(pictures)))
        elif not pictures:
            print("[codex_wrap] no picture was generated in session %s" % session.group(1))
sys.exit(finished.returncode)

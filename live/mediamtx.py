"""MediaMTX, the program that takes the one stream in: find it, install it, configure it, start it."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import socket
import subprocess
import tarfile
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from hub import paths

from . import proc

VERSION = "1.22.1"
RELEASES = "https://github.com/bluenviron/mediamtx/releases/download"
# SHA-256 of each archive, copied from checksums.sha256 of the v1.22.1 release.
ARCHIVES = {
    ("linux", "amd64"): ("mediamtx_v1.22.1_linux_amd64.tar.gz", "654fefeaefacec7af6b439ab918cddef24189111a50a6df23ee29aa0c0c31d13"),
    ("windows", "amd64"): ("mediamtx_v1.22.1_windows_amd64.zip", "6e089bab90e6bc95ac1493665935c27c6f0c317df085785f14ed704c366b80a2"),
}
_PROCESSORS = {"x86_64": "amd64", "amd64": "amd64"}
PROGRAM = "mediamtx.exe" if proc.WINDOWS else "mediamtx"
CONFIG_NAME = "mediamtx.yml"
LOG_NAME = "mediamtx.log"


def _bracketed(host: str) -> str:
    """An IPv6 address needs brackets wherever a port follows it."""
    return f"[{host}]" if ":" in host else host


@dataclass(frozen=True)
class Relay:
    host: str
    rtmp_port: int
    path: str

    @classmethod
    def from_settings(cls, settings: dict[str, Any]) -> Relay:
        relay = settings["relay"]
        return cls(host=str(relay["host"]), rtmp_port=int(relay["rtmp_port"]), path=str(relay["path"]).strip("/"))

    @property
    def local_host(self) -> str:
        """A host that reaches the relay from this machine, also when it listens on every address."""
        return {"": "127.0.0.1", "0.0.0.0": "127.0.0.1", "::": "::1"}.get(self.host, self.host)

    @property
    def listens_on(self) -> str:
        return f"{_bracketed(self.host)}:{self.rtmp_port}"

    @property
    def address(self) -> str:
        """Where the forwarders, which run next to MediaMTX, read the stream."""
        return f"rtmp://{_bracketed(self.local_host)}:{self.rtmp_port}/{self.path}"

    def taken(self) -> bool:
        """Is something already taking connections where the relay would listen?"""
        try:
            socket.create_connection((self.local_host, self.rtmp_port), timeout=2).close()
        except OSError:
            return False
        return True


def cache_dir() -> Path:
    return paths.data_dir() / "cache"


def bin_dir() -> Path:
    return cache_dir() / "bin"


def find() -> Path | None:
    """The copy installed by `install()` if there is one, else the one on PATH.

    The installed copy comes first because the config below is written for that version.
    """
    installed = bin_dir() / PROGRAM
    if installed.is_file():
        return installed
    on_path = shutil.which("mediamtx")
    return Path(on_path) if on_path else None


def _version(program: Path) -> str | None:
    try:
        flags = {"creationflags": proc.NO_WINDOW} if proc.WINDOWS else {}
        done = subprocess.run([str(program), "--version"], capture_output=True, text=True, timeout=20, **flags)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() or None


def _unpack(archive: Path, target: Path) -> None:
    """Copy the one program file out of the archive. Nothing else in it is written anywhere."""
    missing = RuntimeError(f"{archive.name} has no file named {PROGRAM}")
    try:
        if archive.name.endswith(".zip"):
            with zipfile.ZipFile(archive) as bundle:
                program = bundle.read(PROGRAM)
        else:
            with tarfile.open(archive) as bundle:
                member = bundle.extractfile(PROGRAM)
                if member is None:
                    raise missing
                program = member.read()
    except KeyError:
        raise missing from None
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    try:
        part.write_bytes(program)
        part.chmod(0o755)
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)


def install() -> Path:
    """Download the pinned release for this machine, check it, and unpack it into data/cache/bin/."""
    target = bin_dir() / PROGRAM
    if _version(target) == f"v{VERSION}":
        return target
    system = platform.system().lower()
    processor = _PROCESSORS.get(platform.machine().lower(), platform.machine().lower())
    if (system, processor) not in ARCHIVES:
        raise RuntimeError(
            f"no pinned MediaMTX build for {system} {processor}; "
            f"get v{VERSION} from https://github.com/bluenviron/mediamtx/releases and put it on PATH"
        )
    name, expected = ARCHIVES[(system, processor)]
    archive = cache_dir() / name
    archive.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    try:
        with urllib.request.urlopen(f"{RELEASES}/v{VERSION}/{name}", timeout=60) as response, archive.open("wb") as out:
            while chunk := response.read(1 << 20):
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != expected:
            raise RuntimeError(f"{name}: SHA-256 is {digest.hexdigest()}, expected {expected}; nothing was installed")
        _unpack(archive, target)
    finally:
        archive.unlink(missing_ok=True)
    return target


def config_text(relay: Relay) -> str:
    """RTMP in on the relay address, one path, every other way in or out switched off.

    Keys are those of the mediamtx.yml shipped with v1.22.1. A value in JSON form is valid YAML.
    """
    return "\n".join(
        [
            "# Written by `hub live relay up` on every start. Edits are lost.",
            "logLevel: warn",
            "rtmp: true",
            f"rtmpAddress: {json.dumps(relay.listens_on)}",
            "rtsp: false",
            "hls: false",
            "webrtc: false",
            "srt: false",
            "moq: false",
            "paths:",
            f"  {json.dumps(relay.path)}:",
            "",
        ]
    )


def write_config(relay: Relay) -> Path:
    config = cache_dir() / CONFIG_NAME
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(config_text(relay), encoding="utf-8")
    return config


def start(config: Path) -> subprocess.Popen[Any]:
    """Run MediaMTX as a child. What it says goes to data/cache/mediamtx.log, started fresh each time."""
    program = find()
    if program is None:
        raise FileNotFoundError("MediaMTX is not installed; run `hub live relay install`")
    with (config.parent / LOG_NAME).open("wb") as log:
        return proc.spawn([str(program), str(config)], stdout=log, stderr=subprocess.STDOUT)

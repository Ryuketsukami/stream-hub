import hashlib
import io
import os
import re
import sys
import tarfile
import zipfile

import pytest

from hub import config
from live import mediamtx

pytestmark = pytest.mark.timeout(20)

# These tests stand a shell script in for the MediaMTX program, which Windows cannot run.
# On Windows the real download, check and unpack are covered by the integration test.
unix_only = pytest.mark.skipif(sys.platform == "win32", reason="uses a shell script as the stand-in program")

# A stand-in program that answers `--version` the way MediaMTX does.
FAKE_PROGRAM = f"#!/bin/sh\necho v{mediamtx.VERSION}\n".encode()


def tar_gz(files):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as bundle:
        for name, content in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            bundle.addfile(info, io.BytesIO(content))
    return data.getvalue()


def zipped(files):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as bundle:
        for name, content in files.items():
            bundle.writestr(name, content)
    return data.getvalue()


@pytest.fixture
def download(monkeypatch):
    """Serves the given bytes in place of GitHub and records what was asked for."""
    asked = []

    def serve(content, system="Linux", machine="x86_64", pinned=None):
        def urlopen(url, timeout=None):
            asked.append(url)
            return io.BytesIO(content)

        monkeypatch.setattr(mediamtx.urllib.request, "urlopen", urlopen)
        monkeypatch.setattr(mediamtx.platform, "system", lambda: system)
        monkeypatch.setattr(mediamtx.platform, "machine", lambda: machine)
        if pinned is not None:
            key = (system.lower(), "amd64")
            monkeypatch.setitem(mediamtx.ARCHIVES, key, (mediamtx.ARCHIVES[key][0], pinned))
        return asked

    return serve


def test_the_default_relay_is_where_the_readme_points_obs():
    relay = mediamtx.Relay.from_settings(config.load_settings())
    assert (relay.host, relay.rtmp_port, relay.path) == ("127.0.0.1", 1935, "live"), relay
    assert relay.address == "rtmp://127.0.0.1:1935/live", relay.address


@pytest.mark.parametrize(
    ("host", "reads_from"),
    [("127.0.0.1", "127.0.0.1"), ("192.0.2.10", "192.0.2.10"), ("0.0.0.0", "127.0.0.1"), ("", "127.0.0.1"), ("::", "[::1]"), ("fd7a::1", "[fd7a::1]")],
)
def test_forwarders_read_from_an_address_that_can_be_connected_to(host, reads_from):
    relay = mediamtx.Relay(host, 1935, "live")
    assert relay.address == f"rtmp://{reads_from}:1935/live", f"host {host!r} gave {relay.address}"


@pytest.mark.parametrize(("host", "listens_on"), [("0.0.0.0", "0.0.0.0:1935"), ("", ":1935"), ("::", "[::]:1935"), ("fd7a::1", "[fd7a::1]:1935")])
def test_the_config_listens_where_the_settings_say_with_brackets_for_ipv6(host, listens_on):
    lines = mediamtx.config_text(mediamtx.Relay(host, 1935, "live")).splitlines()
    assert f'rtmpAddress: "{listens_on}"' in lines, f"host {host!r} gave {[line for line in lines if 'rtmpAddress' in line]}"


def test_the_config_takes_rtmp_on_the_configured_address_and_nothing_else():
    lines = mediamtx.config_text(mediamtx.Relay("192.0.2.10", 1940, "show")).splitlines()
    assert "rtmp: true" in lines, lines
    assert 'rtmpAddress: "192.0.2.10:1940"' in lines, f"RTMP must be bound to the configured host and port: {lines}"
    for protocol in ("rtsp", "hls", "webrtc", "srt", "moq"):
        assert f"{protocol}: false" in lines, f"{protocol} is on by default in MediaMTX and must be switched off: {lines}"
    assert lines[-2:] == ["paths:", '  "show":'], f"only the configured path may be published to: {lines[-2:]}"
    assert not [line for line in lines if re.match(r"(api|metrics|pprof|playback): true", line)], "a side service was switched on"


def test_a_path_in_the_settings_cannot_break_out_of_its_line_in_the_config():
    text = mediamtx.config_text(mediamtx.Relay("127.0.0.1", 1935, 'live":\nrtsp: true\n"x'))
    assert "\nrtsp: true" not in text, f"a line was injected into the config:\n{text}"


def test_write_config_puts_it_in_the_cache_folder(data_folder):
    relay = mediamtx.Relay("127.0.0.1", 1935, "live")
    written = mediamtx.write_config(relay)
    assert written == data_folder / "cache" / "mediamtx.yml", written
    assert written.read_text(encoding="utf-8") == mediamtx.config_text(relay)


@unix_only
def test_find_prefers_the_installed_copy_then_path_then_nothing(data_folder, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    assert mediamtx.find() is None, f"nothing is installed, found {mediamtx.find()}"

    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    on_path = elsewhere / "mediamtx"
    on_path.write_bytes(FAKE_PROGRAM)
    on_path.chmod(0o755)
    monkeypatch.setenv("PATH", str(elsewhere))
    assert mediamtx.find() == on_path, f"expected the copy on PATH, found {mediamtx.find()}"

    installed = data_folder / "cache" / "bin" / "mediamtx"
    installed.parent.mkdir(parents=True)
    installed.write_bytes(FAKE_PROGRAM)
    assert mediamtx.find() == installed, f"expected the installed copy to win, found {mediamtx.find()}"


def test_the_pinned_archives_are_this_version_with_full_sha256_values():
    assert set(mediamtx.ARCHIVES) == {("linux", "amd64"), ("windows", "amd64")}, sorted(mediamtx.ARCHIVES)
    for (system, processor), (name, digest) in mediamtx.ARCHIVES.items():
        assert name.startswith(f"mediamtx_v{mediamtx.VERSION}_{system}_{processor}."), f"{name} is not v{mediamtx.VERSION}"
        assert re.fullmatch(r"[0-9a-f]{64}", digest), f"{name}: {digest!r} is not a SHA-256"


@unix_only
def test_install_unpacks_only_the_program_from_a_checked_tar(data_folder, download):
    archive = tar_gz({"mediamtx": FAKE_PROGRAM, "mediamtx.yml": b"rtsp: true\n", "LICENSE": b"MIT"})
    asked = download(archive, pinned=hashlib.sha256(archive).hexdigest())
    program = mediamtx.install()
    assert program == data_folder / "cache" / "bin" / "mediamtx", program
    assert program.read_bytes() == FAKE_PROGRAM, "the unpacked program is not the one in the archive"
    assert os.access(program, os.X_OK), "the program is not executable"
    assert asked == [f"https://github.com/bluenviron/mediamtx/releases/download/v{mediamtx.VERSION}/mediamtx_v{mediamtx.VERSION}_linux_amd64.tar.gz"], asked
    assert sorted(p.name for p in (data_folder / "cache" / "bin").iterdir()) == ["mediamtx"], "something else was unpacked"
    assert sorted(p.name for p in (data_folder / "cache").iterdir()) == ["bin"], "the downloaded archive was left behind"


def test_install_refuses_an_archive_with_the_wrong_checksum(data_folder, download):
    tampered = tar_gz({"mediamtx": b"#!/bin/sh\necho not the real one\n"})
    download(tampered)
    with pytest.raises(RuntimeError) as failure:
        mediamtx.install()
    message = str(failure.value)
    assert hashlib.sha256(tampered).hexdigest() in message, f"the message must show the checksum it got: {message}"
    assert mediamtx.ARCHIVES[("linux", "amd64")][1] in message, f"the message must show the checksum it expected: {message}"
    left = [str(p.relative_to(data_folder)) for p in data_folder.rglob("*") if p.is_file()]
    assert left == [], f"files were left from a refused download: {left}"


@unix_only
def test_install_that_cannot_put_the_program_in_place_leaves_no_half_file(data_folder, download, monkeypatch):
    archive = tar_gz({"mediamtx": FAKE_PROGRAM})
    download(archive, pinned=hashlib.sha256(archive).hexdigest())

    def refuse(source, target):
        raise PermissionError(13, "The process cannot access the file because it is being used by another process", str(target))

    monkeypatch.setattr(mediamtx.os, "replace", refuse)
    with pytest.raises(PermissionError):
        mediamtx.install()
    left = [str(p.relative_to(data_folder)) for p in data_folder.rglob("*") if p.is_file()]
    assert left == [], f"files were left behind: {left}"


@unix_only
def test_install_does_not_download_again_when_this_version_is_there(data_folder, download):
    archive = tar_gz({"mediamtx": FAKE_PROGRAM})
    asked = download(archive, pinned=hashlib.sha256(archive).hexdigest())
    first = mediamtx.install()
    second = mediamtx.install()
    assert second == first
    assert len(asked) == 1, f"downloaded {len(asked)} times"


@unix_only
def test_install_replaces_a_copy_of_another_version(data_folder, download):
    old = data_folder / "cache" / "bin" / "mediamtx"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"#!/bin/sh\necho v1.0.0\n")
    old.chmod(0o755)
    archive = tar_gz({"mediamtx": FAKE_PROGRAM})
    asked = download(archive, pinned=hashlib.sha256(archive).hexdigest())
    assert mediamtx.install().read_bytes() == FAKE_PROGRAM, "the old version was kept"
    assert len(asked) == 1


def test_install_on_windows_takes_the_exe_from_the_zip(data_folder, download, monkeypatch):
    monkeypatch.setattr(mediamtx, "PROGRAM", "mediamtx.exe")
    archive = zipped({"mediamtx.exe": b"MZ-fake", "mediamtx.yml": b"rtsp: true\n", "LICENSE": b"MIT"})
    asked = download(archive, system="Windows", machine="AMD64", pinned=hashlib.sha256(archive).hexdigest())
    program = mediamtx.install()
    assert program == data_folder / "cache" / "bin" / "mediamtx.exe", program
    assert program.read_bytes() == b"MZ-fake"
    assert asked[0].endswith(f"/v{mediamtx.VERSION}/mediamtx_v{mediamtx.VERSION}_windows_amd64.zip"), asked


def test_install_fails_with_the_reason_when_the_archive_has_no_program(data_folder, download):
    archive = tar_gz({"README": b"nothing here"})
    download(archive, pinned=hashlib.sha256(archive).hexdigest())
    with pytest.raises(RuntimeError) as failure:
        mediamtx.install()
    assert "has no file named mediamtx" in str(failure.value), f"the message must name the missing file: {failure.value}"
    assert not (data_folder / "cache" / "bin" / "mediamtx").exists()


@pytest.mark.parametrize(("system", "machine"), [("Darwin", "arm64"), ("Linux", "aarch64"), ("Windows", "ARM64")])
def test_install_on_a_machine_without_a_pinned_build_says_so_and_downloads_nothing(data_folder, download, system, machine):
    asked = download(b"", system=system, machine=machine)
    with pytest.raises(RuntimeError) as failure:
        mediamtx.install()
    assert system.lower() in str(failure.value) and machine.lower() in str(failure.value), f"the message must name the machine: {failure.value}"
    assert asked == [], f"a download was started for an unknown machine: {asked}"

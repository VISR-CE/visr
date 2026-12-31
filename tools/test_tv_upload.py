#!/usr/bin/env python3
"""The Apple TV import's upload page (port/ios/host/host_tv_upload.m), served on this Mac and driven over real sockets."""
import html
import json
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import player_text  # noqa: E402
from probe_timeouts import PROBE_RUN_SECONDS, wait_for  # noqa: E402
from probekit import cc  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
WAITING, RECEIVING, EXTRACTING, DONE, FAILED = range(5)
IMAGE = 64 << 20   # the smallest upload that is taken for a disc image
WAIT, STALL = 4, 5   # seconds; the app's are 5 and 30
WRONG = "That code doesn't match the one on the TV."


def page_texts():
    """The catalog's English for this page (code.toml, [code.tv_upload]), by name."""
    return {entry.split(".")[-1]: text for entry, text in player_text.entries().items() if entry.startswith("code.tv_upload.")}


def script_texts(page):
    """The texts the page's script shows, by name: the first object in the served script."""
    script = page.partition("<script>")[2]
    return json.JSONDecoder().raw_decode(script, script.index("{"))[0]


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    if sys.platform != "darwin" or not cc.available(apple=True):
        pytest.skip("needs Foundation and Network (macOS)")
    output = tmp_path_factory.mktemp("tv-upload") / "probe"
    cc.build(["port/ios/tests/tv_upload_probe.m", "port/ios/host/host_tv_upload.m", "port/runtime/xiso.c",
              "port/linux/src/player_text.c"], output=output,
             apple=True, includes=["port/ios/host", "port/runtime", "port/runtime/include"],
             defines=[f"HOST_TV_UPLOAD_WAIT_SECONDS={WAIT}", f"HOST_TV_UPLOAD_STALL_SECONDS={STALL}"],
             options=["-g", "-fobjc-arc", "-fblocks", "-fsanitize=address,undefined", "-framework", "Foundation",
                      "-framework", "Network"], host_stubs=True, cwd=ROOT)
    return output


class Server:
    def __init__(self, probe, folder, *language):
        self.folder = folder
        self.process = subprocess.Popen([str(probe), str(folder), *language], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=(folder / "log.txt").open("w"), text=True)
        address, port = self.process.stdout.readline().split()
        self.address, self.port = address, int(port)
        self.host = f"{address}:{port}"

    def ask(self, line):
        self.process.stdin.write(line + "\n")
        self.process.stdin.flush()
        answer = self.process.stdout.readline()
        assert answer, (self.folder / "log.txt").read_text()[-3000:]
        return answer.rstrip("\n")

    def state(self):
        return int(self.ask("status").split()[0])

    def connect(self):
        return socket.create_connection(("127.0.0.1", self.port), timeout=PROBE_RUN_SECONDS)

    def send_head(self, connection, line, **headers):
        fields = {"Host": self.host, **{name.replace("_", "-"): value for name, value in headers.items()}}
        head = "".join(f"{name}: {value}\r\n" for name, value in fields.items() if value is not None)
        connection.sendall(f"{line} HTTP/1.1\r\n{head}\r\n".encode())

    def answer(self, connection):
        data = b""
        while chunk := connection.recv(65536):
            data += chunk
        head, _, body = data.partition(b"\r\n\r\n")
        return int(head.split()[1]) if head else 0, body.decode()

    def request(self, line, body=b"", **headers):
        with self.connect() as connection:
            self.send_head(connection, line, **headers)
            if body:
                connection.sendall(body)
            return self.answer(connection)

    def upload(self, code, size=IMAGE, body=None, **headers):
        """the page's own request; without a body only the head goes, which is enough to be refused"""
        return self.request("PUT /upload", body or b"", X_Halo_Code=code, Content_Length=size, **headers)

    def close(self):
        self.process.stdin.close()
        assert self.process.wait(PROBE_RUN_SECONDS) == 0, (self.folder / "log.txt").read_text()[-3000:]


@pytest.fixture
def server(probe, tmp_path):
    server = Server(probe, tmp_path)
    yield server
    server.close()


def test_the_page_says_the_catalogs_text(server):
    """every text of the page comes from the catalog, whole, and none of the page's own marks is left in it"""
    _, page = server.request("GET /?code=" + server.ask("code"))
    catalog = page_texts()
    assert not re.findall(r"@\w+@", page)
    assert "page_title" in catalog
    script = script_texts(page)
    assert script == {name: catalog["page_" + name] for name in ("lost", "sending", "refused")}
    for name in ("title", "intro", "code", "file", "drop"):
        assert ">" + html.escape(catalog["page_" + name], quote=False) + "<" in page, name


def test_the_page_in_the_pseudo_locale(probe, tmp_path):
    """no word of the page is left in English, and each text is whole: its brackets are its ends (VISR is the name)"""
    server = Server(probe, tmp_path, "en-XA")
    try:
        status, page = server.request("GET /?code=" + server.ask("code"))
    finally:
        server.close()
    script = script_texts(page)
    assert len(script) == 3 and all(text[0] + text[-1] == "[]" for text in script.values())
    shown = re.sub(r"<(script|style)\b.*?</\1>|<[^>]*>", "\n", page, flags=re.S)
    shown = [line.strip() for line in shown.splitlines() if line.strip() not in ("", "VISR")]
    assert len(shown) >= 5 and all(line[0] + line[-1] == "[]" for line in shown), shown


def test_the_page_and_an_upload(server):
    """the player's way through: open the page (twice, on two devices), mistype the code, then send the image"""
    for _ in range(2):
        status, page = server.request("GET /?code=" + server.ask("code"))
        assert status == 200 and "Code shown on the TV" in page
    assert json.loads(server.request("GET /status")[1])["state"] == "waiting"
    code = server.ask("code")
    wrong = other_code(code)
    for _ in range(2):
        assert server.upload(wrong) == (403, WRONG)
    assert server.ask("code") == code
    image = bytes(range(256)) * (IMAGE // 256)
    assert server.upload(code, body=image) == (200, "Received.")
    assert (server.folder / "upload.iso").read_bytes() == image
    assert server.state() == EXTRACTING
    assert server.upload(code)[0] == 409
    # the import failed (not a disc image): the same page sends again with the same code
    server.ask("fail")
    assert server.upload(code, body=image)[0] == 200


def test_unknown_requests(server):
    assert server.request("GET /upload.iso")[0] == 404
    assert server.upload(server.ask("code"), size=1000)[0] == 413
    assert server.upload(None)[0] == 403


def other_code(code, step=1):
    return f"{(int(code) + step) % 1000000:06d}"


def test_wrong_codes_change_the_code(server):
    """guessing: ten wrong codes in all, from any number of devices, and the TV shows another code; the old one is
    refused, and so is any code for a moment, the right one too"""
    for _ in range(5):
        code = server.ask("code")
        for step in range(1, 10):
            assert server.upload(other_code(code, step)) == (403, WRONG)
        assert server.ask("code") == code
        status, text = server.upload("")
        assert (status, text, server.ask("code")) == (403, WRONG, code), "no code at all is not a guess"
        before = time.monotonic()
        status, text = server.upload(other_code(code, 10))
        assert status == 403 and "new code" in text
        changed = server.ask("code")
        assert changed != code and len(changed) == 6 and changed.isdigit()
        status = server.upload(changed)[0]
        if time.monotonic() - before < WAIT:
            break
        # the moment was over before the question arrived, so its answer says nothing: ask again
        time.sleep(WAIT + 0.2)
        wait_for(lambda: server.state() != RECEIVING)
    else:
        pytest.fail("no attempt was fast enough to judge")
    assert status == 429
    assert server.request("GET /")[0] == 200 and server.request("GET /status")[0] == 200
    time.sleep(WAIT + 0.2)
    assert server.upload(code) == (403, WRONG)
    assert server.upload(changed, body=bytes(IMAGE))[0] == 200


def test_codes_are_not_answered_while_an_upload_runs(server):
    """a second device cannot guess, or change the code on the TV, while the player's image arrives"""
    code = server.ask("code")
    with server.connect() as sending:
        server.send_head(sending, "PUT /upload", X_Halo_Code=code, Content_Length=IMAGE)
        sending.sendall(bytes(1 << 20))
        wait_for(lambda: server.state() == RECEIVING)
        for step in range(12):
            assert server.upload(other_code(code, step))[0] == 409
        assert server.ask("code") == code
        sending.sendall(bytes(IMAGE - (1 << 20)))
        assert server.answer(sending)[0] == 200


@pytest.mark.parametrize("code", ["", "0", "1234567", "abcdef", "\u0661\u0662\u0663\u0664\u0665\u0666", " "])
def test_codes_of_other_shapes_are_wrong(server, code):
    assert server.upload(code)[0] == 403
    assert server.upload(server.ask("code") + "0")[0] == 403


def test_only_our_own_address_is_answered(server):
    """a web page elsewhere that points its own name at the TV (DNS rebinding) sends that name as Host"""
    code = server.ask("code")
    for host in ("example.com", f"example.com:{server.port}", f"{server.address}.example.com:{server.port}", "192.0.2.1",
                 f"{server.address}:1", f"[2001:db8::1]:{server.port}", "", "[", "[::1", f"localhost.example.com:{server.port}",
                 f"{server.address}:{server.port}:1", None):
        for line in ("GET /", "GET /status", "PUT /upload"):
            status, text = server.request(line, Host=host, X_Halo_Code=code, Content_Length=IMAGE)
            assert status == 403 and "address shown on the TV" in text, host
    assert server.state() == WAITING
    name = socket.gethostname().split(".")[0]
    for host in (server.host, server.address, f"127.0.0.1:{server.port}", f"[::1]:{server.port}", f"{name}.local:{server.port}",
                 f"{name.upper()}.LOCAL:{server.port}"):
        assert server.request("GET /status", Host=host)[0] == 200, host


def slow_upload_survives(server, connection, code):
    """send a little at a time for longer than the limit; False when the server called it stopped"""
    server.send_head(connection, "PUT /upload", X_Halo_Code=code, Content_Length=IMAGE)
    end = time.monotonic() + STALL * 1.5
    try:
        while time.monotonic() < end:
            connection.sendall(bytes(1000))
            time.sleep(STALL / 10)
    except OSError:
        return False
    return server.state() == RECEIVING and server.upload(code)[0] == 409


def test_an_upload_that_stops_can_be_sent_again(server):
    """the player's phone goes away in the middle: after a while without a byte the page takes the image again"""
    code = server.ask("code")
    # slow is not stopped. This test can itself be held up for longer than the limit on a busy machine, and the server
    # is then right to give up, so one attempt of five has to survive.
    for _ in range(5):
        stalled = server.connect()
        if slow_upload_survives(server, stalled, code):
            break
        stalled.close()
        wait_for(lambda: server.state() == FAILED)
    else:
        pytest.fail("the server stopped every slow upload")
    with stalled:
        wait_for(lambda: server.state() == FAILED)
        assert "Try again" in json.loads(server.request("GET /status")[1])["message"]
        assert server.upload(code, body=bytes(IMAGE))[0] == 200
    # the first connection's end does not touch the second upload
    time.sleep(0.3)
    assert server.state() == EXTRACTING and (server.folder / "upload.iso").stat().st_size == IMAGE


def test_a_disk_without_room_is_refused(probe, tmp_path):
    """before any of the image is taken, with the room it needs and has"""
    disk, mount = tmp_path / "disk.dmg", tmp_path / "disk"
    subprocess.run(["hdiutil", "create", "-quiet", "-size", "64m", "-fs", "APFS", "-volname", "tv-upload", disk], check=True)
    subprocess.run(["hdiutil", "attach", "-quiet", "-nobrowse", "-mountpoint", mount, disk], check=True)
    try:
        server = Server(probe, mount)
        status, message = server.upload(server.ask("code"))
        assert status == 507 and re.fullmatch(r"The Apple TV needs 3\.2 GB free for this import and has 0\.[01]\.", message)
        assert not (mount / "upload.iso").exists() and server.state() == WAITING
        server.close()
    finally:
        subprocess.run(["hdiutil", "detach", "-quiet", "-force", mount], check=False)


@pytest.mark.parametrize("name", [
    "\u5730" * 83 + ".map",          # 253 bytes, a legal file name
    "\U0001f600" * 62 + "x.map",
    "Caf\u00e9 \u201cquoted\u201d.map",
], ids=["three bytes", "four bytes", "accents"])
def test_the_status_names_any_file(server, name):
    """a file name from the disc image reaches the page whole, in its own characters"""
    server.ask("import " + name)
    status, body = server.request("GET /status")
    assert status == 200
    assert json.loads(body) == {"state": "extracting", "done": 1, "total": 2, "message": "Importing " + name}


def test_a_long_message_is_whole(server):
    """an error longer than any fixed buffer, in characters of three bytes: the page's status stays valid"""
    message = "x" + "\u5730" * 400
    server.ask("say " + message)
    assert json.loads(server.request("GET /status")[1])["message"] == message


def test_host_text(tmp_path):
    """bytes that are not UTF-8, or stop inside a character, still give a string"""
    if sys.platform != "darwin" or not cc.available(apple=True):
        pytest.skip("needs Foundation (macOS)")
    cc.build(["port/ios/tests/host_text_probe.m"], output=tmp_path / "probe", apple=True, includes=["port/ios/host"],
             options=["-g", "-fobjc-arc", "-fsanitize=address,undefined", "-framework", "Foundation"], cwd=ROOT)
    subprocess.run([str(tmp_path / "probe")], check=True, timeout=PROBE_RUN_SECONDS)


@pytest.mark.parametrize("path", ["port/ios/host/host_tv_import.m", "port/ios/host/host_tv_upload.m",
                                  "port/ios/host/host_import.m", "port/macos/host_macos_import.m"])
def test_importers_read_outside_text_as_utf8(path):
    """the importers show names and errors made from a disc image: none goes through a %s in an NSString format, or
    through @(text), which is nil for bytes that are not UTF-8 (host_text.h)"""
    source = re.sub(r"/\*.*?\*/", "", (ROOT / path).read_text(), flags=re.S)
    formats = re.findall(r'(?:string|append|init)WithFormat:(@"(?:[^"\\]|\\.)*")', source)
    assert [text for text in formats if "%s" in text] == []
    assert not re.findall(r"@\((?:error|message|file|line|status\.message)\)|stringWithUTF8String:(?:error|file|message)", source)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))

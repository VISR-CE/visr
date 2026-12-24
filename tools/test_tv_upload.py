#!/usr/bin/env python3
"""The Apple TV import's upload page (port/ios/host/host_tv_upload.m), served on this Mac and driven over real sockets."""
import json
import re
import socket
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probe_timeouts import PROBE_RUN_SECONDS  # noqa: E402
from probekit import cc  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
WAITING, RECEIVING, EXTRACTING, DONE, FAILED = range(5)
IMAGE = 64 << 20   # the smallest upload that is taken for a disc image


@pytest.fixture(scope="module")
def probe(tmp_path_factory):
    if sys.platform != "darwin" or not cc.available(apple=True):
        pytest.skip("needs Foundation and Network (macOS)")
    output = tmp_path_factory.mktemp("tv-upload") / "probe"
    cc.build(["port/ios/tests/tv_upload_probe.m", "port/ios/host/host_tv_upload.m", "port/runtime/xiso.c"], output=output,
             apple=True, includes=["port/ios/host", "port/runtime", "port/runtime/include"],
             options=["-g", "-fobjc-arc", "-fblocks", "-fsanitize=address,undefined", "-framework", "Foundation",
                      "-framework", "Network"], cwd=ROOT)
    return output


class Server:
    def __init__(self, probe, folder):
        self.folder = folder
        self.process = subprocess.Popen([str(probe), str(folder)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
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


def test_the_page_and_an_upload(server):
    """the player's way through: open the page (twice, on two devices), mistype the code, then send the image"""
    for _ in range(2):
        status, page = server.request("GET /?code=" + server.ask("code"))
        assert status == 200 and "Code shown on the TV" in page
    assert json.loads(server.request("GET /status")[1])["state"] == "waiting"
    code = server.ask("code")
    wrong = f"{(int(code) + 1) % 1000000:06d}"
    for _ in range(2):
        assert server.upload(wrong) == (403, "That code doesn't match the one on the TV.")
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

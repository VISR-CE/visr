"""The Delta game list: the request layer (port/linux/src/posix_update.c's posix_https_request) against a stand-in
server on this machine, and the list's parsing and announcing (port/ios/tests/delta_probe.c, which tools/ios_test.py
also runs). Nothing here reaches the real service."""
import http.server
import json
import subprocess
import threading
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from probekit import cc
from probe_timeouts import PROBE_RUN_SECONDS

ROOT = Path(__file__).resolve().parents[1]
MBEDTLS = ROOT / "port/third_party/mbedtls"
pytestmark = pytest.mark.skipif(not cc.available(), reason="needs clang")

TEST_ENV = {"HALO_TEST_ALLOW_LOCAL_HTTP": "1"}
LIST = {"games": [{"invite": "a" * 64, "name": "Test", "map": "bloodgulch", "version": 29}]}


@pytest.fixture(scope="module")
def native(tmp_path_factory):
    """Mbed TLS built for this machine, and a directory for the programs that use it"""
    work = tmp_path_factory.mktemp("delta")
    sources = sorted((MBEDTLS / "library").glob("*.c"))
    objects = [str(work / (source.stem + ".o")) for source in sources]
    # vendored code: quiet (-w), eight at a time
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda pair: cc.build([pair[0]], output=pair[1], product="object", std="gnu11", quiet=True,
                                            includes=[MBEDTLS / "include", MBEDTLS / "library"], options=["-O1"]),
                      zip(sources, objects)))
    return work, objects


@pytest.fixture(scope="module")
def transport(native):
    """tools/delta_transport_check.c with posix_update.c and Mbed TLS"""
    work, objects = native
    program = work / "delta_transport_check"
    cc.build(["tools/delta_transport_check.c", "port/linux/src/posix_update.c", *objects], output=program,
             extra_warnings=True, relaxed=["unused-parameter"], includes=["port/linux/src", MBEDTLS / "include"],
             options=["-O1"], port_stubs=True)
    return program


@pytest.fixture(scope="module")
def signed_transport(native):
    """Exercise signed GET metadata and exact body sizes through the shared transport."""
    work, objects = native
    source = work / "signed_transport_check.c"
    source.write_text(r'''#include "posix.h"
#include <stdio.h>
#include <stdlib.h>
int main(int argc, char **argv) {
    char body[1024], error[256];
    struct posix_https_headers headers;
    int index, status = posix_https_get_signed(argv[1], argc > 2 ? argv[2] : NULL,
        body, argc > 3 ? atoi(argv[3]) : sizeof(body), 1000, &headers, error, sizeof(error));
    printf("status=%d\nerror=%s\nsignature=%s\nkey=%s\netag=%s\nretry=%s\nsize=%d\nhex=",
        status, error, headers.signature, headers.signature_key, headers.etag,
        headers.retry_after, headers.body_size);
    for (index = 0; index < headers.body_size; index++) printf("%02x", (unsigned char)body[index]);
    printf("\n");
    return 0;
}
''')
    program = work / "signed_transport_check"
    cc.build([source, "port/linux/src/posix_update.c", *objects], output=program, extra_warnings=True,
             relaxed=["unused-parameter"], includes=["port/linux/src", MBEDTLS / "include"], options=["-O1"],
             port_stubs=True)
    return program


@pytest.fixture(scope="module")
def worker(native):
    """tools/delta_worker_check.c with p2p_delta.c, delta_list.c and the request layer, p2p_delta.c compiled
    beside a platform.h that declares only what it takes from the game's"""
    work, objects = native
    shim = work / "shim"
    shim.mkdir()
    (shim / "platform.h").write_text("#include <pthread.h>\nvoid platform_log(const char *format, ...);\n"
                                     "void Sleep(unsigned long milliseconds);\nconst char *platform_save_root(void);\n")
    (shim / "p2p_delta.c").write_text((ROOT / "port/linux/src/p2p_delta.c").read_text())
    program = work / "delta_worker_check"
    cc.build(["tools/delta_worker_check.c", shim / "p2p_delta.c", "port/linux/src/delta_list.c",
              "port/linux/src/posix_update.c", "port/linux/src/delta_legacy.c", "port/linux/src/delta_legacy_runtime.c",
              "port/third_party/monocypher/monocypher.c", "port/third_party/monocypher/monocypher-ed25519.c",
              *objects], output=program, extra_warnings=True, relaxed=["unused-parameter", "missing-field-initializers"],
             includes=["port/linux/src", MBEDTLS / "include", "port/third_party/monocypher"],
             options=["-O1", "-iquote", "port/linux/include", "-pthread"], port_stubs=True)
    return program


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        self.requests = []
        super().__init__(("127.0.0.1", 0), Handler)


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *arguments):
        pass

    def respond(self, status, body, chunked=False, headers=()):
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        if chunked:
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            for start in range(0, len(data), 7):
                piece = data[start:start + 7]
                self.wfile.write(b"%x\r\n%s\r\n" % (len(piece), piece))
            self.wfile.write(b"0\r\n\r\n")
        else:
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data)
        self.close_connection = True

    def handle_request(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length).decode() if length else ""
        self.server.requests.append({"method": self.command, "path": self.path, "body": body,
                                     "agent": self.headers.get("User-Agent"),
                                     "type": self.headers.get("Content-Type")})
        if self.path.startswith("/signed"):
            self.server.signed_headers = dict(self.headers)
            headers = [("Signature", "ed25519=test"), ("Signature-Key", "fe290a97f7ab592b"),
                       ("ETag", '"test"'), ("Retry-After", "10")]
            status = 200
            if self.path == "/signed/oversized":
                headers[0] = ("Signature", "x" * 128)
            elif self.path == "/signed/encoded":
                headers.append(("Content-Encoding", "gzip"))
            elif self.path == "/signed/duplicate":
                headers.append(("Signature", "ed25519=other"))
            elif self.path == "/signed/cached":
                status = 304
            elif self.path == "/signed/limited":
                status = 429
            self.respond(status, b"ab\0cd" if status == 200 else b"",
                         chunked=self.path == "/signed/chunked", headers=headers)
        elif self.path == "/v1/games":
            self.respond(200, json.dumps(LIST))
        elif self.path == "/chunked":
            self.respond(200, json.dumps(LIST), chunked=True)
        elif self.path == "/v1/announce":
            self.respond(200, "ok 150")
        elif self.path == "/v1/withdraw":
            self.respond(200, "ok")
        elif self.path == "/refused":
            self.respond(403, "refused")
        elif self.path == "/slow":
            self.server.answer_slow.wait(PROBE_RUN_SECONDS)   # the test lets it go once the client gave up
            self.close_connection = True
        elif self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/v1/games")
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:
            self.respond(404, "404 not found")

    do_GET = do_POST = handle_request


@pytest.fixture()
def server():
    server = Server()
    server.answer_slow = threading.Event()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.answer_slow.set()
    server.shutdown()
    server.server_close()


def request(transport, server, path, *arguments):
    result = subprocess.run([str(transport), f"http://127.0.0.1:{server.server_address[1]}{path}", *arguments],
                            capture_output=True, text=True, timeout=PROBE_RUN_SECONDS, env=TEST_ENV)
    assert result.returncode == 0, result.stderr
    fields = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    return int(fields["status"]), fields.get("error", ""), fields.get("body", "")


def test_get_reads_the_list(transport, server):
    status, error, body = request(transport, server, "/v1/games")
    assert status == 200 and json.loads(body) == LIST
    assert server.requests == [{"method": "GET", "path": "/v1/games", "body": "", "agent": "VISR", "type": None}]


def test_get_reads_a_chunked_answer(transport, server):
    status, error, body = request(transport, server, "/chunked")
    assert status == 200 and json.loads(body) == LIST


def test_post_sends_the_form(transport, server):
    form = "invite=" + "a" * 64 + "&name=Fun%20%26%20games&delta=0"
    status, error, body = request(transport, server, "/v1/announce", form)
    assert (status, body) == (200, "ok 150")
    assert server.requests == [{"method": "POST", "path": "/v1/announce", "body": form, "agent": "VISR",
                                "type": "application/x-www-form-urlencoded"}]


def test_other_statuses_have_no_body(transport, server):
    assert request(transport, server, "/refused", "x=1")[::2] == (403, "")
    assert request(transport, server, "/missing")[::2] == (404, "")
    # a redirect is reported, not followed
    assert request(transport, server, "/redirect")[::2] == (302, "")
    assert [item["path"] for item in server.requests] == ["/refused", "/missing", "/redirect"]


def test_a_body_larger_than_the_buffer_fails(transport, server):
    status, error, body = request(transport, server, "/v1/games", "-", "40")
    assert status == 0 and body == ""
    # exactly the size, with the end after it, fits
    size = len(json.dumps(LIST)) + 1
    assert request(transport, server, "/v1/games", "-", str(size))[0] == 200
    assert request(transport, server, "/v1/games", "-", str(size - 1))[0] == 0


def test_a_slow_server_times_out(transport, server):
    """the server says nothing until this test is over, so only the client's own limit can end the request"""
    status, error, body = request(transport, server, "/slow", "-", "1024", "500")
    assert status == 0 and body == ""


def test_only_this_machine_may_be_plain(transport, server):
    port = server.server_address[1]
    for url in (f"http://192.0.2.1:{port}/v1/games", "http://halo.example/v1/games", "ftp://127.0.0.1/x", "nonsense"):
        result = subprocess.run([str(transport), url], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS, env=TEST_ENV)
        assert result.stdout.startswith("status=0\n"), (url, result.stdout)
    # TLS to a server that does not speak it is a failure
    status, error, body = request(transport, server, "/v1/games")
    result = subprocess.run([str(transport), f"https://127.0.0.1:{port}/v1/games", "-", "1024", "1000"],
                            capture_output=True, text=True, timeout=PROBE_RUN_SECONDS, env=TEST_ENV)
    assert result.stdout.startswith("status=0\n")
    assert [item["path"] for item in server.requests].count("/v1/games") == 1


def test_the_thread_announces_a_full_game_with_the_longest_texts(worker, server):
    """The thread's buffer holds the most the form writes: a game is not left off the list for its players' names."""
    result = subprocess.run([str(worker), "full"], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS,
                            env={**TEST_ENV, "HALO_DELTA_URL": f"http://127.0.0.1:{server.server_address[1]}/"})
    assert result.returncode == 0, result.stdout + result.stderr
    announced = [item["body"] for item in server.requests if item["path"] == "/v1/announce"]
    assert len(announced) == 1, result.stdout
    fields = urllib.parse.parse_qs(announced[0], strict_parsing=True)
    assert fields["name"] == ["#" * 32] and fields["map"] == ["#" * 32] and fields["build"] == ["#" * 63]
    assert fields["roster"] == ["|".join(["15:" + "#" * 11] * 16)]


def test_the_thread_browses_announces_and_withdraws(worker, server):
    result = subprocess.run([str(worker)], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS,
                            env={**TEST_ENV, "HALO_DELTA_URL": f"http://127.0.0.1:{server.server_address[1]}/"})
    assert result.returncode == 0, result.stdout + result.stderr
    assert "GAMES 1 Test bloodgulch 29" in result.stdout
    assert "PHASE quit" in result.stdout
    requests = [(item["method"], item["path"], item["body"]) for item in server.requests]
    invite = {letter: letter * 64 for letter in "abcd"}

    def form(letter, players):
        return (f"invite={invite[letter]}&name=Checked%20game&map=bloodgulch&engine=2&players={players}"
                "&maximum_players=16&open=1&version=29&teams=0&delta=0"
                "&platform_key=0000000000000000&arch=&build=&capabilities=00000000&roster=")

    # (the games are asked for again every 15 seconds, and when internet play comes back on)
    assert requests[0] == ("GET", "/v1/games", "")
    assert all(item[1] == "/v1/games" for item in requests if item[0] == "GET")
    assert [item for item in requests if item[0] == "POST"] == [
        ("POST", "/v1/announce", form("a", 3)),
        ("POST", "/v1/withdraw", f"invite={invite['a']}"),
        ("POST", "/v1/announce", form("b", 3)),
        ("POST", "/v1/withdraw", f"invite={invite['b']}"),
        ("POST", "/v1/announce", form("d", 4)),
        ("POST", "/v1/announce", form("c", 5)),
        ("POST", "/v1/withdraw", f"invite={invite['c']}"),
    ], result.stdout
    assert {item["agent"] for item in server.requests} == {"VISR"}


def test_plain_http_needs_the_test_hook(transport, server):
    url = f"http://127.0.0.1:{server.server_address[1]}/v1/games"
    result = subprocess.run([str(transport), url], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS, env={})
    assert result.stdout.startswith("status=0\n") and not server.requests


@pytest.mark.parametrize("defines", [[], ["HALO_IOS=1"]])
def test_the_probe_of_the_list_and_announcing(tmp_path, defines):
    program = tmp_path / "delta_probe"
    cc.build(["port/ios/tests/delta_probe.c", "port/linux/src/delta_list.c", "port/linux/src/delta_platform.c",
              "port/linux/src/delta_legacy_runtime.c"], output=program, std="gnu89", extra_warnings=True,
             relaxed=["unused-parameter"], sanitize=True, defines=defines, includes=["port/linux/src"],
             options=["-O1", "-iquote", "port/linux/include", "-pthread"], port_stubs=True)
    result = subprocess.run([str(program)], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    assert result.returncode == 0 and "delta probe ok" in result.stdout, result.stderr


def signed_request(transport, server, path, *arguments):
    result = subprocess.run([str(transport), f"http://127.0.0.1:{server.server_address[1]}{path}", *arguments],
                            capture_output=True, text=True, timeout=PROBE_RUN_SECONDS, env=TEST_ENV)
    assert result.returncode == 0, result.stderr
    return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)


@pytest.mark.parametrize("path", ["/signed", "/signed/chunked"])
def test_signed_get_returns_exact_bytes_and_headers(signed_transport, server, path):
    fields = signed_request(signed_transport, server, path, '"previous"')
    assert fields == {"status": "200", "error": "", "signature": "ed25519=test", "key": "fe290a97f7ab592b",
                      "etag": '"test"', "retry": "10", "size": "5", "hex": "6162006364"}
    assert server.signed_headers["If-None-Match"] == '"previous"'
    assert server.signed_headers["Accept-Encoding"] == "identity"


@pytest.mark.parametrize("path,status", [("/signed/cached", "304"), ("/signed/limited", "429")])
def test_signed_get_keeps_metadata_for_other_statuses(signed_transport, server, path, status):
    fields = signed_request(signed_transport, server, path)
    assert fields["status"] == status and fields["size"] == "0" and fields["hex"] == ""
    assert fields["etag"] == '"test"' and fields["retry"] == "10"


@pytest.mark.parametrize("path", ["/signed/oversized", "/signed/encoded", "/signed/duplicate"])
def test_signed_get_rejects_unusable_headers(signed_transport, server, path):
    fields = signed_request(signed_transport, server, path)
    assert fields["status"] == "0" and fields["error"] and fields["size"] == "0"


def test_signed_get_rejects_header_injection_and_large_body(signed_transport, server):
    fields = signed_request(signed_transport, server, "/signed", "bad\r\nInjected: yes")
    assert fields["status"] == "0" and not server.requests
    fields = signed_request(signed_transport, server, "/signed", "", "5")
    assert fields["status"] == "0" and fields["size"] == "0"
    assert signed_request(signed_transport, server, "/signed", "", "6")["status"] == "200"


@pytest.mark.parametrize("probe", ["delta_peer", "delta_peer_game"])
def test_delta_peer_handshake(tmp_path, probe):
    program = tmp_path / "delta-peer-probe"
    cc.build([f"port/ios/tests/{probe}_probe.c", "port/linux/src/delta_peer.c", "port/linux/src/delta_platform.c"],
             output=program, std="gnu89", extra_warnings=True, sanitize=True, includes=["port/linux/src"],
             options=["-O1", "-iquote", "port/linux/include"], port_stubs=True)
    result = subprocess.run([str(program)], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    assert result.returncode == 0 and ("delta peer game probe ok" if probe == "delta_peer_game" else "delta peer probe ok") in result.stdout, result.stderr


@pytest.mark.parametrize("defines", [[], ["HALO_IOS=1"]])
def test_signed_legacy_table(tmp_path, defines):
    program = tmp_path / "delta_legacy_probe"
    cc.build(["port/ios/tests/delta_legacy_probe.c", "port/linux/src/delta_legacy.c",
              "port/linux/src/delta_legacy_runtime.c", "port/third_party/monocypher/monocypher.c",
              "port/third_party/monocypher/monocypher-ed25519.c"], output=program, extra_warnings=True, sanitize=True,
             defines=defines, includes=["port/third_party/monocypher"],
             options=["-O1", "-pthread", "-iquote", "port/linux/include"], port_stubs=True)
    result = subprocess.run([str(program)], capture_output=True, text=True, timeout=PROBE_RUN_SECONDS)
    assert result.returncode == 0 and "delta legacy probe ok" in result.stdout, result.stdout + result.stderr

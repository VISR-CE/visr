"""A host advertises the Delta handshake tag only on network versions that accept Delta clients."""
from pathlib import Path
from probekit import source as probekit_source
import subprocess

from probekit import cc

ROOT = Path(__file__).resolve().parents[1]


def test_delta_tag_only_on_versions_that_accept_delta(tmp_path):
    include = ROOT / 'port/linux/include'
    harness = r'''
#include <assert.h>
#include "halo_network_version.h"
int main(void)
{
	/* every hostable version: tagged below 42, untagged from 42 up */
	for (unsigned version = 33; version <= 44; version++)
		assert(halo_network_version_advertises_delta_tag(version) == (version < 42));
	return 0;
}
'''
    src = tmp_path / 'probe.c'
    src.write_text(harness)
    binary = tmp_path / 'probe'
    cc.build([src], output=binary, std='gnu99', includes=[include], relaxed=['nonportable-include-path'], port_stubs=True)
    subprocess.run([str(binary)], check=True)


def test_every_delta_advertise_call_checks_the_hosted_version():
    probekit_source.assert_reaches(ROOT / 'source/networking/network_server_message_handler.c',
                                   'network_game_server_handle_message_client_broadcast_game_search',
                                   'halo_network_version_advertises_delta_tag(', depth=0)

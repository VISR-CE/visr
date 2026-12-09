"""The re-aim's work goes down exactly one queue, the configured one (`debug.turn_warp_queue`).

A second queue committing turn-warp work in the same refresh is the class of bug this guards: a hands-on test saw
judder when two queues competed. Every command buffer the re-aim makes must come from `warp_queue`
(host_turn_warp.m), and `warp_queue` is set once, either to the game's queue or to one new queue.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOST = ROOT / 'port/ios/host'
BUFFER = re.compile(r'\[\s*(\w+)\s+commandBuffer(?:WithDescriptor:[^\]]*)?\s*\]')


def _text():
    return (HOST / 'host_turn_warp.m').read_text()


def test_turn_warp_buffers_come_only_from_the_configured_queue():
    receivers = BUFFER.findall(_text())
    assert receivers, 'no command buffers found: the pattern no longer matches the source'
    for receiver in receivers:
        assert receiver == 'warp_queue', f'the re-aim makes a command buffer on {receiver}, not warp_queue'


def test_the_turn_warp_makes_at_most_one_queue():
    text = _text()
    assert len(re.findall(r'newCommandQueue', text)) == 1
    assignments = re.findall(r'\bwarp_queue\s*=\s*([^;]+);', text)
    assert sorted(assignments) == ['[layer.device newCommandQueue]', 'game_queue'], assignments


def test_the_queue_choice_is_one_branch():
    text = _text()
    choice = text[text.index('host_config_string("debug.turn_warp_queue"'):]
    choice = choice[:choice.index('screen_rate =')]
    assert re.search(r'if \(game_queue && !strcmp\(queue_choice, "game"\)\)', choice)
    assert '\t\telse\n' in choice, 'the own queue must be made only when the game queue is not chosen'


def test_other_host_sources_never_commit_on_the_warp_queue():
    for path in HOST.glob('*.m'):
        if path.name == 'host_turn_warp.m':
            continue
        assert 'warp_queue' not in BUFFER.findall(path.read_text()), path.name

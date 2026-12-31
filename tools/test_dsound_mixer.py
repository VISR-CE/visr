"""The mixer (dsound_sdl.c) rendered to a buffer: each case of dsound_mixer_probe.c passes, and each broken mixer fails."""
import pathlib
import platform
import subprocess

import pytest

from probekit import cc, source

ROOT = pathlib.Path(__file__).resolve().parents[1]
MIXER = "port/linux/src/dsound_sdl.c"

# a case, and a mixer that must fail it
BROKEN = {
    # the end of a sound goes as soon as the game's thread completes its last packet
    "tail": ("(!stream->packet_count && stream->voice.history_count == AUDIO_VOICE_LEAD)", "!stream->packet_count"),
    # a channel's next sound starts among the last one's frames
    "reuse": ("\t\tstream->cursor = 0;\n\t\tresampler_reset(stream);", "\t\tstream->cursor = 0;"),
    # a stopped sound plays on from the frames it had taken
    "stop": ("\tvoice_cut(stream);\n\tresampler_reset(stream);", "\tvoice_cut(stream);"),
    # a voice stopped among its samples goes straight to silence: a click
    "cut": ("\tvoice_cut(stream);\n\tresampler_reset(stream);", "\tresampler_reset(stream);"),
    # a voice's frames land one frame late on the bus
    "bus": ("bus_clock += frames;", "bus_clock += frames + 1;"),
    # an hour's suspension is mixed at once when the app is back
    "clock": ("> SILENT_CLOCK_MAXIMUM_LATE_MS)", "< 0)"),
    # a launch with the music off opens the device for the music first
    "open": ('\t\t\taudio_music_open = config_boolean("audio.music_enabled");\n', ""),
    # a silent render leaves the device, and the platform's audio session with it, open
    "hold": ("int hold = capture_mute;", "int hold = 0;"),
    # a device refused at launch leaves the run silent
    "refused": ("if (device_refused && audio_backend.chances() != device_chance)", "if (0)"),
    # a refused device is tried again with no reason to
    "refused blind": ("if (device_refused && audio_backend.chances() != device_chance)", "if (device_refused)"),
    # a chance that comes during a failing try is lost
    "refused chance": ("device_chance = chance;", "device_chance = audio_backend.chances();"),
    # a channel's next sound cuts off the last frames of the one before
    "dry": ("\t\tvoice_cut(stream);\n\t\tstream->cursor = 0;", "\t\tstream->cursor = 0;"),
    # a device that opens plays the end of a sound that only the clock had mixed
    "forget": ("\t\t\tcuts_forget();\n", ""),
}


def build(output, mixer=None, **options):
    if platform.system() != "Darwin":
        pytest.skip("the mixer's native probe uses xcrun and SDL3")
    if not cc.has_package("sdl3"):
        pytest.skip("the mixer's native probe needs SDL3 from pkg-config")
    sdl = cc.package("sdl3")
    cc.build([ROOT / "port/ios/tests/dsound_mixer_probe.c"], output=output, std="gnu11", apple=True, quiet=True,
             includes=[ROOT / "port/include/xdk", ROOT / "port/include", ROOT / "port/linux/src", *sdl["includes"]],
             defines=[f'MIXER_SOURCE="{mixer}"'] if mixer else [], libs=sdl["libs"], port_stubs=True,
             options=["-O1", "-g", "-fms-extensions", "-Wl,-dead_strip", "-idirafter", str(ROOT / "port/linux/include"),
                      *sdl["options"]], **options)
    return output


@pytest.mark.parametrize("sanitize", [False, True])
def test_mixer(tmp_path, sanitize):
    subprocess.run([build(tmp_path / "probe", sanitize=sanitize)], check=True)


@pytest.mark.parametrize("case", BROKEN)
def test_broken_mixer_fails(tmp_path, case):
    text, (whole, broken) = source.read(MIXER), BROKEN[case]
    assert whole in text
    mixer = tmp_path / "mixer.c"
    mixer.write_text(text.replace(whole, broken))
    result = subprocess.run([build(tmp_path / "probe", mixer), case.split()[0]], capture_output=True, text=True)
    assert result.returncode == 1, f"the {case} case missed it: {result.stdout[-400:]}"

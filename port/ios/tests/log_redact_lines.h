/* lines as each part of the app logs them (every name, address, code and path is invented), and what SEND LOG makes
   of them: NULL where the line has nothing private and must arrive unchanged. M(text) is text that was marked. */
#define M(text) HOST_LOG_PRIVATE_OPEN text HOST_LOG_PRIVATE_CLOSE

static const struct { const char *logged, *sent; } log_lines[] = {
    /* ---- marks: only the marked text goes, whatever is in it or after it */
    {"bonjour: discovering as " M("Sam's [new] iPad") ", version 44", "bonjour: discovering as [private], version 44"},
    {"bonjour: " M("Sam") " at " M("den [2]") " port 2302 [udp]", "bonjour: [private] at [private] port 2302 [udp]"},
    {"not saved: NSCocoaErrorDomain 640 " M("Sam's Disk is full") ", retry 3 of 5 in 2.0 s [queue 1]",
        "not saved: NSCocoaErrorDomain 640 [private], retry 3 of 5 in 2.0 s [queue 1]"},
    {"found " M("Sam") " from 192.0.2.7", "found [private] from [address]"},
    {"CRASH: " M("a " M("Sam") " b") " frame 9", "CRASH: [private] frame 9"},
    {"opened with [private cut off", "opened with [private]"},
    {"opened with [private Sam] at Den [x] end", "opened with [private]"}, /* a mark without its end, as an older build wrote it */
    {"open " M("two\nlines") " then", "open [private] then"},
    {"open [private cut\nnext " M("Sam") " line", "open [private]\nnext [private] line"},
    /* a name that holds the end mark, or both */
    {"found " M("Sam" HOST_LOG_PRIVATE_CLOSE " Smith") " again", "found [private] again"},
    {"found " M("Sam" HOST_LOG_PRIVATE_CLOSE " Smith") " at " M("den") " again", "found [private] at [private] again"},
    {"found " M("Sam [private ") " again", "found [private]"},

    /* ---- addresses */
    {"from 192.0.2.7:2302, 198.51.100.7", "from [address]:2302, [address]"},
    {"Internet play: this machine's public address is 203.0.113.44:50123 (from stun.l.google.com)",
        "Internet play: this machine's public address is [address]:50123 (from stun.l.google.com)"},
    {"sending to the host's local address 192.168.1.5:2302 was refused", "sending to the host's local address [address]:2302 was refused"},
    {"socket ip_192.168.1.5 closed", "socket ip_[address] closed"},
    {"peer v10.0.0.7 up", "peer v[address] up"},
    {"at \xc3\xa9" "192.0.2.7\xc3\xa9 up", "at \xc3\xa9[address]\xc3\xa9 up"},
    {"peer=192.0.2.7/24.", "peer=[address]/24."},
    {"build 192.0.2.7:2302 answered", "build [address]:2302 answered"},
    {"version 192.168.1.5", "version [address]"},
    {"route fe80::1c2b:3d4e:5f60%en0 up", "route [address] up"},
    {"addr_2001:db8::7 up", "addr_[address] up"},
    {"mapped ::ffff:192.0.2.7 up", "mapped [address] up"},
    {"peer:fe80::1c2b up", "peer:[address] up"},
    {"peer:::1 up", "peer:[address] up"},
    {"listening on 127.0.0.1 and 0.0.0.0", NULL},
    {"joined 239.255.0.9, sent to 255.255.255.255", NULL},

    /* ---- hardware addresses */
    {"radio a0:b1:c2:d3:e4:f5 up", "radio [address] up"},
    {"adapter:a4:83:e7:12:34:56 up", "adapter:[address] up"},
    {"ports=[BluetoothA2DP:A0-B1-C2-D3-E4-F5:output]", "ports=[BluetoothA2DP:[address]:output]"},
    {"uid_a0-b1-c2-d3-e4-f5-tacl up", "uid_[address]-tacl up"},
    {"recording 2026-12-31-10-15-22 kept", NULL},
    {"at:12:34:56 std::add(x) ab:12:34 up", NULL},

    /* ---- host names */
    {"resolved sams-ipad.local ok", "resolved [host] ok"},
    {"resolved SAMS-IPAD.LOCAL. ok", "resolved [host]. ok"},
    {"resolved sams-ipad.lan:2302 ok", "resolved [host]:2302 ok"},
    {"resolved den.home.arpa, den.tail1234.ts.net", "resolved [host], [host]"},
    {"reached the signalling broker mqtt.sam-smith.net:8884 (MQTT accepted)", "reached the signalling broker [host]:8884 (MQTT accepted)"},
    {"resolved den.sam-smith.me in 40 ms", "resolved [host] in 40 ms"},
    {"trying sams-box.dev:2302, then com.sam-smith.me:2302", "trying [host]:2302, then [host]:2302"},
    {"server box.example.us, host: den.example.tv", "server [host], host: [host]"},
    {"server uses feeds.visr.gg:443, host halo.milenko.org", NULL},
    {"os 203.0.113.9, driver 198.51.100.7, build 192.0.2.7", "os [address], driver [address], build [address]"},
    {"peer 2001:db8:1:2:3:4:5:6up", "peer [address]"},
    {"peer 2001:db8:1:2:3:4:192.0.2.7 up", "peer [address] up"},
    {"peer 2001:db8::1:7zone up", "peer [address] up"},
    /* the text ends with the link */
    {"see https://visr.gg", NULL},
    {"reached the signalling broker broker.hivemq.com:8884 (MQTT accepted)", NULL},
    {"bonjour: browsing _halo._udp.local.", NULL},
    {"app org.steverice.visr, group com.apple.GameController", NULL},
    {"file.c:605 main.m debug.internal_scale display.frame_rate: 60", NULL},

    /* ---- links */
    {"link halo:join?code=ABCD next", "link [link] next"},
    {"link HALO://join/0123abcd next", "link [link] next"},
    {"link xhalo:abc next", "link x[link] next"},
    {"opened 'visr://join/ABCD' now", "opened '[link]' now"},
    {"shared https://visr.gg/join/ABCD.", "shared [link]."},
    {"shared https://visr.gg/?join=0123abcd now", "shared [link] now"},
    {"shared visr.gg/join/ABCD-EFGH now", "shared visr.gg/join/[code] now"},
    {"feed http://sam:pw@visr.gg/x failed", "feed [link] failed"},
    {"download http://203.0.113.9:8080/maps/x.zip failed", "download [link] failed"},
    {"download https://visr.gg.sam-smith.net/x failed", "download [link] failed"},
    {"feed https://github.com/samsmith/maps failed", "feed [link] failed"},
    {"feed https://github.com/VISR-CE/visr/blob/main/LICENSE ok", NULL},
    {"data-packs: shaders feed answered HTTP 404 for https://feeds.visr.gg/stable/shaders.json; keeping the current snapshot", NULL},
    {"halo: 3 maps, halo-linux: gpu 3.1 ms", NULL},

    /* ---- codes */
    {"join code ABCD-EFGH (Join Game > Direct Link > ENTER CODE)", "join code [code] (Join Game > Direct Link > ENTER CODE)"},
    {"typed ABCD-2345, waiting", "typed [code], waiting"},
    {"join code ABCDEFGH", "join code [code]"},
    {"join code: abcd2345", "join code: [code]"},
    {"password=hunter2 token: Zm9vYmFy passcode 'x1y2'", "password=[code] token: [code] passcode '[code]'"},
    {"exit code 11, HTTP code 404, error code -1009, code 20261231", NULL},
    {"the code accepted, the password required, code BAD_REQUEST", NULL},
    {"object 6F9619FF-8B86-D011-B42D-00C04FC964FF", NULL},

    /* ---- mail */
    {"account sam.smith+games@example.com signed out", "account [email] signed out"},
    {"account sam@den.local signed out", "account [email] signed out"},
    {"art icon@2x.png at 1920x1080@60.0 visr@44ecfa7", NULL},

    /* ---- paths */
    {"/Users/sam/Library/x.log:12", "/Users/[name]/Library/x.log:12"},
    {"'/Users/sa\"m/x' is gone", "'/Users/[name]/x' is gone"},
    {"\"/Users/sam\" is gone", "\"/Users/[name]\" is gone"},
    {"at /home/sam/x", "at /home/[name]/x"},
    {"at C:\\Users\\Sam Smith\\x", "at C:\\Users\\[name]\\x"},
    {"player_profiles/Sam/blam.sav", "player_profiles/[name]/blam.sav"},
    {"at '/Volumes/Sam's Disk/x.iso' ok", "at '/Volumes/[name]/x.iso' ok"},
    {"at '/Volumes/Disk' ok", "at '/Volumes/[name]' ok"},
    {"no room on /Volumes/James' Disk", "no room on /Volumes/[name]"},
    {"can't open 'x' on /Volumes/James' Disk/x.iso now", "can't open 'x' on /Volumes/[name]/x.iso now"},
    {"at '/Volumes/James' Disk' ok", "at '/Volumes/[name]' ok"},
    {"disc /private/var/mobile/Documents/Sam's Halo.iso opened", "disc /private/var/mobile/Documents/[name].iso opened"},
    {"map /var/mobile/Documents/Ren\xc3\xa9.map opened", "map /var/mobile/Documents/[name].map opened"},
    {"map /var/Mobile Documents/iCloud~x/Documents/Sam's Maps/x.map ok", "map /var/Mobile Documents/iCloud~x/Documents/[name]/x.map ok"},
    {"at /private/var/mobile/x, /private/var/mobile/Library/Application Support/VISR/b.log is 3 MB", NULL},
    {"levels\\a10\\a10 maps/bloodgulch.map", NULL},

    /* ---- device names */
    {"audio route: Sam's AirPods Pro", "audio route: [device] Pro"},
    {"with Sam\xe2\x80\x99s iPad joined", "with [device] joined"},
    {"with James' old MacBook joined", "with [device] joined"},
    {"with Sams-iPad joined", "with [device] joined"},
    {"the player's iPad, this device's Mac build, Designed-for-iPad", NULL},

    /* ---- useful lines with nothing private in them */
    {"", NULL},
    {"build 20261208.23213 version 0.6.25", NULL},
    {"version 1.2.3.4", NULL},
    {"build 0.6.25.1, driver version: 10.1.2.3, v1.2.3.4, macOS 27.0.1", NULL},
    {"GameController 13.0.6.1.4 loaded", NULL},
    {"2026-12-28 23:59:59 at 02:41:07 frame 16.67 ms", NULL},
    {"a locale, ratio 4:3, Foo::bar", NULL},
    {"Metal on Apple A19 Pro GPU (AGXG18PFamilyDevice)", NULL},
    {"compile ledger: event level=c10 phase=play kind=render-pipeline class=game-pipeline ms=9.9 frame=9", NULL},
    {"Upscale fff9c9c9d9: complete, damage 9.9 in 9.9s", NULL},
    {"DRS: last minute: 1080 lines 98.2%, 900 lines 1.8%", NULL},
    {"memory: footprint 912 MB, limit 3072 MB, 41% free", NULL},
    {"audio device timing: io_buffer=5.33 ms rate=48000 Hz channels=2 ports=[Speaker]", NULL},
    {"external display: scene accessory not available (2 screens, route Speaker:Speaker:Speaker)", NULL},
    {"CRASH: frame 9: 0x0000000104a3c1f8 VISR + 1229304 (0x104910000)", NULL},
    {"gamepad 1: " M("Sam's Controller") " (type 9, 0:3)", "gamepad 1: [private] (type 9, 0:3)"},
    {"config.toml line 12: [display] is defined again", NULL},
    {"network: version 44 host, 16 players, 30 ticks, tick 0x1f3a", NULL},
    {"cloud saves: savegame.bin pushed, 3 records, CKErrorDomain 11", NULL},
    {"benchmark: report 20261231-101502, 3 runs, 59.9 fps, 0.4% late", NULL},
    {"map hash 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef", NULL},
};
#undef M

# tomlc17

A TOML v1.1 parser in C99, by CK Tan, MIT licensed (see `LICENSE`).

Upstream: https://github.com/cktan/tomlc17, release `R261116`
(commit bfc5b9cd953daa07d095dc7e893954b2115ee8e0). `tomlc17.c` and
`tomlc17.h` are copied unchanged from its `src/` directory.

The native ports read their settings file, `config.toml`, with it
(`port/linux/src/port_config.c`); it builds into the Linux, Windows and
Android platform layers and the Android host.

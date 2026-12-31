# Signed data updates

VISR keeps bundled device profiles, shader lists, and benchmark data. Signed updates are checked in the background. The launch menu keeps Play available while profiles and benchmark recordings are verified and downloaded. Benchmark stays visible with a progress indicator until its profile and recordings are ready; a failed check displays a short reason and retries when the network changes or the menu reappears. Valid cached data can make Benchmark available during a refresh. The menu freezes its selected data when starting Play or Benchmark, so later downloads apply on the next launch. Shader downloads do not gate either choice. Downloads cannot change a running session. An interrupted first launch quarantines its trial snapshot; the next launch uses the previous healthy generation or bundled data. A completed menu or world frame marks a trial healthy. Loading frames do not.

Device and simulator builds use the project's pinned Ed25519 public key and the `tester` channel with `--tester`, or `stable` otherwise. Mac runner builds download nothing unless a key or feed is explicitly named. Disable updates with `--data-packs off`.

```sh
python3 tools/ios_build.py --unsigned --tester \
  --data-pack-public-key PUBLIC_KEY_HEX \
  --profile-feed-url https://example.com/packs/tester/profiles \
  --recording-feed-url https://example.com/packs/tester/recordings.json \
  --shader-feed-url https://example.com/packs/tester/shaders.json
```

Every envelope uses schema 1. Its signed manifest binds the kind, channel, sequence, compatibility identifier, engine range, payload hash, and notes. The payload contains named base64 files. The app rejects redirects, malformed or duplicate JSON keys, invalid signatures, unexpected names, incompatible manifests, repeated sequences, and oversized downloads. Each kind and device compatibility key has separate cached state. Feed failures leave the current data in place and appear in `ios-runtime.log`.

## Device profile shards

`--profile-feed-url` names an HTTPS directory. The app requests only its own `<platform>/<model>/<chip-key>.json`, without downloading a global catalog or profile pack. For example:

```text
ios/iPhone18,1/_.json
mac/Mac14,5/Apple-M2-Max.json
```

Platforms are `ios`, `tvos`, `visionos`, and `mac`. Model identifiers preserve their case and contain only bounded ASCII letters, digits, commas, periods, and hyphens. A Mac key includes its Apple M-series chip and optional Pro, Max, or Ultra tier; spaces become hyphens. Other platforms use `_`. Invalid hardware identification and unavailable shards retain bundled profiles.

A shard's signed kind is `profiles`; its compatibility is `device-profiles-N:PLATFORM/MODEL/CHIP-KEY`, where `N` is the app's profile feed generation. The publisher and app construct and validate keys through the same native code. A shard for a different device or generation cannot activate in this device's cache.

Create one envelope from the repository profile sources:

```sh
python3 tools/data_pack.py --kind profiles --channel tester \
  --sequence 1 --compatibility device-profiles-5:ios/iPhone18,1/_ \
  --input profiles --signing-key /private/path/signing-seed \
  --output iphone-profile.json
```

Serve that envelope under `device-profiles-5/ios/iPhone18,1/_.json`. Each shard contains the target platform's class partitions, selected model, only the hardware catalog records and source profiles needed for conservative inheritance, and the profile set's revision. Runtime memory, GPU, pixel, and refresh checks still decide whether an inherited profile is suitable. User overrides keep their existing precedence. Debug profile selection uses the bundled profile set.

An optional `capacity.toml` reserves schema 1 with optional `validated_maximum_players` from 2 through 128 and an `evidence` string of at most 2048 bytes. A supplied maximum requires evidence. Omit unknown capacity. This metadata does not change profile matching or display a warning.

### Profile feed generations

A downloaded shard replaces all of the app's bundled profiles for that launch, and each app's validator refuses a whole shard that contains a key, range, choice or file it does not know. Apps that validate differently therefore read separate directories:

| Generation | Directory | Apps |
| --- | --- | --- |
| `device-profiles-1` | `profiles/` | 0.2.2 to 0.5.1 (retired) |
| `device-profiles-2` | `device-profiles-2/` | 0.6.0 to 0.6.3 (retired) |
| `device-profiles-3` | `device-profiles-3/` | 0.6.4 to 0.6.7 (retired) |
| `device-profiles-4` | `device-profiles-4/` | 0.6.8 to 0.6.21 |
| `device-profiles-5` | `device-profiles-5/` | builds of `main` |
| `device-profiles-6` | `device-profiles-6/` | 0.6.22 and later 0.6 releases |

The `device-profiles-2/` shards are withdrawn: 0.6.0 to 0.6.3 quarantine a newly published sequence (two data-pack stores share one cache root, and the launch menu reads the other store's first trial as a crashed launch), then report the profile server unreachable. Without a shard the server answers 404 and those apps benchmark with their bundled profiles. `RETIRED_PROFILE_DIRECTORIES` in `tools/pages_asset_overlay.py` keeps the live shards off the site. Generations 1 and 3 served only builds before 0.6.12, and every TestFlight build before 0.6.12 has expired: their directories are in `RETIRED_PROFILE_DIRECTORIES` too, `tools/profile_pr.py` no longer signs generation 3 (`published_generations()` leaves out every generation whose directory is retired), and `tools/feeds_store.py publish` refuses a visr-feeds tree that still carries a retired file. The recording catalogs of the guests of 0.6.0 to 0.6.11 are in `RETIRED_FEEDS`. The bucket keeps serving what it already holds, since the publisher never deletes. Publish profile updates again only for a client with the fix, at a sequence above 1793231748.

The generation is `HOST_PROFILE_FEED_GENERATION` in `port/ios/host/host_profile.h`, and `PROFILE_FEED_GENERATION` in `tools/data_pack.py`. Bump it, and give the new generation its own directory, whenever an app would accept a shard that an earlier app of the same generation refuses: a profile key added or removed, a range or choice changed, a new heading, catalog field or file. `tools/test_profile_feed.py` fails when `port/linux/src/port_profile_keys.h` changes without a bump. Bump it also when a release needs profile updates of its own, separate from earlier releases. A device that has no shard in its generation's directory uses its bundled profiles; it never falls back to an older generation.

Before signing a device shard, `tools/data_pack.py` builds the profile validator of every release tag that reads the shard's generation and refuses the shard if any of them would. `SIGNABLE_PROFILE_GENERATIONS` in `tools/data_pack.py` lists the generations it signs at all: 4 and 5. The retired generations 1, 2 and 3 are never signed again; their last published shards are in the `VISR-CE/visr-feeds` commit `tools/visr-feeds-retired.pin` names, which probes of what upgraded devices may still hold in their caches read. To update another generation, sign from its release tag's sources. `device-profiles-4` is the exception: `tools/profile_pr.py` signs it and `device-profiles-5` together from one source, each without the keys its released validators refuse (`GENERATIONS`). `device-profiles-6` is recorded there too and joins them once `SIGNABLE_PROFILE_GENERATIONS` in `tools/data_pack.py` opens it; `published_generations()` names the generations signed. `tools/profile_pr.py --sign-all SEQUENCE --signing-key SEED --worktree WORKTREE` signs every published target in every published generation at one sequence and updates the worktree's receipt, committing nothing.

### Profile revisions

`profiles/hardware/revision.toml` holds the profile set's revision and the SHA-256 of the sources it was stamped from: every `profiles/*.toml` except `TEMPLATE.toml`, and `hardware/catalog.toml`. After changing any of them, run:

```sh
python3 tools/profile_revision.py --bump
```

`python3 tools/profile_revision.py` checks that the file matches the sources; `tools/ios_test.py`, release validation and the publisher run the check. Two branches that both bump edit the same lines, so merging them conflicts until the revision is bumped again; each revision on `main` names one set of sources. Releases and shards come from `main`, so their revisions are comparable.

The app bundles the file and the publisher copies it into every generation-2 shard. The app uses a shard only when its revision is higher than the bundled one, or equal with the same source hash; otherwise it uses its bundled profiles. This applies to a downloaded shard and to one already cached, so an app update with newer profiles is never masked by a shard signed before them. A served shard older than the bundled profiles counts as published for the launch menu, as an absent shard does, and the benchmark uses the bundled profiles. Such a shard is downloaded again at each check until a newer one is published. A bundle without a valid revision uses no downloaded profiles.

To roll a profile back, revert it on `main`, bump the revision and sign again: an app that took a newer revision refuses a lower one, and publishing to the feeds refuses to replace a shard with one of a lower revision.

## Additive shader lists

A shader feed uses kind `shaders` and a compatibility equal to the shader record format of the builds that read it, independently of the replay guest hash: `shader-lists-3` from 0.7.0, `shader-lists-2` for every release before it. A build reads feeds of its own format alone, and each format's feed has its own file beside the others: `shaders.json` for `shader-lists-2`, the URL every release before 0.7.0 was built with, and `FORMAT.json` (`shader-lists-3.json`) for each later format. A build is still given the `shaders.json` URL (`--shader-feed-url`, a release policy's `shader_feed_url`) and derives its own format's URL from it in one place, `host_shader_feed_url`; `shader_feed_url` in `tools/data_pack.py` is the same rule for the tools, and a test holds the two together. The compressed maps in `shader-maps/` are shared by every format. The source and bundled map-specific `.txt` lists stay plain text. The publisher emits a small signed index and compressed per-map downloads, with complete vertex and pixel dependencies for every pipeline in that map. Prepare additions from correctly attributed captures; do not assign mixed UI or multiplayer pipelines to another map.

```sh
python3 tools/data_pack.py --kind shaders --channel tester \
  --sequence 1 --compatibility shader-lists-3 \
  --input /private/path/validated-shader-additions \
  --signing-key /private/path/signing-seed --output shader-lists-3.json
```

The native validator checks descriptor shapes and ranges, 252-byte pixel keys and their FNV-1a hashes, vertex variants and packed masks, attribute formats, four-bit border masks, legacy alpha defaults, and map-local pipeline dependencies. Conflicting shader definitions are rejected. Each snapshot allows at most 32 maps, 4 MiB per decoded file, 16 MiB total decoded files, and a 64 KiB index envelope. Compressed downloads allow at most 4 MiB per map and 16 MiB total. Each map permits at most 8192 descriptors. The bundled and downloaded union permits at most 16384 descriptors per map.

Apps released with the previous 8 MiB aggregate limit reject larger snapshots and keep their bundled shader lists.

The index retains the signed envelope's manifest, signature, and payload fields. Its payload is `{"files":{"a10.txt":"RAW_SHA256:RAW_BYTES:COMPRESSED_SHA256:COMPRESSED_BYTES"}}`. Hashes use lowercase SHA-256 and sizes use positive decimal integers without leading zeros. A map downloads from `shader-maps/COMPRESSED_SHA256.zlib` alongside the feed. The zlib stream must end exactly at its declared raw length, without trailing bytes. The signed index authenticates both representations. Asset URLs cannot select another host or directory.

The publisher writes compressed assets before atomically replacing its local index and leaves existing asset files in that output directory. Generate each publication in a fresh staging directory and include exactly the indexed assets and updated publication receipt in the same `VISR-CE/visr-feeds` commit. While an upload is in progress, a client using a previous index may briefly receive a missing-asset response. That failure keeps the healthy snapshot and retries the current feed on the next check. Local publisher write ordering does not guarantee asset retention across deployments. Unchanged maps keep the same content address. Clients recheck retained raw files against the index and download only missing or changed maps. Corrupt retained files are downloaded again. All downloads run in the existing background update check; map loading and frame rendering do not fetch data. Partial downloads never activate. A complete set must pass the same native dependency validator before it becomes a pending snapshot for the next launch.

Offline publication tools can still validate `shader-lists-1` envelopes. Releases before 0.7.0 require a `shader-lists-2` feed at the existing shader URL.

The same input folder serves both formats. With `--compatibility shader-lists-2` the publisher writes each map as those builds read it: `ROLES` is dropped from every pipeline line and the records are sorted and deduplicated again (`shader-record feed`), so pipelines that differed only in `ROLES` become one line. A map without a `ROLES` field is published with the same bytes in both formats. The publisher refuses an `--output` whose file name is not the format's (`shaders.json` for `shader-lists-2`), the site overlay refuses a feed whose signed format differs from its file name, and release validation fetches and pins the feed of the release's own format.

### Shader records

One definition of a record serves the recorder's tools, the app's admission, the upload writer and the list tools: `port/runtime/shader_record.h`. A record is `vs HASH VARIANT MASK`, `ps HASH KEY` or `pipeline VERTEX.VARIANT.MASK PIXEL ...`. A pipeline line has 11, 13 or 14 fields, counting the keyword: the 11-field form predates the alpha factors, and the fourteenth field is `ROLES`. The pixel shader key is `struct nv2a_pixel_shader_key` (`port/linux/src/xgpu.h`); the table below is generated from the header's field table by `shader-record fields --markdown`, and a test fails when it differs. The struct has fixed-width members and static assertions against the table, so a field added to one and not the other does not compile.

<!-- shader-record fields -->
| Bytes | Field | Source | Legal values |
|---|---|---|---|
| 0-227 | `combiner_state[57]` | D3DRS_PS* render states; constants zeroed, stages past the combiner count zeroed | not checked by the app; tools: count word at most 8, canonical form |
| 228-231 | `texture_modes` | D3DRS_PSTEXTUREMODES: four 5-bit modes | not checked by the app; tools: each mode at most 18 |
| 232-235 | `sampler_type[4]` | the bound texture's kind per stage: 0 none ... 5 _xgpu_sampler_2d_content (a dynamic-resolution pooled target) | 0-5 |
| 236-239 | `alpha_kill[4]` | D3DTSS_ALPHAKILL per stage | 0-1 |
| 240-243 | `color_sign[4]` | D3DTSS_COLORSIGN's channel bits per stage | 0-15 |
| 244-247 | `alpha_test_function` | D3DRS_ALPHAFUNC when the alpha test is on, else 0 | 0, or 0x200-0x207 |
| 248 | `fog_enable` | D3DRS_FOGENABLE | 0-1 |
| 249 | `fog_table_mode` | D3DRS_FOGTABLEMODE | 0-3 |
| 250 | `count_samples` | a visibility test with a shader counter | 0-1 |
| 251 | `coverage_alpha` | high-resolution HUD meter flags | 0-3 |
| 252 | `alpha_test_samples` | a multisampled target's alpha test | extended keys only; the app takes base keys, tools reduce them |
| 253 | `soft_depth` | a soft-edged particle sprite's mode | extended keys only; the app takes base keys, tools reduce them |
| 254 | `lighting_highlight` | display.point_light_highlight's preset | extended keys only; the app takes base keys, tools reduce them |
| 255 | `lighting_point_lights` | display.point_light_limit's extra lights | extended keys only; the app takes base keys, tools reduce them |
| 256-263 | `lighting_program[2]` | the lit vertex program's hash, low word first; 0 unlit | extended keys only; the app takes base keys, tools reduce them |
| 264-267 | `traced_shadow` | a traced object shadow's apply draw; never recorded | extended keys only; the app takes base keys, tools reduce them |
| 268-271 | `light_visibility` | what blocks a dynamic light's draw: 1 traced, 2 shadow map; never recorded | extended keys only; the app takes base keys, tools reduce them |
| 272-275 | `hdr` | HDR light sources' flags (xgpu.h XGPU_HDR_*); never recorded: the warm-up derives them | extended keys only; the app takes base keys, tools reduce them |

A pipeline line's fields after its two shader names:

| Field | Source | Legal values |
|---|---|---|
| `blend` | blending on | 0-1 |
| `source` | the color source factor (GPU_BLEND_*) | 0-14 |
| `destination` | the color destination factor | 0-14 |
| `operation` | the blend operation (GPU_BLEND_OP_*) | 0-4 |
| `write_mask` | the color channels written | 0-15 |
| `exact_borders` | the borders drawn exactly | 0-15 |
| `depth` | depth testing on | 0-1 |
| `attribute_kinds[16]` | the vertex attribute format per stream (GPU_ATTRIBUTE_*), 32 hex digits | 0-19 |
| `alpha_source` | the alpha source factor (absent in the 11-field form, where it equals the matching color field) | 0-14 |
| `alpha_destination` | the alpha destination factor (absent in the 11-field form, where it equals the matching color field) | 0-14 |
| `roles` | what the pipeline's draw was for, the bits below (the 14-field form; absent when 0, and a build of `shader-lists-2` refuses a line that has it) | 0-8191 |

The bits of `roles`:

| Bits | Name | Meaning | Legal values |
|---|---|---|---|
| 0-1 | `SHADER_RECORD_ROLE_TARGET` | the target's kind: 0 not known, 1 a plain BGRA8 target, 2 the scene's color (the back buffer in any layer, or the scene's copy); 3 is refused | 0-2 |
| 2 | `SHADER_RECORD_ROLE_HUD` | a HUD or UI draw | 0-1 |
| 3 | `SHADER_RECORD_ROLE_DYNAMIC_LIGHT` | a dynamic light's draw | 0-1 |
| 4 | `SHADER_RECORD_ROLE_OBJECT_SHADOW` | an object shadow's apply draw, traced or not | 0-1 |
| 5 | `SHADER_RECORD_ROLE_HDR` | a draw between the level's fog boundary and the HUD (the HDR phase), recorded whether HDR is on or not | 0-1 |
| 6 | `SHADER_RECORD_ROLE_SCREEN_EFFECT_FIRST` | the first pass of a HUD screen effect whose passes keep the scene's range (no light enhancement) | 0-1 |
| 7 | `SHADER_RECORD_ROLE_SCREEN_EFFECT_LAST` | the last pass of a HUD screen effect whose passes keep the scene's range (no light enhancement) | 0-1 |
| 8 | `SHADER_RECORD_ROLE_LIGHTMAP_SELF_ILLUMINATION` | the environment lightmap pass with self-illumination | 0-1 |
| 9-12 | `SHADER_RECORD_ROLE_SAMPLES_SCENE` | stages 0-3 sample the scene's own targets, one bit per stage from stage 0 | 0-15 |
<!-- /shader-record fields -->

`ROLES` says what the draw that made a pipeline was for. It is a decimal number, new in `shader-lists-3`, and its bits keep their meanings for as long as the format keeps its name. A line without the field reads as `ROLES` 0, and a record whose `ROLES` is 0 is written without it, so every `shader-lists-2` line is the same line in `shader-lists-3`. Two pipelines that differ only in `ROLES` are two records, because one pipeline can be drawn in two roles; sorting and deduplication keep both.

Bytes 252 and up exist only in extended keys (a multisampled alpha test, a soft particle, per-pixel lighting). The app admits base keys, 252 bytes, alone; the warm-up derives every extended shader from its base record.

Three levels of rule apply to a record:

- **parse**: the text is well formed.
- **admit**: exactly the rules the app has always enforced (the key's byte ranges, the hash, variant and mask, the pipeline's ranges). The app and `shader-pack-probe` call this and nothing else. A rule moves into `admit` only by a deliberate, reviewed change with the released-build gate green.
- **lint**: further rules tools apply before a record enters the bundled lists (canonical form, at most eight combiner stages, texture modes in range). Never linked into admission.

A file is **closed** when every pipeline's vertex and pixel records are in the same file. Bundled lists, feed files and upload batches are closed, and the app admits only closed files, each one on its own. A file a device recorded is a **delta**: it holds what the device compiled outside the warm-up, and the pipelines it names often depend on shaders the device had already warmed from a list. `shader-record close` turns a delta into a closed file.

`shader-record` (`port/ios/tests/shader_record_tool.c`; run it as `python3 tools/shader_record.py COMMAND`, which builds it when its sources change) has these commands. Folders hold `MAP.txt` files.

| Command | What it does |
|---|---|
| `check [--lint] FOLDER [BASE]` | the app's admission of FOLDER merged onto BASE, listing every problem as `MAP.txt:LINE: FIELD=VALUE, allowed MIN-MAX` or `missing dependency ...`; `--lint` adds the tool-side rules |
| `explain FILE\|LINE [HASH]` | decodes each record field by field with the table's names |
| `close --out FOLDER [--report FILE] [--base FOLDER]... [--also FOLDER]... DELTA...` | closes each map of the delta files; see below |
| `canonical --out FOLDER FOLDER` | rewrites every list in canonical form and order |
| `merge --out FOLDER LISTS FOLDER...` | the union of LISTS and the folders, closed and checked; writes nothing unless every map passes |
| `feed --format FORMAT --out FOLDER FOLDER` | writes each map as a feed of FORMAT holds it: for `shader-lists-2`, `ROLES` dropped from every pipeline, then sorted and deduplicated; a map the format leaves unchanged is copied byte for byte |
| `feed-url URL [FORMAT]` | the URL of the feed a build of FORMAT (this source's by default) reads, from the shader feed URL a build is given |
| `fields [--markdown]` | the field table |

`tools/shader_lists.py merge` and `canonicalize` call `merge` and `canonical`, and change `port/shader-lists` only when the tool exits 0.

`close` keeps nothing it cannot prove. A lit pixel key (264 bytes) or a vertex variant of 2 or 3 is reduced to its unlit base, the form the warm-up derives from. A pipeline's missing vertex record is synthesized from the pipeline's own vertex key, which holds the whole line. A missing pixel record is looked up by its hash, as the pipeline wrote it or canonicalized, in this order: the other delta files, then the `--also` folders (the report's dependency candidates, only ever a lookup source), then each `--base` (the bundled lists at the report's release and the feed snapshot then current); within each, the same map first and then every other map, since the pixel shader cache is process-wide. A pipeline whose pixel shader is found nowhere is left out and listed in the report JSON with its hash and source; nothing is guessed.

#### Shader feed gate

`tools/data_pack.py` refuses to publish a shader snapshot unless the app of every release that reads its format admits it: for `shader-lists-2`, every release from `SHADER_FEED_FLOOR_TAG` on that reads it. It builds each tag's own `shader_pack_probe.c` and `host_shader_pack.c` and runs the snapshot with that tag's bundled lists as the base, as the app does, and names the release that refuses. The floor is `visr-v0.6.15`: builds 0.6.12 to 0.6.14 bound the sampler type at 4 and refuse a whole snapshot that holds a type-5 record (a dynamic-resolution pooled target), keeping their bundled lists instead. Lowering the floor needs a reason in this section.

Which format a release reads is asked of the release: `release_shader_format` reads `SHADER_RECORD_FORMAT` from the tag's own `port/runtime/shader_record.h` (`HOST_SHADER_PACK_COMPATIBILITY` in the releases from before that header). A release that reads `shader-lists-2` refuses a pipeline line of 14 fields, and a whole snapshot with it, so its feed is written without `ROLES` and checked against those releases alone; a `shader-lists-3` snapshot is checked against the releases that read `shader-lists-3`, which is none until one is tagged. A release cut from an older line after the format changed is checked against the format it reads, whatever its number.

At launch the host freezes a canonical, deduplicated union of bundled records and downloaded additions. Bundled lists always remain. Existing local shader captures are appended by the game as before. Invalid or missing additions fall back to bundled lists.

## Recording catalogs

Recording snapshots contain `benchmark-catalog.json` and complete `.input`, `.actions`, `.seeds`, and `.route` sets, with optional `.checks`. The catalog supplies case order, map, measurement window, replay references, and multiplayer parameters. Use the exact compatibility identifier in the destination app's report, `data_updates.recordings.compatibility`. The app reads `benchmark-catalog-2:GUEST_SHA256` from 0.7.0 on; 0.6.x apps read `benchmark-catalog-1:GUEST_SHA256` feeds, which stay published for them.

```sh
python3 tools/data_pack.py --kind recordings --channel tester \
  --sequence 1 --compatibility benchmark-catalog-2:GUEST_SHA256 \
  --input /private/path/validated-recordings \
  --signing-key /private/path/signing-seed --output recordings-2-GUEST_SHA256.json
```

The tester site serves one feed per release, `recordings-GUEST_SHA256.json`, for 0.6.0 and later, plus the plain `recordings.json` that development builds read by default. Feeds for earlier releases are retired (`RETIRED_FEEDS` in `tools/pages_asset_overlay.py` removes a retired feed from the live site, which otherwise keeps every asset the repository lacks). A 0.5.x build whose feed is gone gets a 404, shows "Benchmark recordings are unavailable" and rechecks with backoff only while its menu is showing.

### Compressed catalogs (`benchmark-catalog-2`)

A catalog-1 payload holds every file as Base64 inside a JSON object, and the envelope Base64-encodes that payload again: 60 MB for 35 MB of text. A catalog-2 feed is a small signed index plus one archive served beside it, as for `shader-lists-2`. Its name carries `-2-`, so a 0.6.x build, which requests `recordings-GUEST_SHA256.json` for its own guest, never meets it even when a release shares that guest:

```text
recordings-2-GUEST_SHA256.json                signed index, under 1 KiB
recording-blobs/XZ_SHA256.xz                  the archive, named by the hash of its own bytes
```

The index payload is `{"files":{"recordings":"RAW_SHA256:RAW_BYTES:XZ_SHA256:XZ_BYTES"}}`; hashes are lowercase SHA-256 and sizes positive decimal integers. The raw archive is `visr-recordings-1`, a newline, then each file in ascending name order as `NAME LENGTH`, a newline, the file's bytes and a newline. Names follow the recording grammar plus `benchmark-catalog.json`; files are non-empty and at most 4 MiB, and at most 160 files fit. The `.xz` stream uses LZMA2 with a 16 MiB window and a CRC32 check.

The app downloads the index (at most 64 KiB) and checks its signature and the payload hash. Before the archive is downloaded, the signed sizes are bounded: at most 32 MiB compressed and 128 MiB raw. It then checks the downloaded bytes against `XZ_SHA256` and `XZ_BYTES`, decodes with Apple's `COMPRESSION_LZMA` into a buffer one byte larger than `RAW_BYTES`, requires exactly `RAW_BYTES` output with hash `RAW_SHA256`, and parses the archive strictly: ascending unique names, no trailing bytes. The files then pass the same native catalog validator as catalog-1 snapshots. A cached generation is reloaded by packing its files canonically and comparing the result with `RAW_SHA256`, so a damaged or extra file fails and downloads again.

The archive's name is its content, so a new signed sequence or a catalog re-signed for another guest build with the same files adds an index of under 1 KiB and no archive. `tools/data_pack.py` reuses a published archive in `recording-blobs/` whose decoded bytes match, so a different liblzma never changes an address. The app does not download an archive it already holds under the same raw hash.

The published 0.6.3 catalog (81 files, 27.7 MB) is a 4.9 MB archive where its catalog-1 envelope is 49.3 MB; the untrimmed 35.3 MB set of 0.5.x measured 6.27 MB against 62.8 MB. Apple's decoder takes about 0.4 s on an M2 Max and holds about 40 MB. LZFSE decodes in 30 ms but yields 9.8 MB, so xz is used.

The feed validation (`tools/pages_asset_overlay.py`, run by `feeds_store.py`) admits archives only beside a signed catalog-2 index that names them, publishes exactly the archives that selected indexes name, and runs the native validator on each. A catalog-2 feed does not travel through the single-file recording commit overlay.

A running benchmark keeps a copied, hashed recording snapshot. Resume uses those same bytes. A changed catalog, profile, guest hash, or baseline setting starts a fresh session. Format validation does not establish replay fidelity; verify actual movement or combat during the measurement window.

## Latest release record

A feed of kind `latest` (compatibility `latest-release-1`) tells a build which VISR version is newest on its platform. It sits beside the recording feed, at `latest.json` in the same directory, and the app derives its URL from the recording feed URL. The envelope holds one file, `latest-release.json`, at most 4 KiB:

```json
{"schema": 1, "platforms": {"ios": "0.6.0", "tvos": "0.6.0", "visionos": "0.6.0", "macos": "0.6.0"}}
```

A platform may be absent. Versions are plain `x.y.z`. The record is two levels deep because the pack JSON readers refuse deeper nesting.

The launch menu checks it with the recording check (one conditional request) and keeps the last valid record. When the recording feed answers 404 for this build, no cached catalog exists, and the record names a newer version for this platform, Benchmark stays off and the menu says "Benchmarking is no longer supported on this version. Update to VISR X.Y.Z." Without a newer record, or with a cached catalog, nothing changes. `host_data_updates_latest_newer()` returns the newer version for a future update note.

After a release can be installed, prepare and sign the record:

```sh
python3 tools/latest_release.py --version 0.6.0 --platforms ios,tvos,macos --output latest-release-input
python3 tools/data_pack.py --kind latest --channel tester --sequence SEQUENCE \
  --compatibility latest-release-1 --input latest-release-input \
  --signing-key /private/path/signing-seed --output latest.json
```

`latest_release.py` reads the live record, sets the released platforms and never lowers a version. Use the Unix time as the sequence. Write the envelope to `tester/latest.json` in a `VISR-CE/visr-feeds` checkout with the updated `tester/publication.json` and merge it to that repository's `main` ("Feed hosts"); release policy does not pin it. The release job prints the first command after publishing.

## Map framings

A feed of kind `framings` (compatibility `map-framings-2`) carries the camera framings of maps the app does not bundle. It sits at `framings.json` beside the recording feed. The envelope holds one file, `map-framings.json`, at most 256 KiB, in the schema of the bundled framings file (schema 1 or 2) with these feed rules: every key is `blake2b:` followed by 64 lowercase hex characters (the hash of a custom map), every map has `revision` 1 or higher and one to eight shots, and `fov` is between 0.2 and 2.6. Keys for built-in maps (`stock:`) are bundled only and are refused.

The app checks the feed once per launch menu, verifies it like any pack, and keeps the last valid one. A custom map looks its hash up with `host_data_updates_framings_path(key)`, which returns the cached file to read with `photo_fragment_read`. Built-in maps never consult the feed, and a downloaded record applies only when its sequence is higher than the bundled file's sequence (`host_data_updates_set_bundled_framings_sequence`).

```sh
python3 tools/data_pack.py --kind framings --channel tester --sequence SEQUENCE \
  --compatibility map-framings-2 --input framings-input \
  --signing-key /private/path/signing-seed --output framings.json
```

`framings-input` holds `map-framings.json`. Publish it as `tester/framings.json` in a `VISR-CE/visr-feeds` checkout, with the updated `tester/publication.json` ("Feed hosts"). Until one is published, the feed answers 404 and the app uses the bundled framings.

## Publication

Keep the random 32-byte signing seed outside the repository and distribution artifacts. `tools/data_pack.py` signs locally and does not publish. Serve each envelope directly over HTTPS after review. Publish a higher sequence to restore older shader or recording payload bytes; clients reject repeated and decreasing sequences. Device profiles roll back through a new revision instead ("Profile revisions"). Sign separately for each channel. Changing the pinned public key requires an app update.

Release policy pins every reviewed profile shard's exact envelope hash, plus the shader and recording envelope hashes. The publication map is used by release verification; clients do not download it. The `tester/` tree of [`VISR-CE/visr-feeds`](https://github.com/VISR-CE/visr-feeds) is the source of truth for the served signed feeds; this repository holds no feed files. Keep its signed envelopes, `publication.json` hash receipt, and `publication-format.txt` marker together in the same commit. Publishing validates every path, hash, signature, sequence, and size before anything is uploaded, and does not fetch live feeds. Signed profile and shader data updates do not require an app build while their compatibility identifiers and pinned verification key remain unchanged. Publishing feeds and uploading a build remain separate actions. See [release publication](releasing.md#builds-and-testflight-notes).

### Feed hosts

Builds from 0.6.12 read every feed from `https://feeds.visr.gg/`, the R2 bucket `visr-feeds` behind a Cloudflare custom domain. Earlier builds read the same files from GitHub Pages at `https://code.steverice.org/visr/packs/`, which no longer serves them. Bucket keys mirror the URL path: `tester/shaders.json` is `https://feeds.visr.gg/tester/shaders.json`.

The public record of the feeds is the repository [`VISR-CE/visr-feeds`](https://github.com/VISR-CE/visr-feeds): its `tester/` and `staging/` folders are the bucket's layout, and the bucket is a copy of the record. Feed writers (`tools/profile_pr.py`, `tools/data_pack.py`, `tools/latest_release.py`) write into a checkout of it (`profile_pr.py` takes `--feeds-tree DIR`), and the change is merged to its `main`. A push there runs its own workflow (kept here as `tools/visr_feeds/publish.yml`), which uploads its tree with `feeds_store.py publish --tree` and reads it back with `feeds_store.py verify --tree`. Tests and probes in this repository read a checkout pinned in `tools/visr-feeds.pin` through `tools/visr_feeds_tree.py` (or the checkout named by `VISR_FEEDS_TREE`); move the pin when a change here needs newer feeds. Uploads skip the files the bucket's receipts already list, go archives first, then profile shards, feed envelopes and the receipt last, refuse to replace any envelope the bucket serves with a lower sequence, whether or not a receipt names it, and never delete. Archives are uploaded with `Cache-Control: public, max-age=31536000, immutable`, everything else with `no-cache`. `feeds_store.py publish --dry-run` lists the uploads without credentials, and `--backend wrangler` uploads with a local `wrangler login`.

Neither host redirects, and the app and release validation refuse redirects. Release validation requires a new release's feed URLs to be on `https://feeds.visr.gg/`; `tools/feeds_store.py policy` rewrites a policy written for Pages without changing its pins.

Reports identify the profile, shader, and recording generations. Per-run `settings.upscaler_requested` records the requested scaler, and `upscaler` records observed scene/final scaling paths and counts. `metalfx` means the renderer encoded that path; an unavailable MetalFX request that uses bilinear scaling is reported as `bilinear`. Equal render and output dimensions yield `none`; unobserved or varying paths yield `unknown` or `mixed`. These are renderer observations, not proof that a physical display showed each frame.

Each run also stores `graphics.first` and `graphics.last`. Their `values` contain typed `display.*` configuration resolved by the game after device profiles, chosen values, environment overrides, and scene/external context. A small explicit set of performance debug flags accompanies them. Snapshot schema 2 adds `applied_overrides` for the benchmark's transient render lines, shadow size, anisotropy, and model detail, separate from persistent configuration. `renderer_state` records a shadow target size only after a GPU target was obtained, the maximum anisotropy placed in a mipmapped sampler, the model detail policy in force, and whether ambient occlusion, soft particles, and traced shadows were drawn (`ambient_occlusion`, `soft_particles`, `traced_shadows`). An unobserved target or sampler is `null`.

`renderer_state.texture_replacement_selections` counts successful selections of a loaded replacement texture during measured windows. A positive count identifies the debug replacement directory as the source; zero means no selection was observed in those windows, not that the device has no assets or that none were loaded earlier. The production upscaled-texture cache currently has no renderer load path, so `upscaled_texture_assets` reports `unavailable` even when `display.upscaled_textures` is true. Configuration is captured at measurement boundaries and on resolver or context changes; the final snapshot also records renderer observations made during measurement. `graphics.changed` marks changes to persistent values, scene/output context, or applied overrides. New renderer observations alone do not set it. Paths, account settings, network settings, and player data are excluded. The separate upscaler, render-size, and output fields remain the evidence for their respective rendering paths.

## Shader observation curation

`tools/shader_observations.py` validates gzip `ShaderObservation` exports before placing dependency-complete lists in a private review catalog. Supply `--asset`, `--metadata`, the approved `--guest-sha256` and `--output`. The metadata export contains `recordName`, `payloadSHA256`, `descriptorCount` and the fields duplicated from the asset; CloudKit creator metadata is not needed. Schema 1 uses the uploading build's shader record format as its descriptor ABI, `shader-lists-2` before 0.7.0 and `shader-lists-3` from it, and a shader-list identity of `ABI:SEQUENCE:SHA256` (`bundled` replaces the sequence for bundled lists). `--descriptor-abi` selects which one a run accepts and defaults to `shader-lists-2`; a `shader-lists-2` upload with a 14-field pipeline line is rejected.

The tool bounds compressed and decoded bytes, rejects duplicate JSON keys, verifies record and payload hashes, compares duplicated fields and runs the publisher's native admission validator. It rejects incomplete pipelines and unrelated dependencies. Dependencies accompany a contributed miss; they do not count as separate misses. Staging metadata records only the full map fingerprint, map key, descriptor ABI, renderer and SHA-256 hashes of contributed miss lines and the staged list. Rejected records leave a sanitized reason in `quarantine/`.

The default stock catalog comes from the native attribution table of verified retail fingerprints. `--official` can supply a private JSON object mapping independently verified official full fingerprints to stock aliases. A client-supplied alias alone never proves a stock map. Verified stock files go to `stock/`; other maps go to `community/` under `m_` plus the first 60 fingerprint hex digits. Full fingerprints stay in metadata, and conflicting prefixes are quarantined. Keep catalogs for different descriptor ABIs separate. Run one curation process per catalog.

Review stock candidates before running `tools/shader_lists.py merge` on the approved stock folder. Keep community files in their separate reviewed catalog. Do not automatically promote benchmark dependency candidates or merge the entire community catalog into the bundle. Signed shader feed publication still permits at most 32 maps and 16 MiB total; select a bounded subset from the private catalog. Larger community distribution requires a future feed revision.

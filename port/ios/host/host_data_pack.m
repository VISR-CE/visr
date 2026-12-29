#import "host_data_pack.h"
#import <CommonCrypto/CommonDigest.h>
#include "../../third_party/monocypher/monocypher-ed25519.h"
#include "host_recording_pack.h"
#include "host_shader_pack.h"
#include "../../runtime/shader_record.h"
#include "host.h"
#include <sys/stat.h>
#include <math.h>
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include <zlib.h>
#include <compression.h>

NSString * const HostDataPackSnapshotStagedNotification = @"HostDataPackSnapshotStaged";

static const uint64_t PackMaxSequence = 9007199254740991ULL;
static BOOL PackError(NSError **error, NSString *message) {
    if (error) *error = [NSError errorWithDomain:@"VISRDataPack" code:1 userInfo:@{NSLocalizedDescriptionKey: message}];
    return NO;
}
static BOOL PackKeys(id value, NSArray *keys) {
    return [value isKindOfClass:NSDictionary.class] &&
        [[NSSet setWithArray:[value allKeys]] isEqualToSet:[NSSet setWithArray:keys]];
}
static BOOL PackInteger(id value, uint64_t minimum, uint64_t maximum) {
    if (![value isKindOfClass:NSNumber.class] || CFGetTypeID((__bridge CFTypeRef)value) == CFBooleanGetTypeID()) return NO;
    if (CFNumberIsFloatType((__bridge CFNumberRef)value)) return NO;
    double number = [value doubleValue];
    return isfinite(number) && number >= minimum && number <= maximum;
}
static BOOL PackMatches(NSString *value, NSString *pattern) {
    return [value isKindOfClass:NSString.class] &&
        [value rangeOfString:pattern options:NSRegularExpressionSearch].location != NSNotFound;
}
static NSString *PackSHA256(NSData *data) {
    uint8_t digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(data.bytes, (CC_LONG)data.length, digest);
    NSMutableString *hex = [NSMutableString stringWithCapacity:64];
    for (NSUInteger i = 0; i < sizeof(digest); i++) [hex appendFormat:@"%02x", digest[i]];
    return hex;
}
static NSData *PackBase64(id value, NSUInteger maxBytes) {
    if (![value isKindOfClass:NSString.class] || [value length] > ((maxBytes + 2) / 3) * 4) return nil;
    NSData *data = [[NSData alloc] initWithBase64EncodedString:value options:0];
    // Canonical encoding also rejects ignored characters and malformed padding.
    return data.length <= maxBytes && [[data base64EncodedStringWithOptions:0] isEqual:value] ? data : nil;
}
static BOOL PackNode(NSString *path, BOOL directory) {
    struct stat info;
    return lstat(path.fileSystemRepresentation, &info) == 0 && (directory ? S_ISDIR(info.st_mode) : S_ISREG(info.st_mode));
}
static NSData *PackRead(NSString *path, NSUInteger limit) {
    int descriptor = open(path.fileSystemRepresentation, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    if (descriptor < 0) return nil;
    struct stat info;
    if (fstat(descriptor, &info) != 0 || !S_ISREG(info.st_mode) || info.st_size < 0 || (uint64_t)info.st_size > limit) { close(descriptor); return nil; }
    NSMutableData *data = [NSMutableData dataWithCapacity:(NSUInteger)info.st_size];
    uint8_t buffer[65536];
    for (;;) {
        // Read one byte beyond a full buffer to detect a file growing after fstat.
        NSUInteger remaining = limit - data.length;
        ssize_t count = read(descriptor, buffer, MIN(sizeof(buffer), remaining ? remaining : 1));
        if (count < 0 && errno == EINTR) continue;
        if (count < 0 || (NSUInteger)count > remaining) { close(descriptor); return nil; }
        if (!count) break;
        [data appendBytes:buffer length:(NSUInteger)count];
    }
    close(descriptor);
    return data;
}
// Foundation accepts duplicate object keys. Reject them before interpreting signed
// JSON, including escaped spellings of the same key, so every reader agrees.
static BOOL PackUniqueKeys(NSData *data) {
    NSString *text = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
    if (!text) return NO;
    NSMutableArray *stack = [NSMutableArray array];
    for (NSUInteger i = 0; i < text.length; i++) {
        unichar c = [text characterAtIndex:i];
        if (c == '{') {
            if (stack.count >= 2) return NO;
            [stack addObject:[@{@"keys": [NSMutableSet set], @"key": @YES} mutableCopy]];
        } else if (c == '[') return NO; // None of the pack or state schemas permit arrays.
        else if (c == '}' || c == ']') { if (!stack.count) return NO; [stack removeLastObject]; }
        else if (c == ',' || c == ':') {
            if ([stack.lastObject isKindOfClass:NSMutableDictionary.class]) stack.lastObject[@"key"] = @(c == ',');
        } else if (c == '"') {
            NSUInteger start = i++;
            for (; i < text.length; i++) {
                unichar quoted = [text characterAtIndex:i];
                if (quoted == '\\') i++;
                else if (quoted == '"') break;
            }
            if (i >= text.length) return NO;
            if ([stack.lastObject isKindOfClass:NSMutableDictionary.class] && [stack.lastObject[@"key"] boolValue]) {
                if (i - start > 1024) return NO;
                NSData *token = [[text substringWithRange:NSMakeRange(start, i - start + 1)] dataUsingEncoding:NSUTF8StringEncoding];
                NSString *key = [NSJSONSerialization JSONObjectWithData:token options:NSJSONReadingFragmentsAllowed error:NULL];
                NSMutableSet *keys = stack.lastObject[@"keys"];
                if (![key isKindOfClass:NSString.class] || [keys containsObject:key] || keys.count >= 160) return NO;
                [keys addObject:key];
            }
        }
    }
    return stack.count == 0;
}
static NSDictionary *PackJSON(NSData *data) {
    if (!data || !PackUniqueKeys(data)) return nil;
    id value = [NSJSONSerialization JSONObjectWithData:data options:0 error:NULL];
    return [value isKindOfClass:NSDictionary.class] ? value : nil;
}

// Descriptor grammar stays flat so duplicate-key and nesting admission is unchanged.
static NSDictionary *PackShaderIndex(NSDictionary *payload) {
    if (!PackKeys(payload, @[@"files"]) || ![payload[@"files"] isKindOfClass:NSDictionary.class]) return nil;
    NSDictionary *encoded = payload[@"files"];
    if (!encoded.count || encoded.count > HOST_SHADER_PACK_MAX_MAPS) return nil;
    NSMutableDictionary *assets = [NSMutableDictionary dictionary];
    NSUInteger rawTotal = 0, compressedTotal = 0;
    for (NSString *name in encoded) {
        id descriptor = encoded[name];
        if (!PackMatches(name, @"^[a-z0-9][a-z0-9_-]{0,62}\\.txt\\z") ||
            !PackMatches(descriptor, @"^[0-9a-f]{64}:[1-9][0-9]{0,6}:[0-9a-f]{64}:[1-9][0-9]{0,6}\\z")) return nil;
        NSArray *parts = [descriptor componentsSeparatedByString:@":"];
        NSUInteger raw = [parts[1] integerValue], compressed = [parts[3] integerValue];
        if (raw > HOST_SHADER_PACK_MAX_FILE_BYTES || compressed > HOST_SHADER_PACK_MAX_COMPRESSED_FILE_BYTES ||
            raw > HOST_SHADER_PACK_MAX_TOTAL_BYTES - rawTotal || compressed > HOST_SHADER_PACK_MAX_COMPRESSED_TOTAL_BYTES - compressedTotal) return nil;
        rawTotal += raw; compressedTotal += compressed;
        assets[name] = @[parts[0], @(raw), parts[2], @(compressed)];
    }
    return assets;
}
static BOOL PackShaderRaw(NSData *raw, NSArray *descriptor) {
    return raw && raw.length == [descriptor[1] unsignedIntegerValue] && [PackSHA256(raw) isEqual:descriptor[0]];
}
static NSData *PackShaderInflate(NSData *compressed, NSArray *descriptor) {
    if (compressed.length != [descriptor[3] unsignedIntegerValue] || ![PackSHA256(compressed) isEqual:descriptor[2]]) return nil;
    // Allocate a bounded output once. The extra byte detects expansion past the signed size.
    NSMutableData *raw = [NSMutableData dataWithLength:[descriptor[1] unsignedIntegerValue] + 1];
    z_stream stream = {0};
    stream.next_in = (Bytef *)compressed.bytes; stream.avail_in = (uInt)compressed.length;
    stream.next_out = raw.mutableBytes; stream.avail_out = (uInt)raw.length;
    if (inflateInit(&stream) != Z_OK) return nil;
    int status = inflate(&stream, Z_FINISH);
    BOOL valid = status == Z_STREAM_END && stream.total_in == compressed.length && stream.total_out == [descriptor[1] unsignedIntegerValue];
    inflateEnd(&stream);
    if (!valid) return nil;
    raw.length = [descriptor[1] unsignedIntegerValue];
    return PackShaderRaw(raw, descriptor) ? raw : nil;
}

// benchmark-catalog-2: the signed payload holds one descriptor, RAW_SHA256:RAW_BYTES:XZ_SHA256:XZ_BYTES, for an xz
// stream (decoded by Apple's COMPRESSION_LZMA) that holds every recording file, so the files exist once and the
// signature covers the compressed bytes by hash. The raw archive is the header line, then for each file in ascending
// name order "NAME LENGTH\n", its bytes and "\n". Limits bound what a signed index can make the app allocate.
static const NSUInteger PackArchiveMaxRaw = 128u << 20, PackArchiveMaxCompressed = 32u << 20;
static NSString * const PackArchiveName = @"recordings";
static NSString * const PackArchiveHeader = @"visr-recordings-1\n";
static NSDictionary *PackRecordingIndex(NSDictionary *payload) {
    if (!PackKeys(payload, @[@"files"]) || !PackKeys(payload[@"files"], @[PackArchiveName])) return nil;
    NSString *descriptor = payload[@"files"][PackArchiveName];
    if (!PackMatches(descriptor, @"^[0-9a-f]{64}:[1-9][0-9]{0,8}:[0-9a-f]{64}:[1-9][0-9]{0,8}\\z")) return nil;
    NSArray *parts = [descriptor componentsSeparatedByString:@":"];
    NSUInteger raw = (NSUInteger)[parts[1] longLongValue], compressed = (NSUInteger)[parts[3] longLongValue];
    if (raw > PackArchiveMaxRaw || compressed > PackArchiveMaxCompressed) return nil;
    return @{PackArchiveName: @[parts[0], @(raw), parts[2], @(compressed)]};
}
static BOOL PackRecordingFileName(NSString *name) {
    return PackMatches(name, @"^[a-z0-9][a-z0-9-]{0,47}\\.(input|actions|seeds|route|checks)\\z") || [name isEqual:@"benchmark-catalog.json"];
}
static NSData *PackArchiveBuild(NSDictionary<NSString *, NSData *> *files) {
    NSMutableData *archive = [NSMutableData dataWithData:[PackArchiveHeader dataUsingEncoding:NSASCIIStringEncoding]];
    for (NSString *name in [files.allKeys sortedArrayUsingSelector:@selector(compare:)]) {
        [archive appendData:[[NSString stringWithFormat:@"%@ %lu\n", name, (unsigned long)[files[name] length]] dataUsingEncoding:NSASCIIStringEncoding]];
        [archive appendData:files[name]];
        [archive appendBytes:"\n" length:1];
    }
    return archive;
}
// Strict inverse of PackArchiveBuild: ascending unique allowed names, bounded non-empty files, no trailing bytes.
static NSDictionary *PackArchiveParse(NSData *raw) {
    const uint8_t *bytes = raw.bytes;
    NSUInteger length = raw.length, offset = 0, total = 0;
    NSData *header = [PackArchiveHeader dataUsingEncoding:NSASCIIStringEncoding];
    if (length < header.length || memcmp(bytes, header.bytes, header.length) != 0) return nil;
    offset = header.length;
    NSMutableDictionary *files = [NSMutableDictionary dictionary];
    NSString *previous = nil;
    while (offset < length) {
        NSUInteger end = offset;
        while (end < length && end - offset <= 96 && bytes[end] != '\n') end++;
        if (end >= length || bytes[end] != '\n') return nil;
        NSString *line = [[NSString alloc] initWithBytes:bytes + offset length:end - offset encoding:NSASCIIStringEncoding];
        if (!PackMatches(line, @"^[a-z0-9][a-z0-9.-]{0,62} [1-9][0-9]{0,6}\\z")) return nil;
        NSArray *parts = [line componentsSeparatedByString:@" "];
        NSString *name = parts[0];
        NSUInteger size = (NSUInteger)[parts[1] longLongValue];
        offset = end + 1;
        if (!PackRecordingFileName(name) || (previous && [previous compare:name] != NSOrderedAscending) || size > HOST_RECORDING_PACK_MAX_FILE_BYTES ||
            files.count >= HOST_RECORDING_PACK_MAX_FILES || size > length - offset || length - offset - size < 1 || bytes[offset + size] != '\n' ||
            size > PackArchiveMaxRaw - total) return nil;
        files[name] = [NSData dataWithBytes:bytes + offset length:size];
        total += size; offset += size + 1; previous = name;
    }
    return files.count ? files : nil;
}
// Hash the compressed bytes, decode into a buffer one byte larger than the signed size (so growth is detected), then
// check size and hash of the raw archive before parsing it.
static NSDictionary *PackArchiveExpand(NSData *compressed, NSArray *descriptor) {
    if (compressed.length != [descriptor[3] unsignedIntegerValue] || ![PackSHA256(compressed) isEqual:descriptor[2]]) return nil;
    NSUInteger size = [descriptor[1] unsignedIntegerValue];
    NSMutableData *raw = [NSMutableData dataWithLength:size + 1];
    size_t produced = compression_decode_buffer(raw.mutableBytes, raw.length, compressed.bytes, compressed.length, NULL, COMPRESSION_LZMA);
    if (produced != size) return nil;
    raw.length = size;
    return PackShaderRaw(raw, descriptor) ? PackArchiveParse(raw) : nil;
}

@interface HostDataPackStore () <NSURLSessionDataDelegate>
@property(nonatomic, copy) NSString *root, *bundled, *kind, *channel, *compatibility;
@property(nonatomic, copy) NSData *publicKey;
@property(nonatomic, copy) HostPackValidator validator;
@property(nonatomic) NSMutableDictionary *state;
@property(nonatomic) BOOL stateValid, launchStarted, menuPrepared;
@property(nonatomic) NSMutableSet<NSString *> *menuGenerations;
@property(nonatomic, copy) void (^updateCompletion)(BOOL);
@property(nonatomic) NSMutableArray<void (^)(BOOL)> *joinedCompletions;
@property(nonatomic) BOOL notModified;
@property(nonatomic, copy) NSString *launchFolder;
@property(nonatomic, copy) NSDictionary *identity;
@property(nonatomic) NSURLSession *session;
@property(nonatomic) NSMutableData *download;
@property(nonatomic) BOOL responseAccepted;
@property(nonatomic, copy) NSString *responseValidator;
@property(nonatomic) NSURL *feedURL;
@property(nonatomic) NSData *indexEnvelope;
@property(nonatomic) NSDictionary *indexPack;
@property(nonatomic) NSMutableDictionary *mapFiles;
@property(nonatomic, copy) NSString *mapName;
@property(nonatomic) NSUInteger transferBytes;
@property(nonatomic) NSCountedSet<NSString *> *damagedAssets;
@property(atomic, readwrite) NSInteger lastFeedStatus;
@property(atomic, readwrite) uint64_t downloadReceived, downloadExpected;
@property(atomic, readwrite) NSTimeInterval resourceTimeout;
@property(atomic, readwrite) BOOL lastFeedSuperseded;
@property(nonatomic) BOOL statusRefused;
// The signed manifest this check's feed answer carried; nil until its signature is verified.
@property(nonatomic) NSDictionary *feedManifest;
@property(nonatomic) BOOL askedRefused, refusedUnchanged;
@end

@implementation HostDataPackStore
// A recording catalog is about 16 MB on the wire (63 MB decoded) and was cut off by the 30 s limit on slower links,
// each retry starting over. The stall limit (timeoutIntervalForRequest) still ends a dead connection in 20 s.
+ (NSTimeInterval)resourceTimeoutForKind:(NSString *)kind { return [kind isEqual:@"recordings"] ? 900 : 30; }
// The envelope is parsed before its signature is checked, so these bounds are also what an unauthenticated feed
// can make the app hold. The payload's files are base64 inside the payload, which is base64 again in the envelope:
// Recording bounds follow the maximum individually valid files, without a separate library-size cap.
// tools/data_pack.py uses the same base64/JSON allowance.
- (BOOL)shaderIndex { return [_kind isEqual:@"shaders"] && [_compatibility isEqual:@SHADER_RECORD_FORMAT]; }
- (BOOL)recordingIndex { return [_kind isEqual:@"recordings"] && [_compatibility hasPrefix:@"benchmark-catalog-2:"]; }
- (BOOL)indexed { return self.shaderIndex || self.recordingIndex; }
- (NSUInteger)envelopeLimit { if ([_kind isEqual:@"latest"]) return 16 * 1024; if ([_kind isEqual:@"framings"]) return 384 * 1024; if (self.indexed) return HOST_SHADER_PACK_MAX_INDEX_BYTES; return [_kind isEqual:@"profiles"] ? 4 * 1024 * 1024 : [_kind isEqual:@"shaders"] ? HOST_SHADER_PACK_MAX_ENVELOPE_BYTES : HOST_RECORDING_PACK_MAX_ENVELOPE_BYTES; }
- (NSDictionary *)bundledIdentity { return @{@"kind": _kind, @"channel": _channel, @"compatibility": _compatibility, @"sequence": @0, @"sha256": @"", @"bundled": @YES}; }
- (NSString *)statePath { return [_root stringByAppendingPathComponent:@"state.json"]; }
- (NSString *)generationPath:(NSString *)name { return [_root stringByAppendingPathComponent:name]; }
- (BOOL)generationName:(id)value {
    return [value isKindOfClass:NSString.class] && (![value length] || PackMatches(value, @"^[1-9][0-9]{0,15}-[0-9a-f]{64}\\z"));
}
static NSMutableDictionary<NSString *, HostDataPackStore *> *PackSharedStores;
// Roots whose current trial this process began. Only a trial left by an earlier process is a crashed launch; one begun
// here is still running, whichever instance looks at it.
static NSMutableSet<NSString *> *PackTrialRoots;
static void PackNoteTrial(NSString *root) {
    @synchronized(HostDataPackStore.class) { if (!PackTrialRoots) PackTrialRoots = [NSMutableSet set]; [PackTrialRoots addObject:root.stringByStandardizingPath]; }
}
// Launches a trial snapshot gets to reach markHealthy. A launch also ends early for reasons that are not the snapshot's
// (closed while a map loads, or stopped by the system), so one ended launch does not give it up.
enum { PackTrialLaunches = 2 };
static BOOL PackTrialIsOurs(NSString *root) {
    @synchronized(HostDataPackStore.class) { return [PackTrialRoots containsObject:root.stringByStandardizingPath]; }
}
// Stage folders carry the process ID: a store removes only those an earlier process left, never one another store of
// this process is still filling and validating.
static NSString *PackStagePrefix(void) { return [NSString stringWithFormat:@".stage-%d-", getpid()]; }
static BOOL PackStaleStage(NSString *name) { return [name hasPrefix:@".stage-"] && ![name hasPrefix:PackStagePrefix()]; }
+ (instancetype)sharedStoreWithRoot:(NSString *)root bundled:(NSString *)bundled kind:(NSString *)kind channel:(NSString *)channel publicKey:(NSData *)key compatibility:(NSString *)compatibility validator:(HostPackValidator)validator {
    @synchronized(HostDataPackStore.class) {
        NSString *path = root.stringByStandardizingPath;
        HostDataPackStore *store = path ? PackSharedStores[path] : nil;
        if (store && [store.kind isEqual:kind] && [store.channel isEqual:channel] && [store.compatibility isEqual:compatibility]) return store;
        if (store) host_logf(HOST_LOG_WARN, "data-packs: %s store asked for a root that serves %s; keeping them apart", kind.UTF8String, store.kind.UTF8String);
        HostDataPackStore *created = [[self alloc] initWithRoot:root bundled:bundled kind:kind channel:channel publicKey:key compatibility:compatibility validator:validator];
        if (!store && path) {
            if (!PackSharedStores) PackSharedStores = [NSMutableDictionary dictionary];
            PackSharedStores[path] = created;
        }
        return created;
    }
}
+ (NSString *)peekFolderAtRoot:(NSString *)root bundled:(NSString *)bundled kind:(NSString *)kind channel:(NSString *)channel publicKey:(NSData *)key compatibility:(NSString *)compatibility validator:(HostPackValidator)validator {
    if (!root.isAbsolutePath || key.length != 32 || !validator) return bundled;
    // A bare instance: no openStore, so no folder is created, repaired or started over. loadState and generation:
    // only read.
    HostDataPackStore *look = [[HostDataPackStore alloc] init];
    look->_root = [root copy]; look->_bundled = [bundled copy]; look->_kind = [kind copy]; look->_channel = [channel copy];
    look->_publicKey = [key copy]; look->_compatibility = [compatibility copy]; look->_validator = [validator copy];
    if (!PackNode(root, YES) || ![look loadState]) return bundled;
    NSDictionary *state = look->_state;
    uint64_t quarantined = [state[@"quarantined"] unsignedLongLongValue];
    NSString *active = state[@"active"];
    if ([look trialGivenUp:state]) {
        quarantined = MAX(quarantined, (uint64_t)[[[active componentsSeparatedByString:@"-"] firstObject] longLongValue]);
        active = state[@"healthy"];
    }
    // As the menu offers it: a valid candidate above the quarantine mark, else the active snapshot.
    NSString *pending = state[@"pending"];
    NSDictionary *pack = pending.length ? [look generation:pending] : nil;
    NSString *name = pack && [pack[@"manifest"][@"sequence"] unsignedLongLongValue] > quarantined ? pending : nil;
    if (!name && active.length && [look generation:active]) name = active;
    if (!name && [state[@"healthy"] length] && [look generation:state[@"healthy"]]) name = state[@"healthy"];
    return name ? [[look generationPath:name] stringByAppendingPathComponent:@"files"] : bundled;
}
/* Probes only: a new launch, as far as the stores are concerned. */
+ (void)forgetSharedStores { @synchronized(HostDataPackStore.class) { [PackSharedStores removeAllObjects]; [PackTrialRoots removeAllObjects]; } }
- (instancetype)initWithRoot:(NSString *)root bundled:(NSString *)bundled kind:(NSString *)kind channel:(NSString *)channel publicKey:(NSData *)key compatibility:(NSString *)compatibility validator:(HostPackValidator)validator {
    if (!(self = [super init])) return nil;
    _root = [root copy]; _bundled = [bundled copy]; _kind = [kind copy]; _channel = [channel copy];
    _publicKey = [key copy]; _compatibility = [compatibility copy]; _validator = [validator copy];
    _identity = [self bundledIdentity]; _launchFolder = _bundled;
    if (!([kind isEqual:@"profiles"] || [kind isEqual:@"recordings"] || [kind isEqual:@"shaders"] || [kind isEqual:@"latest"] || [kind isEqual:@"framings"]) ||
        !([channel isEqual:@"stable"] || [channel isEqual:@"tester"]) || key.length != 32 || !validator || ![root isAbsolutePath]) return self;
    [self openStore];
    return self;
}
/* Opens (or reopens) the store's folder and state. tvOS keeps it under Caches, which the system purges file by file, so
   whatever is found is repaired rather than trusted: a missing folder is recreated, a file where the folder belongs is
   replaced, unreadable state starts the store over, and a generation that lost its files is forgotten (see
   forgetGeneration:state:reason:). Every failure says why. */
- (BOOL)openStore {
    _stateValid = NO;
    NSFileManager *manager = NSFileManager.defaultManager;
    NSError *failure = nil;
    if (![self ensureRoot:&failure]) {
        host_logf(HOST_LOG_WARN, "data-packs: %s store unavailable, the folder cannot be created: " HOST_LOG_FAILURE,
            _kind.UTF8String, HOST_LOG_FAILURE_OF(failure));
        return NO;
    }
    struct stat info;
    BOOL stateMissing = lstat(self.statePath.fileSystemRepresentation, &info) != 0;
    if (stateMissing && errno != ENOENT) {
        host_logf(HOST_LOG_WARN, "data-packs: %s store unavailable (the state file cannot be inspected: %s)", _kind.UTF8String, strerror(errno));
        return NO;
    }
    if (![self loadState]) {
        // Missing or unusable state (the system may purge Caches file by file) starts the store over, as on a fresh
        // install: every cached generation goes, so none is activated without the state that admitted it.
        host_logf(HOST_LOG_INFO, "data-packs: %s state %s; starting the store over", _kind.UTF8String, stateMissing ? "is missing (cache purged, or first launch)" : "is unreadable or does not match this build");
        for (NSString *name in [manager contentsOfDirectoryAtPath:_root error:NULL]) {
            if (([self generationName:name] && name.length) || PackStaleStage(name) || [name isEqual:@"state.json"] || [name isEqual:@"feed-validator.txt"] || [name isEqual:@"refused-validator.txt"] || [name isEqual:@"refused.txt"] || [name isEqual:@"damaged.txt"] || [name isEqual:@"trials.txt"]) {
                NSError *removal = nil;
                if (![manager removeItemAtPath:[self generationPath:name] error:&removal]) {
                    host_logf(HOST_LOG_WARN, "data-packs: %s store unavailable, cannot remove a file: " HOST_LOG_FAILURE ", " HOST_LOG_PRIVATE,
                        _kind.UTF8String, HOST_LOG_FAILURE_OF(removal), name.UTF8String);
                    return NO;
                }
            }
        }
        _state = [@{@"schema": @2, @"kind": _kind, @"channel": _channel, @"compatibility": _compatibility, @"highest": @0, @"quarantined": @0, @"active": @"", @"healthy": @"", @"pending": @"", @"trial": @NO, @"last_check": @0} mutableCopy];
        _stateValid = YES;
        return YES;
    }
    // The state is intact, but the purge may have taken generations out from under it. Forget those now, so their
    // sequences can be fetched again (otherwise the feed's current sequence reads "already seen" and nothing stages).
    NSMutableDictionary *next = [_state mutableCopy];
    BOOL changed = NO;
    for (NSString *field in @[@"pending", @"active", @"healthy"]) {
        NSString *name = _state[field];
        if (name.length && [next[field] isEqual:name] && ![self generationIntact:name]) {
            [self forgetGeneration:name state:next reason:"its files are missing"]; changed = YES;
        }
    }
    if (changed) {
        NSError *writeFailure = nil;
        if (![self writeState:next error:&writeFailure]) {
            host_logf(HOST_LOG_WARN, "data-packs: %s store unavailable, the repaired state cannot be saved: " HOST_LOG_FAILURE,
                _kind.UTF8String, HOST_LOG_FAILURE_OF(writeFailure));
            return NO;
        }
        [self prune];
    }
    _stateValid = YES;
    return YES;
}
/* The store's folder exists and is a folder. A file in its place, or a link, is cleared; a missing folder is created. */
- (BOOL)ensureRoot:(NSError **)error {
    if (PackNode(_root, YES)) return YES;
    NSFileManager *manager = NSFileManager.defaultManager;
    struct stat info;
    if (lstat(_root.fileSystemRepresentation, &info) == 0) {
        host_logf(HOST_LOG_WARN, "data-packs: %s folder is not a folder; replacing it", _kind.UTF8String);
        if (![manager removeItemAtPath:_root error:error]) return NO;
    }
    if (![manager createDirectoryAtPath:_root withIntermediateDirectories:YES attributes:nil error:error]) return NO;
    return PackNode(_root, YES) ? YES : PackError(error, @"Pack root is unavailable");
}
/* A generation has its envelope and files folder; generation: checks the content. */
- (BOOL)generationIntact:(NSString *)name {
    NSString *folder = [self generationPath:name];
    return PackNode([folder stringByAppendingPathComponent:@"envelope.json"], NO) && PackNode([folder stringByAppendingPathComponent:@"files"], YES);
}
/* Drops a generation whose files are gone or damaged, without quarantining it: the sequence is not bad, only lost. The
   saved ETag goes, so the feed's same sequence downloads again. Everything older counts as used up, so an old signed
   envelope is still refused. Only the state dictionary changes; the caller saves it. */
- (void)forgetGeneration:(NSString *)name state:(NSMutableDictionary *)state reason:(const char *)reason {
    uint64_t sequence = [[[name componentsSeparatedByString:@"-"] firstObject] longLongValue];
    host_logf(HOST_LOG_INFO, "data-packs: %s snapshot %llu dropped (%s); it will be downloaded again", _kind.UTF8String, sequence, reason);
    for (NSString *field in @[@"active", @"healthy", @"pending"]) if ([state[field] isEqual:name]) state[field] = @"";
    // A trial whose candidate is gone ends; the last healthy snapshot (if it remains) is the active one again.
    if ([state[@"trial"] boolValue] && ![state[@"active"] length]) { state[@"active"] = state[@"healthy"]; state[@"trial"] = @NO; }
    if (sequence) state[@"quarantined"] = @(MAX(sequence - 1, [state[@"quarantined"] unsignedLongLongValue]));
    [NSFileManager.defaultManager removeItemAtPath:[self generationPath:name] error:NULL];
    [NSFileManager.defaultManager removeItemAtPath:self.validatorPath error:NULL];
}
- (BOOL)loadState {
    NSString *kind = _kind, *channel = _channel, *compatibility = _compatibility;
    {
        NSDictionary *state = PackJSON(PackRead(self.statePath, 8192));
        NSArray *keys = @[@"schema", @"kind", @"channel", @"compatibility", @"highest", @"quarantined", @"active", @"healthy", @"pending", @"trial", @"last_check"];
        if (!PackKeys(state, keys) || !PackInteger(state[@"schema"], 2, 2) || ![state[@"kind"] isEqual:kind] || ![state[@"channel"] isEqual:channel] || ![state[@"compatibility"] isEqual:compatibility] || !PackInteger(state[@"highest"], 0, PackMaxSequence) || !PackInteger(state[@"quarantined"], 0, [state[@"highest"] unsignedLongLongValue]) || ![self generationName:state[@"active"]] || ![self generationName:state[@"healthy"]] || ![self generationName:state[@"pending"]] || ![state[@"trial"] isKindOfClass:NSNumber.class] || CFGetTypeID((__bridge CFTypeRef)state[@"trial"]) != CFBooleanGetTypeID() || ![state[@"last_check"] isKindOfClass:NSNumber.class] || !isfinite([state[@"last_check"] doubleValue]) || [state[@"last_check"] doubleValue] < 0) return NO;
        for (NSString *field in @[@"active", @"healthy", @"pending"]) {
            NSString *name = state[field];
            if (name.length && ([[name componentsSeparatedByString:@"-"][0] longLongValue] > [state[@"highest"] longLongValue] || [[name componentsSeparatedByString:@"-"][0] longLongValue] <= 0)) return NO;
        }
        if ([state[@"trial"] boolValue]) {
            if (![state[@"active"] length] || [state[@"active"] isEqual:state[@"healthy"]]) return NO;
        } else if (![state[@"active"] isEqual:state[@"healthy"]]) return NO;
        if ([state[@"pending"] length] && ([state[@"pending"] isEqual:state[@"active"]] || [state[@"pending"] isEqual:state[@"healthy"]])) return NO;
        _state = [state mutableCopy]; _stateValid = YES;
    }
    return YES;
}
- (BOOL)writeState:(NSDictionary *)state error:(NSError **)error {
    // The folder may have been purged since the store opened; writing recreates it.
    if (![self ensureRoot:error]) return NO;
    NSData *bytes = [NSJSONSerialization dataWithJSONObject:state options:0 error:error];
    // A failed atomic write leaves the previous file, which still matches _state.
    if (!bytes || ![bytes writeToFile:self.statePath options:NSDataWritingAtomic error:error]) return NO;
    _state = [state mutableCopy];
    return YES;
}
- (NSDictionary *)verifyEnvelope:(NSData *)data authenticated:(NSDictionary **)authenticated error:(NSError **)error {
    if (![data isKindOfClass:NSData.class] || data.length > self.envelopeLimit) { PackError(error, @"Pack envelope exceeds its size limit"); return nil; }
    NSDictionary *envelope = PackJSON(data);
    if (!PackKeys(envelope, @[@"manifest", @"signature", @"payload"])) { PackError(error, @"Pack envelope has invalid fields"); return nil; }
    NSData *manifestBytes = PackBase64(envelope[@"manifest"], 65536);
    NSData *signature = PackBase64(envelope[@"signature"], 64);
    if (!manifestBytes || signature.length != 64 || _publicKey.length != 32 || crypto_ed25519_check(signature.bytes, _publicKey.bytes, manifestBytes.bytes, manifestBytes.length) != 0) { PackError(error, @"Pack signature is invalid"); return nil; }
    NSDictionary *manifest = PackJSON(manifestBytes);
    NSArray *manifestKeys = @[@"schema", @"kind", @"channel", @"sequence", @"minimum_engine", @"maximum_engine", @"compatibility", @"sha256", @"notes"];
    if (!PackKeys(manifest, manifestKeys) || !PackInteger(manifest[@"schema"], 1, 1) || !PackInteger(manifest[@"sequence"], 1, PackMaxSequence) || !PackInteger(manifest[@"minimum_engine"], 1, 1) || !PackInteger(manifest[@"maximum_engine"], 1, 1) || ![manifest[@"kind"] isEqual:_kind] || ![manifest[@"channel"] isEqual:_channel] || ![manifest[@"compatibility"] isEqual:_compatibility] || !PackMatches(manifest[@"sha256"], @"^[0-9a-f]{64}\\z") || ![manifest[@"notes"] isKindOfClass:NSString.class] || [manifest[@"notes"] length] > 4096) { PackError(error, @"Pack manifest is incompatible or malformed"); return nil; }
    NSData *payloadBytes = PackBase64(envelope[@"payload"], self.envelopeLimit);
    if (!payloadBytes || ![PackSHA256(payloadBytes) isEqual:manifest[@"sha256"]]) { PackError(error, @"Pack payload hash is invalid"); return nil; }
    if (authenticated) *authenticated = manifest;
    NSDictionary *payload = PackJSON(payloadBytes);
    if (!PackKeys(payload, @[@"files"]) || ![payload[@"files"] isKindOfClass:NSDictionary.class]) { PackError(error, @"Pack payload has invalid fields"); return nil; }
    if (self.indexed) {
        NSDictionary *assets = self.recordingIndex ? PackRecordingIndex(payload) : PackShaderIndex(payload);
        if (!assets) { PackError(error, @"Shader index descriptors exceed their bounds or are malformed"); return nil; }
        return @{@"manifest": manifest, @"assets": assets};
    }
    NSDictionary *encoded = payload[@"files"];
    BOOL profiles = [_kind isEqual:@"profiles"], shaders = [_kind isEqual:@"shaders"], latest = [_kind isEqual:@"latest"], framings = [_kind isEqual:@"framings"];
    NSUInteger fileLimit = latest ? 4096 : framings ? 256 * 1024 : profiles ? 64 * 1024 : shaders ? HOST_SHADER_PACK_MAX_FILE_BYTES : HOST_RECORDING_PACK_MAX_FILE_BYTES;
    NSUInteger totalLimit = latest ? 4096 : framings ? 256 * 1024 : profiles ? 2 * 1024 * 1024 : shaders ? HOST_SHADER_PACK_MAX_TOTAL_BYTES : HOST_RECORDING_PACK_MAX_TOTAL_BYTES;
    if (!encoded.count || encoded.count > ((latest || framings) ? 1 : profiles ? 129 : shaders ? HOST_SHADER_PACK_MAX_MAPS : 160)) { PackError(error, @"Pack file count exceeds its limit"); return nil; }
    NSMutableDictionary *files = [NSMutableDictionary dictionary];
    NSUInteger total = 0;
    for (NSString *name in encoded) {
        BOOL catalogCompatibility = [_compatibility hasPrefix:@"benchmark-catalog-1:"];
        BOOL allowed = latest ? [name isEqual:@"latest-release.json"] : framings ? [name isEqual:@"map-framings.json"] : shaders ? (PackMatches(name, @"^[a-z0-9][a-z0-9_-]{0,62}\\.txt\\z")) : profiles ? ([name isEqual:@"hardware/catalog.toml"] || [name isEqual:@"hardware/revision.toml"] || (name.length < 64 && PackMatches(name, @"^[a-z0-9]+(-[a-z0-9]+)*\\.toml\\z") && ![name isEqual:@"device-profile.toml"])) :
            (PackMatches(name, @"^[a-z0-9][a-z0-9-]{0,47}\\.(input|actions|seeds|route|checks)\\z") ||
                (catalogCompatibility && [name isEqual:@"benchmark-catalog.json"]));
        NSData *file = allowed ? PackBase64(encoded[name], fileLimit) : nil;
        if (!file || file.length > totalLimit - total) { PackError(error, @"Pack file name, content, or size is invalid"); return nil; }
        total += file.length; files[name] = file;
    }
    return @{@"manifest": manifest, @"files": [files copy]};
}
- (NSDictionary *)generation:(NSString *)name { return [self generation:name refused:NULL]; }
/* `refused` is set when the files are just what the signed envelope says and this app does not take them: downloading them
   again would change nothing. Any other nil is a generation missing or damaged on disk. */
- (NSDictionary *)generation:(NSString *)name refused:(BOOL *)refused {
    if (![self generationName:name] || !name.length || !PackNode(_root, YES)) return nil;
    NSString *folder = [self generationPath:name];
    NSString *filesPath = [folder stringByAppendingPathComponent:@"files"];
    if (!PackNode(folder, YES) || !PackNode(filesPath, YES)) return nil;
    NSDictionary *manifest = nil;
    NSDictionary *pack = [self verifyEnvelope:PackRead([folder stringByAppendingPathComponent:@"envelope.json"], self.envelopeLimit) authenticated:&manifest error:NULL];
    if (!manifest || ![[NSString stringWithFormat:@"%@-%@", manifest[@"sequence"], manifest[@"sha256"]] isEqual:name]) return nil;
    if (!pack) { if (refused) *refused = YES; return nil; }
    NSMutableDictionary *files = [pack[@"files"] mutableCopy];
    if (pack[@"assets"] && self.recordingIndex) {
        // The signed hash covers the canonical archive of the files on disk, so any added, missing or altered file fails.
        files = [[self recordingFilesIn:filesPath matching:pack[@"assets"][PackArchiveName]] mutableCopy];
        if (!files) return nil;
    } else if (pack[@"assets"]) {
        files = [NSMutableDictionary dictionary];
        for (NSString *map in pack[@"assets"]) {
            NSArray *descriptor = pack[@"assets"][map];
            NSData *bytes = PackRead([filesPath stringByAppendingPathComponent:map], [descriptor[1] unsignedIntegerValue]);
            if (!PackShaderRaw(bytes, descriptor)) return nil;
            files[map] = bytes;
        }
    }
    NSMutableSet *expected = [NSMutableSet setWithArray:files.allKeys];
    if (files[@"hardware/catalog.toml"] || files[@"hardware/revision.toml"]) [expected addObject:@"hardware"];
    NSDirectoryEnumerator *enumerator = [NSFileManager.defaultManager enumeratorAtPath:filesPath];
    NSMutableSet *actual = [NSMutableSet set];
    for (NSString *relative in enumerator) {
        NSString *path = [filesPath stringByAppendingPathComponent:relative];
        if (![expected containsObject:relative] || !PackNode(path, [relative isEqual:@"hardware"])) return nil;
        [actual addObject:relative];
        if (files[relative] && ![PackRead(path, [files[relative] length]) isEqual:files[relative]]) return nil;
    }
    NSError *validationError = nil;
    if (![actual isEqualToSet:expected]) return nil;
    if (!_validator(filesPath, &validationError)) { if (refused) *refused = YES; return nil; }
    return pack;
}
- (void)selectBundled { _launchFolder = _bundled; _identity = [self bundledIdentity]; }
- (void)selectGeneration:(NSString *)name pack:(NSDictionary *)pack {
    _launchFolder = [[self generationPath:name] stringByAppendingPathComponent:@"files"];
    NSDictionary *manifest = pack[@"manifest"];
    _identity = @{@"kind": _kind, @"channel": _channel, @"compatibility": _compatibility, @"sequence": manifest[@"sequence"], @"sha256": manifest[@"sha256"], @"bundled": @NO};
}
- (void)quarantine:(NSString *)name state:(NSMutableDictionary *)state {
    uint64_t sequence = [[[name componentsSeparatedByString:@"-"] firstObject] longLongValue];
    state[@"quarantined"] = @(MAX(sequence, [state[@"quarantined"] unsignedLongLongValue]));
}
/* Names the generation last found damaged, until a launch reads it whole. */
- (NSString *)damagedPath { return [_root stringByAppendingPathComponent:@"damaged.txt"]; }
- (BOOL)wasDamaged:(NSString *)name {
    return [[NSString stringWithContentsOfFile:self.damagedPath encoding:NSUTF8StringEncoding error:NULL] isEqual:name];
}
/* Gives up a generation that generation: does not return: content this app refuses is quarantined; lost or damaged files
   are forgotten, so the next check downloads the sequence again. One found damaged a second time, with no launch between
   that read it whole, would most likely be so after every download: it is quarantined too. One whose envelope or folder the
   system purged does not count. Only the state dictionary changes; the caller saves it. */
- (void)dropGeneration:(NSString *)name state:(NSMutableDictionary *)state {
    BOOL refused = NO;
    if ([self generation:name refused:&refused]) return;
    BOOL damaged = !refused && [self generationIntact:name];
    if (damaged && [self wasDamaged:name]) {
        host_logf(HOST_LOG_WARN, "data-packs: %s snapshot %s is damaged again; it is not downloaded again", _kind.UTF8String, name.UTF8String);
        refused = YES;
    }
    if (refused) { [self quarantine:name state:state]; return; }
    if (damaged) [name writeToFile:self.damagedPath atomically:YES encoding:NSUTF8StringEncoding error:NULL];
    [self forgetGeneration:name state:state reason:damaged ? "its files are damaged" : "its files are missing"];
}
- (void)prune {
    NSMutableSet *keep = [NSMutableSet setWithObjects:_state[@"active"], _state[@"healthy"], _state[@"pending"], @"state.json", @"feed-validator.txt", @"refused-validator.txt", @"refused.txt", @"damaged.txt", @"trials.txt", nil];
    [keep unionSet:_menuGenerations ?: [NSSet set]];
    for (NSString *name in [NSFileManager.defaultManager contentsOfDirectoryAtPath:_root error:NULL]) {
        if (![keep containsObject:name] && ([self generationName:name] || PackStaleStage(name))) [NSFileManager.defaultManager removeItemAtPath:[self generationPath:name] error:NULL];
    }
}
/* The snapshot on trial and how many launches it has been given ("name count"). It is written before the state that
   starts the trial. A trial without a note was started by a version that kept none: that was its first launch. */
- (NSString *)trialsPath { return [_root stringByAppendingPathComponent:@"trials.txt"]; }
- (NSInteger)trialLaunches:(NSString *)name {
    NSArray<NSString *> *note = [[NSString stringWithContentsOfFile:self.trialsPath encoding:NSUTF8StringEncoding error:NULL] componentsSeparatedByString:@" "];
    return note.count == 2 && [note[0] isEqual:name] ? MAX(1, note[1].integerValue) : 1;
}
- (BOOL)trialGivenUp:(NSDictionary *)state {
    return [state[@"trial"] boolValue] && !PackTrialIsOurs(_root) && [self trialLaunches:state[@"active"]] >= PackTrialLaunches;
}
/* Counts the launch about to run name on trial; state is the one before the caller changes it. NO if it cannot be
   counted: the caller then runs the bundled files, or a snapshot that never works would be tried without end. */
- (BOOL)countTrial:(NSString *)name state:(NSDictionary *)state {
    BOOL again = [state[@"trial"] boolValue] && [state[@"active"] isEqual:name];
    if (again && PackTrialIsOurs(_root)) return YES;
    NSInteger launches = again ? [self trialLaunches:name] + 1 : 1;
    return [[NSString stringWithFormat:@"%@ %ld", name, (long)launches] writeToFile:self.trialsPath atomically:YES encoding:NSUTF8StringEncoding error:NULL];
}
/* What earlier launches left: a trial that used up its launches is quarantined, and an active snapshot that does not
   load gives way to the healthy one, then to the bundled files. Returns the active snapshot's pack. Only the state
   dictionary changes; the caller saves it. */
- (NSDictionary *)settleActive:(NSMutableDictionary *)state {
    if ([self trialGivenUp:state]) {
        host_logf(HOST_LOG_WARN, "data-packs: %s snapshot %s is given up after %d launches that did not finish loading", _kind.UTF8String, [state[@"active"] UTF8String], PackTrialLaunches);
        [self quarantine:state[@"active"] state:state];
        state[@"active"] = state[@"healthy"]; state[@"trial"] = @NO;
    }
    for (int tries = 0; tries < 2 && [state[@"active"] length]; ++tries) {
        NSString *active = state[@"active"];
        NSDictionary *pack = [self generation:active];
        if (pack) return pack;
        [self dropGeneration:active state:state];
        if ([state[@"healthy"] isEqual:active]) state[@"healthy"] = @"";
        state[@"active"] = state[@"healthy"]; state[@"trial"] = @NO;
    }
    return nil;
}
- (NSString *)beginLaunch { @synchronized(self) {
    if (_launchStarted) {
        if (![_identity[@"bundled"] boolValue] && ![self generation:_state[@"active"]]) [self selectBundled];
        return [_launchFolder copy];
    }
    _launchStarted = YES;
    if (!_stateValid) return [_launchFolder copy];
    NSMutableDictionary *next = [_state mutableCopy];
    NSDictionary *activePack = [self settleActive:next];
    NSString *active = next[@"active"];
    BOOL counted = YES;
    NSString *pending = next[@"pending"];
    if (pending.length) {
        NSDictionary *candidate = [self generation:pending];
        if (candidate && [candidate[@"manifest"][@"sequence"] unsignedLongLongValue] > [next[@"quarantined"] unsignedLongLongValue]) {
            counted = [self countTrial:pending state:next];
            active = pending; activePack = candidate;
            next[@"active"] = pending; next[@"trial"] = @YES;
        } else if (!candidate) [self dropGeneration:pending state:next];
        next[@"pending"] = @"";
    }
    // A trial an earlier launch did not finish is given another.
    if ([next[@"trial"] boolValue] && ![active isEqual:pending]) counted = [self countTrial:active state:next];
    if (!counted || ![self writeState:next error:NULL]) { [self selectBundled]; return [_launchFolder copy]; }
    if ([next[@"trial"] boolValue]) PackNoteTrial(_root);
    if (activePack) [self selectGeneration:active pack:activePack]; else [self selectBundled];
    if (activePack && [self wasDamaged:active]) [NSFileManager.defaultManager removeItemAtPath:self.damagedPath error:NULL];
    [self prune];
    return [_launchFolder copy];
} }
- (NSDictionary *)menuSnapshot { @synchronized(self) {
    // Settle what earlier launches left once, but do not start a new trial for a menu candidate.
    if (!_menuPrepared && !_launchStarted && _stateValid) {
        NSMutableDictionary *next = [_state mutableCopy];
        [self settleActive:next];
        if (![self writeState:next error:NULL]) return @{@"folder": _bundled, @"metadata": [self bundledIdentity]};
    }
    _menuPrepared = YES;
    NSString *name = _state[@"pending"];
    NSDictionary *pack = _stateValid && name.length ? [self generation:name] : nil;
    if (!pack || [pack[@"manifest"][@"sequence"] unsignedLongLongValue] <= [_state[@"quarantined"] unsignedLongLongValue]) {
        if (_stateValid && name.length) {
            NSMutableDictionary *next = [_state mutableCopy];
            if (!pack) [self dropGeneration:name state:next];
            next[@"pending"] = @"";
            [self writeState:next error:NULL];
        }
        name = _state[@"active"];
        pack = _stateValid && name.length ? [self generation:name] : nil;
    }
    if (!pack) return @{@"folder": _bundled, @"metadata": [self bundledIdentity]};
    if (!_menuGenerations) _menuGenerations = [NSMutableSet set];
    // A published candidate may be selected while another download is staging.
    [_menuGenerations addObject:name];
    NSDictionary *manifest = pack[@"manifest"];
    return @{@"folder": [[self generationPath:name] stringByAppendingPathComponent:@"files"],
        @"metadata": @{@"kind": _kind, @"channel": _channel, @"compatibility": _compatibility,
            @"sequence": manifest[@"sequence"], @"sha256": manifest[@"sha256"], @"bundled": @NO}};
} }
- (void)retainMenuFolder:(NSString *)folder { @synchronized(self) {
    NSString *name = folder.stringByDeletingLastPathComponent.lastPathComponent;
    BOOL retained = [_menuGenerations containsObject:name] && [folder isEqual:[[self generationPath:name] stringByAppendingPathComponent:@"files"]];
    _menuGenerations = retained ? [NSMutableSet setWithObject:name] : [NSMutableSet set];
    if (_stateValid) [self prune];
} }
- (void)selectMenuFolder:(NSString *)folder { @synchronized(self) {
    _launchStarted = YES;
    if ([folder isEqual:_bundled]) { [self selectBundled]; [self retainMenuFolder:folder]; return; }
    NSString *name = folder.stringByDeletingLastPathComponent.lastPathComponent;
    if (!_stateValid || ![_menuGenerations containsObject:name] || ![folder isEqual:[[self generationPath:name] stringByAppendingPathComponent:@"files"]]) { [self selectBundled]; return; }
    NSDictionary *pack = [self generation:name];
    if (!pack) { [self selectBundled]; return; }
    NSMutableDictionary *next = [_state mutableCopy];
    BOOL counted = [name isEqual:next[@"healthy"]] || [self countTrial:name state:next];
    next[@"active"] = name;
    // A boolean, as loadState requires: @(!x) is an integer NSNumber, and a state holding one is unreadable at the next
    // start, which then starts the store over (losing the snapshot and the crash rollback).
    next[@"trial"] = [name isEqual:next[@"healthy"]] ? @NO : @YES;
    if ([name isEqual:next[@"pending"]]) next[@"pending"] = @"";
    if (counted && [self writeState:next error:NULL]) { [self selectGeneration:name pack:pack]; if ([next[@"trial"] boolValue]) PackNoteTrial(_root); }
    else {
        host_logf(HOST_LOG_WARN, "data-packs: %s selected snapshot trial could not be persisted", _kind.UTF8String);
        [self selectBundled];
    }
    [self retainMenuFolder:folder];
} }
- (void)markHealthy { @synchronized(self) {
    if (!_stateValid || !_launchStarted || [_identity[@"bundled"] boolValue] || ![_state[@"trial"] boolValue] || ![self generation:_state[@"active"]]) return;
    NSMutableDictionary *next = [_state mutableCopy];
    next[@"healthy"] = next[@"active"]; next[@"trial"] = @NO;
    if ([self writeState:next error:NULL]) {
        host_logf(HOST_LOG_INFO, "data-packs: %s snapshot %llu is healthy", _kind.UTF8String,
            [_identity[@"sequence"] unsignedLongLongValue]);
        [NSFileManager.defaultManager removeItemAtPath:self.trialsPath error:NULL];
        [self prune];
    }
} }
- (NSString *)refusedPath { return [_root stringByAppendingPathComponent:@"refused.txt"]; }
/* Whether an authenticated envelope's sequence is used up. A sequence at or under the quarantine mark is. Above it, one
   at or under "highest" is used up only when a snapshot that new is installed, or when this exact envelope (sequence
   and payload hash, in refused.txt) was refused for its content. A sequence marked seen with nothing installed (0.6.3's
   two stores each reading the other's half-written stage as invalid) is taken again. */
- (BOOL)sequenceUsed:(NSDictionary *)manifest {
    uint64_t sequence = [manifest[@"sequence"] unsignedLongLongValue];
    if (sequence <= [_state[@"quarantined"] unsignedLongLongValue]) return YES;
    if (sequence > [_state[@"highest"] unsignedLongLongValue]) return NO;
    for (NSString *field in @[@"active", @"healthy", @"pending"]) {
        NSString *name = _state[field];
        if (name.length && (uint64_t)[[[name componentsSeparatedByString:@"-"] firstObject] longLongValue] >= sequence && [self generationIntact:name]) return YES;
    }
    NSString *refused = [NSString stringWithContentsOfFile:self.refusedPath encoding:NSUTF8StringEncoding error:NULL];
    return [refused isEqual:[NSString stringWithFormat:@"%llu %@\n", sequence, manifest[@"sha256"]]];
}
- (void)rejectManifest:(NSDictionary *)manifest {
    uint64_t sequence = [manifest[@"sequence"] unsignedLongLongValue];
    // This envelope is not downloaded again; a different one at the same sequence would be.
    [[NSString stringWithFormat:@"%llu %@\n", sequence, manifest[@"sha256"]] writeToFile:self.refusedPath atomically:YES encoding:NSUTF8StringEncoding error:NULL];
    if (sequence <= [_state[@"highest"] unsignedLongLongValue]) return;
    NSMutableDictionary *next = [_state mutableCopy];
    // Only the sequence is used up: raising the quarantine mark too would also refuse a valid pack already staged.
    next[@"highest"] = @(sequence);
    if ([self writeState:next error:NULL]) [self prune];
}
// The files of a recording folder if, packed canonically, they match the descriptor's raw hash and size; else nil.
- (NSDictionary *)recordingFilesIn:(NSString *)folder matching:(NSArray *)descriptor {
    if (!PackNode(folder, YES)) return nil;
    NSMutableDictionary *files = [NSMutableDictionary dictionary];
    NSUInteger total = 0;
    for (NSString *name in [NSFileManager.defaultManager contentsOfDirectoryAtPath:folder error:NULL]) {
        if (!PackRecordingFileName(name) || files.count >= HOST_RECORDING_PACK_MAX_FILES) return nil;
        NSData *bytes = PackRead([folder stringByAppendingPathComponent:name], HOST_RECORDING_PACK_MAX_FILE_BYTES);
        if (!bytes.length || bytes.length > PackArchiveMaxRaw - total) return nil;
        total += bytes.length; files[name] = bytes;
    }
    return files.count && PackShaderRaw(PackArchiveBuild(files), descriptor) ? files : nil;
}
- (NSDictionary *)cachedRecordingFiles:(NSArray *)descriptor {
    for (NSString *field in @[@"active", @"healthy", @"pending"]) {
        NSString *name = _state[field];
        if (!name.length || !PackNode([self generationPath:name], YES)) continue;
        NSDictionary *files = [self recordingFilesIn:[[self generationPath:name] stringByAppendingPathComponent:@"files"] matching:descriptor];
        if (files) return files;
    }
    return nil;
}
- (NSData *)cachedShaderMap:(NSString *)map descriptor:(NSArray *)descriptor {
    for (NSString *field in @[@"active", @"healthy", @"pending"]) {
        NSString *name = _state[field];
        if (!name.length) continue;
        NSString *folder = [[self generationPath:name] stringByAppendingPathComponent:@"files"];
        if (!PackNode([self generationPath:name], YES) || !PackNode(folder, YES)) continue;
        NSData *raw = PackRead([folder stringByAppendingPathComponent:map], [descriptor[1] unsignedIntegerValue]);
        if (PackShaderRaw(raw, descriptor)) return raw;
    }
    return nil;
}
- (BOOL)stageEnvelope:(NSData *)data error:(NSError **)error { return [self stageEnvelope:data authenticated:NULL error:error]; }
- (BOOL)stageEnvelope:(NSData *)data authenticated:(NSDictionary **)manifest error:(NSError **)error { @synchronized(self) {
    if (!_stateValid && ![self openStore]) return PackError(error, @"Pack state is unavailable or malformed");
    NSDictionary *authenticated = nil;
    NSDictionary *pack = [self verifyEnvelope:data authenticated:&authenticated error:error];
    if (manifest) *manifest = authenticated;
    if (!pack) {
        if (authenticated) [self rejectManifest:authenticated];
        return NO;
    }
    NSMutableDictionary *files = [pack[@"files"] mutableCopy];
    if (_supersededCheck && !pack[@"assets"] && _supersededCheck(files)) {
        // Authenticated but older than the bundled data. Its sequence stays unused: the check runs before the sequence
        // check at every download anyway, and an app bundling older data (a downgrade, or a build whose bundle is
        // fixed) sharing this cache must still be able to take the same envelope.
        self.lastFeedSuperseded = YES;
        return PackError(error, @"Pack is older than the bundled data");
    }
    if (pack[@"assets"] && self.recordingIndex) {
        files = [[self cachedRecordingFiles:pack[@"assets"][PackArchiveName]] mutableCopy];
        if (!files) return PackError(error, @"Recording index requires a missing archive download");
    } else if (pack[@"assets"]) {
        files = [NSMutableDictionary dictionary];
        for (NSString *map in pack[@"assets"]) {
            NSData *raw = [self cachedShaderMap:map descriptor:pack[@"assets"][map]];
            if (!raw) return PackError(error, @"Shader index requires a missing map download");
            files[map] = raw;
        }
    }
    return [self stageVerifiedEnvelope:data pack:pack files:files error:error];
} }
- (BOOL)stageVerifiedEnvelope:(NSData *)data pack:(NSDictionary *)pack files:(NSDictionary *)files error:(NSError **)error {
    NSDictionary *manifest = pack[@"manifest"];
    if ([self sequenceUsed:manifest]) return PackError(error, @"Pack sequence was already seen");
    NSString *name = [NSString stringWithFormat:@"%@-%@", manifest[@"sequence"], manifest[@"sha256"]];
    NSString *temporary = [self generationPath:[PackStagePrefix() stringByAppendingString:NSUUID.UUID.UUIDString]];
    NSString *filesPath = [temporary stringByAppendingPathComponent:@"files"];
    NSFileManager *manager = NSFileManager.defaultManager;
    if (![self ensureRoot:error] || ![manager createDirectoryAtPath:filesPath withIntermediateDirectories:YES attributes:nil error:error]) return NO;
    BOOL success = NO;
    @try {
        for (NSString *file in files) {
            NSString *path = [filesPath stringByAppendingPathComponent:file];
            if (![manager createDirectoryAtPath:path.stringByDeletingLastPathComponent withIntermediateDirectories:YES attributes:nil error:error] || ![files[file] writeToFile:path options:NSDataWritingWithoutOverwriting error:error]) return NO;
        }
        NSError *validationError = nil;
        if (!_validator(filesPath, &validationError)) {
            [self rejectManifest:manifest];
            if (error) *error = validationError ?: [NSError errorWithDomain:@"VISRDataPack" code:2 userInfo:@{NSLocalizedDescriptionKey: @"Pack snapshot validation failed"}];
            return NO;
        }
        if (![data writeToFile:[temporary stringByAppendingPathComponent:@"envelope.json"] options:NSDataWritingWithoutOverwriting error:error]) return NO;
        NSData *metadata = [NSJSONSerialization dataWithJSONObject:manifest options:0 error:error];
        if (!metadata || ![metadata writeToFile:[temporary stringByAppendingPathComponent:@"metadata.json"] options:NSDataWritingWithoutOverwriting error:error]) return NO;
        // A rename publishes the complete generation before the atomic state update. A generation is named by its
        // sequence and payload hash, so one already there and intact is this same snapshot (its state write was lost,
        // or an older build had a second store on this root stage it): it is kept. Anything else there is replaced.
        NSString *destination = [self generationPath:name];
        struct stat existing;
        if (lstat(destination.fileSystemRepresentation, &existing) == 0) {
            if ([self generation:name]) [manager removeItemAtPath:temporary error:NULL];
            else if (![manager removeItemAtPath:destination error:error] || ![manager moveItemAtPath:temporary toPath:destination error:error]) return NO;
        } else if (![manager moveItemAtPath:temporary toPath:destination error:error]) return NO;
        NSMutableDictionary *next = [_state mutableCopy];
        next[@"highest"] = @(MAX([manifest[@"sequence"] unsignedLongLongValue], [_state[@"highest"] unsignedLongLongValue])); next[@"pending"] = name;
        if (![self writeState:next error:error]) { [manager removeItemAtPath:destination error:NULL]; return NO; }
        success = YES; [self prune];
        [NSNotificationCenter.defaultCenter postNotificationName:HostDataPackSnapshotStagedNotification object:self];
        return YES;
    } @finally {
        if (!success) [manager removeItemAtPath:temporary error:NULL];
    }
}
- (void)visitPendingSnapshot:(void (^)(NSString *, NSDictionary *))visitor { @synchronized(self) {
    if (![_kind isEqual:@"profiles"] || !_stateValid || !_launchStarted) return;
    NSString *name = _state[@"pending"];
    if (!name.length) { visitor([_launchFolder copy], [_identity copy]); return; }
    NSDictionary *pack = [self generation:name];
    if (!pack || [pack[@"manifest"][@"sequence"] unsignedLongLongValue] <= [_state[@"quarantined"] unsignedLongLongValue]) return;
    NSDictionary *manifest = pack[@"manifest"];
    NSDictionary *snapshotIdentity = @{@"kind": _kind, @"channel": _channel, @"compatibility": _compatibility,
        @"sequence": manifest[@"sequence"], @"sha256": manifest[@"sha256"], @"bundled": @NO};
    visitor([[self generationPath:name] stringByAppendingPathComponent:@"files"], snapshotIdentity);
} }
- (NSDictionary *)metadata { @synchronized(self) { return [_identity copy]; } }
// The file holds the sequence of the last accepted envelope, a newline, then its ETag. It applies only while that
// sequence is still the highest seen and a snapshot is installed, so a store that started over asks for the full feed.
- (NSString *)validatorPath { return [_root stringByAppendingPathComponent:@"feed-validator.txt"]; }
- (NSString *)savedValidator {
    NSString *text = [NSString stringWithContentsOfFile:self.validatorPath encoding:NSUTF8StringEncoding error:NULL];
    NSArray *parts = [text componentsSeparatedByString:@"\n"];
    // A snapshot named by the state but gone from disk is not installed: asking for a 304 then would leave nothing to use.
    NSString *installedName = [_state[@"pending"] length] ? _state[@"pending"] : _state[@"active"];
    BOOL installed = [installedName length] && [self generationIntact:installedName];
    return parts.count == 2 && installed && [parts[0] isEqual:[_state[@"highest"] stringValue]] ? parts[1] : nil;
}
// A signed feed that cannot be used (refused for its content, or already seen) stays unusable until it changes. The file
// holds its sequence, payload hash and ETag, a line each. It applies only while that exact envelope is used up, so a
// store that started over asks for the full feed.
- (NSString *)refusedValidatorPath { return [_root stringByAppendingPathComponent:@"refused-validator.txt"]; }
- (NSString *)refusedValidator {
    NSString *text = [NSString stringWithContentsOfFile:self.refusedValidatorPath encoding:NSUTF8StringEncoding error:NULL];
    NSArray *parts = [text componentsSeparatedByString:@"\n"];
    if (parts.count != 3 || !PackMatches(parts[0], @"^[0-9]{1,16}\\z")) return nil;
    return [self sequenceUsed:@{@"sequence": @([parts[0] longLongValue]), @"sha256": parts[1]}] ? parts[2] : nil;
}
- (void)checkForUpdateAtURL:(NSURL *)url { [self checkForUpdateAtURL:url completion:nil]; }
- (void)checkForUpdateAtURL:(NSURL *)url completion:(void (^)(BOOL))completion { @synchronized(self) {
    if (!_stateValid && !_session) [self openStore];
    if (_session && completion) {
        if (!_joinedCompletions) _joinedCompletions = [NSMutableArray array];
        [_joinedCompletions addObject:[completion copy]];
        return;
    }
    if (!_stateValid || _session || ![url.scheme.lowercaseString isEqual:@"https"] || !url.host.length || url.user || url.password || url.query || url.fragment) {
        if (completion) dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{ completion(NO); });
        return;
    }
    // Every launch checks. The request is cheap when the feed is unchanged: it carries the validator saved with the
    // last accepted envelope, and a 304 answer stops there.
    NSMutableDictionary *next = [_state mutableCopy]; next[@"last_check"] = @(NSDate.date.timeIntervalSince1970);
    if (![self writeState:next error:NULL]) {
        if (completion) dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{ completion(NO); });
        return;
    }
    _updateCompletion = [completion copy]; _notModified = NO; self.lastFeedStatus = 0; self.lastFeedSuperseded = NO; _statusRefused = NO;
    _feedManifest = nil; _refusedUnchanged = NO;
    NSURLSessionConfiguration *configuration = NSURLSessionConfiguration.ephemeralSessionConfiguration;
    configuration.requestCachePolicy = NSURLRequestReloadIgnoringLocalCacheData;
    configuration.URLCache = nil; configuration.HTTPCookieStorage = nil; configuration.URLCredentialStorage = nil;
    configuration.HTTPShouldSetCookies = NO; configuration.HTTPAdditionalHeaders = @{}; configuration.timeoutIntervalForRequest = [_kind isEqual:@"recordings"] ? 20 : 10;
    configuration.timeoutIntervalForResource = [HostDataPackStore resourceTimeoutForKind:_kind]; self.resourceTimeout = configuration.timeoutIntervalForResource;
    self.downloadReceived = 0; self.downloadExpected = 0;
    configuration.waitsForConnectivity = NO;
    _feedURL = url; _transferBytes = 0; _indexEnvelope = nil; _indexPack = nil; _mapFiles = nil; _mapName = nil;
    _download = [NSMutableData data]; _responseAccepted = NO; _responseValidator = nil;
    _session = [NSURLSession sessionWithConfiguration:configuration delegate:self delegateQueue:nil];
    NSMutableURLRequest *request = [NSMutableURLRequest requestWithURL:url];
    [request setValue:@"application/json" forHTTPHeaderField:@"Accept"];
    // The refused feed is the newer answer of the two.
    NSString *validator = [self refusedValidator];
    _askedRefused = validator.length > 0;
    if (!_askedRefused) validator = [self savedValidator];
    if (validator.length) [request setValue:validator forHTTPHeaderField:@"If-None-Match"];
    [[_session dataTaskWithRequest:request] resume];
} }
- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task didReceiveChallenge:(NSURLAuthenticationChallenge *)challenge completionHandler:(void (^)(NSURLSessionAuthChallengeDisposition, NSURLCredential * _Nullable))completionHandler {
    completionHandler([challenge.protectionSpace.authenticationMethod isEqual:NSURLAuthenticationMethodServerTrust] ? NSURLSessionAuthChallengePerformDefaultHandling : NSURLSessionAuthChallengeCancelAuthenticationChallenge, nil);
}
- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task willPerformHTTPRedirection:(NSHTTPURLResponse *)response newRequest:(NSURLRequest *)request completionHandler:(void (^)(NSURLRequest * _Nullable))completionHandler {
    // Refuse every redirect, including same-host redirects, to keep the endpoint fixed.
    completionHandler(nil);
    [task cancel];
}
- (NSUInteger)downloadLimit { return _mapName ? [_indexPack[@"assets"][_mapName][3] unsignedIntegerValue] : self.envelopeLimit; }
/* An asset is named by the hash of its bytes, so one that arrived damaged is most likely damaged where it is served, and
   the launch menu checks the feed every minute: after two damaged downloads it is not fetched again in this run. */
- (void)assetDamaged:(NSString *)name {
    if (!_damagedAssets) _damagedAssets = [NSCountedSet set];
    [_damagedAssets addObject:_indexPack[@"assets"][name][2]];
}
- (BOOL)assetGivenUp:(NSString *)name { return [_damagedAssets countForObject:_indexPack[@"assets"][name][2]] >= 2; }
- (BOOL)nextRecordingArchive {
    NSArray *descriptor = _indexPack[@"assets"][PackArchiveName];
    NSDictionary *cached = [self cachedRecordingFiles:descriptor];
    if (cached) { [_mapFiles setDictionary:cached]; _mapName = nil; return NO; }
    if ([self assetGivenUp:PackArchiveName]) { _indexPack = nil; return NO; }
    _mapName = PackArchiveName; _download = [NSMutableData data]; _responseAccepted = NO;
    NSURL *url = [[[_feedURL URLByDeletingLastPathComponent] URLByAppendingPathComponent:@"recording-blobs"]
        URLByAppendingPathComponent:[descriptor[2] stringByAppendingString:@".xz"]];
    NSMutableURLRequest *request = [NSMutableURLRequest requestWithURL:url];
    [request setValue:@"application/octet-stream" forHTTPHeaderField:@"Accept"];
    [[_session dataTaskWithRequest:request] resume];
    return YES;
}
- (BOOL)nextShaderMap {
    if (self.recordingIndex) return [self nextRecordingArchive];
    // An update that still needs a given-up map cannot be staged: it is dropped before any of its maps is requested.
    for (NSString *map in _indexPack[@"assets"])
        if (!_mapFiles[map] && [self assetGivenUp:map] && ![self cachedShaderMap:map descriptor:_indexPack[@"assets"][map]]) { _indexPack = nil; return NO; }
    for (NSString *map in [[_indexPack[@"assets"] allKeys] sortedArrayUsingSelector:@selector(compare:)]) {
        if (_mapFiles[map]) continue;
        NSArray *descriptor = _indexPack[@"assets"][map];
        NSData *cached = [self cachedShaderMap:map descriptor:descriptor];
        if (cached) { _mapFiles[map] = cached; continue; }
        _mapName = map; _download = [NSMutableData data]; _responseAccepted = NO;
        NSURL *url = [[[_feedURL URLByDeletingLastPathComponent] URLByAppendingPathComponent:@"shader-maps"]
            URLByAppendingPathComponent:[descriptor[2] stringByAppendingString:@".zlib"]];
        // Construct a fresh request: no feed validators, credentials or headers carry over.
        NSMutableURLRequest *request = [NSMutableURLRequest requestWithURL:url];
        [request setValue:@"application/octet-stream" forHTTPHeaderField:@"Accept"];
        [[_session dataTaskWithRequest:request] resume];
        return YES;
    }
    _mapName = nil;
    return NO;
}
- (void)URLSession:(NSURLSession *)session dataTask:(NSURLSessionDataTask *)task didReceiveResponse:(NSURLResponse *)response completionHandler:(void (^)(NSURLSessionResponseDisposition))completionHandler { @synchronized(self) {
    NSInteger status = [response isKindOfClass:NSHTTPURLResponse.class] ? [(NSHTTPURLResponse *)response statusCode] : 0;
    _refusedUnchanged = !_mapName && status == 304 && _askedRefused;
    _notModified = !_mapName && status == 304 && !_askedRefused && [self savedValidator].length;
    NSString *etag = status == 200 ? [(NSHTTPURLResponse *)response valueForHTTPHeaderField:@"ETag"] : nil;
    if (!_mapName) _responseValidator = etag.length && etag.length <= 256 && PackMatches(etag, @"^(W/)?\"[\\x21\\x23-\\x7e]*\"\\z") ? etag : nil;
    if (!_mapName) self.lastFeedStatus = status;
    if (status != 200 && status != 304) {
        // The cancel below then ends the task; its error says nothing more than this line.
        _statusRefused = YES;
        host_logf(HOST_LOG_WARN, "data-packs: %s feed answered HTTP %ld for %s; keeping the current snapshot", _kind.UTF8String, (long)status, response.URL.absoluteString.UTF8String ?: "?");
    }
    _responseAccepted = status == 200 && (response.expectedContentLength < 0 || (uint64_t)response.expectedContentLength <= self.downloadLimit);
    completionHandler(_responseAccepted ? NSURLSessionResponseAllow : NSURLSessionResponseCancel);
} }
- (void)URLSession:(NSURLSession *)session dataTask:(NSURLSessionDataTask *)task didReceiveData:(NSData *)data { @synchronized(self) {
    NSUInteger totalLimit = self.recordingIndex ? HOST_SHADER_PACK_MAX_INDEX_BYTES + PackArchiveMaxCompressed : self.shaderIndex ? HOST_SHADER_PACK_MAX_INDEX_BYTES + HOST_SHADER_PACK_MAX_COMPRESSED_TOTAL_BYTES : self.envelopeLimit;
    if (!_responseAccepted || data.length > self.downloadLimit - _download.length || data.length > totalLimit - _transferBytes) {
        if (_responseAccepted && _mapName && _indexPack) [self assetDamaged:_mapName];
        _responseAccepted = NO; [_download setLength:0]; [task cancel]; return;
    }
    _transferBytes += data.length; [_download appendData:data];
    if (!_mapName || self.recordingIndex) {
        int64_t expected = task.countOfBytesExpectedToReceive, received = task.countOfBytesReceived;
        self.downloadExpected = expected > 0 ? (uint64_t)expected : 0;
        self.downloadReceived = received > 0 ? (uint64_t)received : _transferBytes;
    }
} }
- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task didCompleteWithError:(NSError *)error { @synchronized(self) {
    (void)task;
    NSError *stageError = nil;
    BOOL staged = NO;
    if (error && !_notModified && !_refusedUnchanged && !_statusRefused) host_logf(HOST_LOG_WARN, "data-packs: %s feed check ended, keeping the current snapshot: " HOST_LOG_FAILURE,
        _kind.UTF8String, HOST_LOG_FAILURE_OF(error));
    else if (!error && _responseAccepted) @autoreleasepool {
        if (self.indexed) {
            BOOL archiveDone = NO;
            if (!_indexPack) {
                NSDictionary *authenticated = nil;
                _indexPack = [self verifyEnvelope:_download authenticated:&authenticated error:&stageError];
                _feedManifest = authenticated;
                if (!_indexPack && authenticated) [self rejectManifest:authenticated];
                if (_indexPack && [self sequenceUsed:_indexPack[@"manifest"]]) {
                    _indexPack = nil; PackError(&stageError, @"Pack sequence was already seen");
                }
                if (_indexPack) { _indexEnvelope = _download; _mapFiles = [NSMutableDictionary dictionary]; }
            } else if (self.recordingIndex) {
                NSDictionary *expanded = PackArchiveExpand(_download, _indexPack[@"assets"][_mapName]);
                if (expanded) { [_mapFiles setDictionary:expanded]; archiveDone = YES; _mapName = nil; }
                else { [self assetDamaged:_mapName]; _indexPack = nil; PackError(&stageError, @"Recording archive stream, hash, size or contents are invalid"); }
            } else {
                NSData *raw = PackShaderInflate(_download, _indexPack[@"assets"][_mapName]);
                if (raw) _mapFiles[_mapName] = raw;
                else { [self assetDamaged:_mapName]; _indexPack = nil; PackError(&stageError, @"Shader download stream, hash or size is invalid"); }
            }
            if (_indexPack) {
                if (!archiveDone && [self nextShaderMap]) return;
                if (_indexPack) staged = [self stageVerifiedEnvelope:_indexEnvelope pack:_indexPack files:_mapFiles error:&stageError];
                else PackError(&stageError, @"A file it needs arrived damaged twice and is not downloaded again in this run");
            }
        } else {
            NSDictionary *authenticated = nil;
            staged = [self stageEnvelope:_download authenticated:&authenticated error:&stageError];
            _feedManifest = authenticated;
        }
        if (staged) {
            [NSFileManager.defaultManager removeItemAtPath:self.refusedValidatorPath error:NULL];
            if (_responseValidator) [[NSString stringWithFormat:@"%@\n%@", _state[@"highest"], _responseValidator] writeToFile:self.validatorPath atomically:YES encoding:NSUTF8StringEncoding error:NULL];
        } else {
            host_logf(HOST_LOG_WARN, "data-packs: %s feed not staged, keeping the current snapshot: " HOST_LOG_FAILURE,
                _kind.UTF8String, HOST_LOG_FAILURE_OF(stageError));
            // A superseded pack is left out: its sequence stays unused, and its caller needs that answer at every check.
            if (_responseValidator && _feedManifest && !self.lastFeedSuperseded && [self sequenceUsed:_feedManifest])
                [[NSString stringWithFormat:@"%@\n%@\n%@", _feedManifest[@"sequence"], _feedManifest[@"sha256"], _responseValidator] writeToFile:self.refusedValidatorPath atomically:YES encoding:NSUTF8StringEncoding error:NULL];
        }
    }
    self.downloadReceived = 0; self.downloadExpected = 0;
    NSMutableArray<void (^)(BOOL)> *completions = [NSMutableArray array];
    if (_updateCompletion) [completions addObject:_updateCompletion];
    if (_joinedCompletions) [completions addObjectsFromArray:_joinedCompletions];
    BOOL success = staged || _notModified;
    _updateCompletion = nil; _joinedCompletions = nil;
    for (void (^completion)(BOOL) in completions) dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{ completion(success); });
    _download = nil; _session = nil; _indexEnvelope = nil; _indexPack = nil; _mapFiles = nil; _mapName = nil; _feedURL = nil; _feedManifest = nil;
    [session finishTasksAndInvalidate];
} }
@end

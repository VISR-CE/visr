#import "host_benchmark_outbox.h"
#import <CommonCrypto/CommonDigest.h>
#include <fcntl.h>
#include <unistd.h>

static BOOL sync_file(NSString *path) {
    int fd=open(path.fileSystemRepresentation,O_RDONLY);
    if(fd<0)return NO;
    int result=fsync(fd); close(fd); return result==0;
}
NSString *host_typed_outbox_store(NSString *folder, NSData *report, NSString *prefix, HostOutboxValidator validate, NSError **error) {
    id parsed=report ? [NSJSONSerialization JSONObjectWithData:report options:0 error:error] : nil;
    if(![parsed isKindOfClass:NSDictionary.class] || !validate || !validate(parsed) ||
        ![@[@"benchmark", @"shader", @"perf"] containsObject:prefix])return nil;
    if(![NSFileManager.defaultManager createDirectoryAtPath:folder withIntermediateDirectories:YES attributes:nil error:error])return nil;
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(report.bytes,(CC_LONG)report.length,digest);
    NSMutableString *name=[NSMutableString stringWithFormat:@"%@-",prefix];
    for(size_t i=0;i<sizeof(digest);i++)[name appendFormat:@"%02x",digest[i]];
    NSString *path=[folder stringByAppendingPathComponent:[name stringByAppendingPathExtension:@"json"]];
    if([NSFileManager.defaultManager fileExistsAtPath:path])
        return [[NSData dataWithContentsOfFile:path] isEqual:report] ? path : nil;
    if(![report writeToFile:path options:NSDataWritingAtomic error:error] || !sync_file(path) || !sync_file(folder))return nil;
    return path;
}
/* the reports named with this prefix and extension, in name order */
static NSArray<NSString *> *outbox_files(NSString *folder, NSString *prefix, NSString *extension) {
    NSMutableArray *files=[NSMutableArray array];
    NSArray *names=[NSFileManager.defaultManager contentsOfDirectoryAtPath:folder error:nil];
    for(NSString *name in [names sortedArrayUsingSelector:@selector(compare:)])
        if([name hasPrefix:[prefix stringByAppendingString:@"-"]] && [name hasSuffix:extension])
            [files addObject:[folder stringByAppendingPathComponent:name]];
    return files;
}
NSArray<NSString *> *host_typed_outbox_pending(NSString *folder, NSString *prefix) {
    NSMutableArray *pending=[NSMutableArray array];
    for(NSString *path in outbox_files(folder,prefix,@".json"))
        if(![NSFileManager.defaultManager fileExistsAtPath:[path stringByAppendingPathExtension:@"sent"]] &&
            ![NSFileManager.defaultManager fileExistsAtPath:[path stringByAppendingPathExtension:@"damaged"]])
            [pending addObject:path];
    return pending;
}
NSArray<NSString *> *host_typed_outbox_damaged(NSString *folder, NSString *prefix) {
    NSMutableArray *damaged=[NSMutableArray array];
    for(NSString *note in outbox_files(folder,prefix,@".json.damaged"))[damaged addObject:note.stringByDeletingPathExtension];
    return damaged;
}
static const HostOutboxValidator benchmark_report=^BOOL(NSDictionary *value) {
    return [value[@"code"] isKindOfClass:NSString.class] && [value[@"runs"] isKindOfClass:NSArray.class];
};
NSString *host_benchmark_outbox_store(NSString *folder, NSData *report, NSError **error) {
    return host_typed_outbox_store(folder,report,@"benchmark",benchmark_report,error);
}
static BOOL each_is(NSDictionary *value, NSArray<NSString *> *names, Class type) {
    for(NSString *name in names)if(value[name] && ![value[name] isKindOfClass:type])return NO;
    return YES;
}
/* the fields copied into the CloudKit record, which takes one type for each; any of them may be missing */
static BOOL record_fields(NSDictionary *value) {
    if(!each_is(value,@[@"mode",@"started"],NSString.class) || !each_is(value,@[@"format",@"suite"],NSNumber.class) ||
        !each_is(value,@[@"device",@"app"],NSDictionary.class) || !each_is(value,@[@"flags"],NSArray.class) ||
        !each_is(value[@"device"],@[@"model",@"platform",@"os"],NSString.class) ||
        !each_is(value[@"app"],@[@"version",@"build"],NSString.class))return NO;
    for(id flag in value[@"flags"])if(![flag isKindOfClass:NSString.class])return NO;
    return YES;
}
BOOL host_benchmark_outbox_sendable(NSData *report) {
    id parsed=[NSJSONSerialization JSONObjectWithData:report options:0 error:nil];
    return [parsed isKindOfClass:NSDictionary.class] && benchmark_report(parsed) && record_fields(parsed);
}
NSArray<NSString *> *host_benchmark_outbox_pending(NSString *folder) { return host_typed_outbox_pending(folder,@"benchmark"); }
/* a note beside a report takes it out of the pending ones; the report itself is never changed */
static BOOL leave_note(NSString *path, NSString *extension, NSString *text, NSError **error) {
    NSString *note=[path stringByAppendingPathExtension:extension];
    return [[text dataUsingEncoding:NSUTF8StringEncoding] writeToFile:note options:NSDataWritingAtomic error:error] &&
        sync_file(note) && sync_file(path.stringByDeletingLastPathComponent);
}
BOOL host_benchmark_outbox_acknowledge(NSString *path, NSError **error) {
    return leave_note(path,@"sent",@"CloudKit confirmed this immutable report.\n",error);
}
BOOL host_benchmark_outbox_set_aside(NSString *path, NSError **error) {
    return leave_note(path,@"damaged",@"This file is not a whole report, so it cannot be sent.\n",error);
}

static BOOL verify_copy(NSString *source, NSString *destination, NSError **error) {
    NSNumber *directory=nil, *regular=nil;
    NSURL *url=[NSURL fileURLWithPath:source];
    if(![url getResourceValue:&directory forKey:NSURLIsDirectoryKey error:error] ||
        ![url getResourceValue:&regular forKey:NSURLIsRegularFileKey error:error])return NO;
    if(regular.boolValue)return [[NSData dataWithContentsOfFile:source] isEqual:[NSData dataWithContentsOfFile:destination]] && sync_file(destination);
    if(!directory.boolValue)return NO;
    NSArray *names=[NSFileManager.defaultManager contentsOfDirectoryAtPath:source error:error];
    if(!names)return NO;
    for(NSString *name in names)
        if(!verify_copy([source stringByAppendingPathComponent:name],[destination stringByAppendingPathComponent:name],error))return NO;
    return sync_file(destination);
}
BOOL host_benchmark_archive_interrupted(NSString *folder, NSError **error) {
    NSFileManager *files=NSFileManager.defaultManager;
    NSArray *names=[files contentsOfDirectoryAtPath:folder error:error];
    if(!names)return NO;
    NSString *archive=[[folder stringByAppendingPathComponent:@"history"] stringByAppendingPathComponent:NSUUID.UUID.UUIDString];
    if(![files createDirectoryAtPath:archive withIntermediateDirectories:YES attributes:nil error:error])return NO;
    NSMutableArray *preserved=[NSMutableArray array];
    for(NSString *name in names) {
        if(!([name isEqual:@"journal.txt"] || [name isEqual:@"journal-snapshot.sha256"] || [name isEqual:@"recordings"] ||
            [name isEqual:@"report.json"] || ([name hasPrefix:@"run-"] && [name.pathExtension isEqual:@"json"]) ||
            ([name hasPrefix:@"output-"] && [name.pathExtension isEqual:@"json"])))continue;
        NSString *source=[folder stringByAppendingPathComponent:name], *target=[archive stringByAppendingPathComponent:name];
        if(![files copyItemAtPath:source toPath:target error:error] || !verify_copy(source,target,error))return NO;
        [preserved addObject:name];
    }
    NSData *receipt=[NSJSONSerialization dataWithJSONObject:@{ @"status":@"verified_raw_interrupted_suite", @"files":preserved }
        options:NSJSONWritingSortedKeys error:error];
    NSString *receipt_path=[archive stringByAppendingPathComponent:@"preservation.json"];
    return receipt && [receipt writeToFile:receipt_path options:NSDataWritingAtomic error:error] &&
        sync_file(receipt_path) && sync_file(archive) && sync_file(archive.stringByDeletingLastPathComponent);
}
NSString *host_typed_outbox_store_asset(NSString *folder,NSString *asset,NSDictionary *metadata,NSString *prefix,NSString *hash,HostOutboxAssetValidator validate,NSError **error) {
    if(![prefix isEqual:@"perf"] || ![metadata isKindOfClass:NSDictionary.class] || hash.length!=64 ||
       [hash rangeOfCharacterFromSet:[[NSCharacterSet characterSetWithCharactersInString:@"0123456789abcdef"] invertedSet]].location!=NSNotFound || !validate || !validate(asset,metadata,hash))return nil;
    if(![NSFileManager.defaultManager createDirectoryAtPath:folder withIntermediateDirectories:YES attributes:nil error:error])return nil;
    NSString *path=[folder stringByAppendingPathComponent:[NSString stringWithFormat:@"%@-%@.json",prefix,hash]],*destination=[path stringByAppendingPathExtension:@"gz"];
    NSData *manifest=[NSJSONSerialization dataWithJSONObject:metadata options:NSJSONWritingSortedKeys error:error];
    if([NSFileManager.defaultManager fileExistsAtPath:path])return [[NSData dataWithContentsOfFile:path] isEqual:manifest] && validate(destination,metadata,hash) ? path:nil;
    NSString *temporary=[destination stringByAppendingPathExtension:NSUUID.UUID.UUIDString];
    if(![NSFileManager.defaultManager copyItemAtPath:asset toPath:temporary error:error] || !sync_file(temporary))return nil;
    [NSFileManager.defaultManager removeItemAtPath:destination error:nil];
    BOOL ok=[NSFileManager.defaultManager moveItemAtPath:temporary toPath:destination error:error] &&
        [manifest writeToFile:path options:NSDataWritingAtomic error:error] && sync_file(path) && sync_file(folder);
    [NSFileManager.defaultManager removeItemAtPath:temporary error:nil];return ok?path:nil;
}

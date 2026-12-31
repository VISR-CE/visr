/* Automatic benchmark delivery. Immutable outbox files and content-derived record IDs
   make a timed-out or offline attempt safe to retry without duplicate records. */
#import <CloudKit/CloudKit.h>
#import <CommonCrypto/CommonDigest.h>
#include "ios_host.h"
#include "host_benchmark.h"
#include "host_report_text.h"
#include "host_fixed_date.h"
#import "host_benchmark_outbox.h"
#import "host_benchmark_snapshot.h"
#include "host_player_text.h"
#include <zlib.h>
#define RECORD_TYPE @"BenchmarkReport"
#define SEND_SECONDS 12

static NSData *gzipped(NSData *data) {
    NSMutableData *out = [NSMutableData dataWithLength:compressBound((uLong)data.length) + 32];
    z_stream stream = { 0 };

    if (deflateInit2(&stream, Z_BEST_COMPRESSION, Z_DEFLATED, 15 + 16, 8, Z_DEFAULT_STRATEGY) != Z_OK) return nil;
    stream.next_in = (Bytef *)data.bytes; stream.avail_in = (uInt)data.length;
    stream.next_out = out.mutableBytes; stream.avail_out = (uInt)out.length;
    if (deflate(&stream, Z_FINISH) != Z_STREAM_END) { deflateEnd(&stream); return nil; }
    out.length = stream.total_out;
    deflateEnd(&stream);
    return out;
}

#define SUMMARY_MAXIMUM_BYTES (512 * 1024)
static NSString *bounded_text(id value, NSUInteger maximum) {
    if(![value isKindOfClass:NSString.class])return @"";
    return [value length]>maximum ? [value substringToIndex:maximum] : value;
}

/* Searchable record fields share CloudKit's 1 MiB limit. The asset and outbox
   retain every original byte; only this separate summary omits trace payloads. */
static NSString *summary_json(NSData *report) {
    id parsed=report ? [NSJSONSerialization JSONObjectWithData:report options:NSJSONReadingMutableContainers error:nil] : nil;
    if(![parsed isKindOfClass:NSMutableDictionary.class] || ![parsed[@"runs"] isKindOfClass:NSArray.class])return @"";
    NSMutableDictionary *whole=parsed;
    NSMutableArray *runs=[whole[@"runs"] mutableCopy];
    if([whole[@"shader_output_intervals"] isKindOfClass:NSArray.class])
        for(id prior in whole[@"shader_output_intervals"])
            if([prior isKindOfClass:NSDictionary.class] && [prior[@"runs"] isKindOfClass:NSArray.class])
                [runs addObjectsFromArray:prior[@"runs"]];
    /* A display-variant suite's last report carries the earlier passes whole; the summary keeps their identity,
       flags and runs, without what the asset alone needs. */
    if([whole[@"variant_reports"] isKindOfClass:NSArray.class])
        for(id prior in whole[@"variant_reports"])
            if([prior isKindOfClass:NSMutableDictionary.class]) {
                [prior removeObjectsForKeys:@[@"shader_dependency_candidates",@"shader_output_intervals",@"data_updates",
                    @"recording_snapshot",@"output_reports"]];
                if([prior[@"runs"] isKindOfClass:NSArray.class])[runs addObjectsFromArray:prior[@"runs"]];
            }
    for(id value in runs) {
        if(![value isKindOfClass:NSMutableDictionary.class])return @"";
        NSMutableDictionary *run=value;
        [run removeObjectsForKeys:@[@"frame_interval",@"frame_cpu",@"frame_gpu"]];
        id presentation=run[@"presentation"];
        id trace=[presentation isKindOfClass:NSDictionary.class] ? presentation[@"trace"] : nil;
        if(![trace isKindOfClass:NSMutableDictionary.class] || ![trace[@"data"] isKindOfClass:NSString.class])continue;
        NSData *payload=[trace[@"data"] dataUsingEncoding:NSUTF8StringEncoding];
        unsigned char digest[CC_SHA256_DIGEST_LENGTH];
        CC_SHA256(payload.bytes,(CC_LONG)payload.length,digest);
        NSMutableString *hash=[NSMutableString stringWithCapacity:64];
        for(size_t i=0;i<sizeof(digest);i++)[hash appendFormat:@"%02x",digest[i]];
        trace[@"encoded_bytes"]=@(payload.length);
        trace[@"encoded_sha256"]=hash;
        trace[@"payload_location"]=@"report_asset";
        trace[@"source_status"]=trace[@"status"] ?: @"unknown";
        trace[@"status"]=@"omitted_from_searchable_summary";
        [trace removeObjectForKey:@"data"];
    }
    host_benchmark_shader_summarize(whole);
    NSData *text=[NSJSONSerialization dataWithJSONObject:whole options:NSJSONWritingSortedKeys error:nil];
    if(text.length>SUMMARY_MAXIMUM_BYTES) {
        NSMutableArray *statuses=[NSMutableArray array];
        for(NSDictionary *run in whole[@"runs"]) {
            if(statuses.count==64)break;
            [statuses addObject:@{ @"index":[run[@"index"] isKindOfClass:NSNumber.class] ? run[@"index"] : @(statuses.count),
                @"scene":bounded_text(run[@"scene"],48), @"status":bounded_text(run[@"status"],32) }];
        }
        /* Even malformed or unexpectedly large metadata cannot make another
           oversized record. Identity also remains in CloudKit's own columns. */
        NSArray *all_flags=[whole[@"flags"] isKindOfClass:NSArray.class] ? whole[@"flags"] : @[];
        NSMutableArray *compact_flags=[NSMutableArray array];
        for(id flag in all_flags) {
            if(compact_flags.count==64)break;
            if([flag isKindOfClass:NSString.class])[compact_flags addObject:bounded_text(flag,128)];
        }
        /* a display-variant suite: each pass's variant, code and run statuses, a few bytes each */
        NSMutableArray *passes=[NSMutableArray array];
        NSArray *prior=[whole[@"variant_reports"] isKindOfClass:NSArray.class] ? whole[@"variant_reports"] : @[];
        for(id report in [prior arrayByAddingObject:whole]) {
            if(passes.count==8 || ![report isKindOfClass:NSDictionary.class] ||
                ![report[@"variant"] isKindOfClass:NSDictionary.class])continue;
            NSMutableArray *pass_statuses=[NSMutableArray array];
            NSArray *pass_runs=[report[@"runs"] isKindOfClass:NSArray.class] ? report[@"runs"] : @[];
            for(id run in pass_runs) {
                if(pass_statuses.count==32)break;
                if([run isKindOfClass:NSDictionary.class])[pass_statuses addObject:@{
                    @"scene":bounded_text(run[@"scene"],48), @"status":bounded_text(run[@"status"],32) }];
            }
            [passes addObject:@{ @"variant":bounded_text(report[@"variant"][@"id"],48), @"code":bounded_text(report[@"code"],32),
                @"run_count":@(pass_runs.count), @"runs":pass_statuses }];
        }
        NSMutableDictionary *compact=[@{ @"summary_status":@"compact", @"code":bounded_text(whole[@"code"],32),
            @"mode":bounded_text(whole[@"mode"],64), @"run_count":@([whole[@"runs"] count]),
            @"runs":statuses, @"statuses_omitted":@([whole[@"runs"] count]-statuses.count),
            @"flags":compact_flags, @"flags_omitted":@(all_flags.count-compact_flags.count),
            @"completion":[all_flags containsObject:@"finished_early"] ? @"finished_early" : @"see_report_asset",
            @"detail_asset_field":@"report", @"original_summary_bytes":@(text.length) } mutableCopy];
        if(passes.count)compact[@"variant_passes"]=passes;
        text=[NSJSONSerialization dataWithJSONObject:compact options:NSJSONWritingSortedKeys error:nil];
    }
    if(!text || text.length>SUMMARY_MAXIMUM_BYTES)
        return @"{\"detail_asset_field\":\"report\",\"summary_status\":\"serialization_failed\"}";
    return [[NSString alloc] initWithData:text encoding:NSUTF8StringEncoding];
}

static BOOL wait_for(dispatch_semaphore_t done, CFAbsoluteTime deadline) {
    /* A worker has no UI to service and may have no run-loop sources. Waiting
       on the semaphore avoids spinning an empty run loop during launch. */
    if (!NSThread.isMainThread) {
        double remaining = MAX(0, deadline - CFAbsoluteTimeGetCurrent());
        return dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW,
            (int64_t)(remaining * NSEC_PER_SEC))) == 0;
    }
    while(CFAbsoluteTimeGetCurrent()<deadline) {
        if(dispatch_semaphore_wait(done,DISPATCH_TIME_NOW)==0)return YES;
        @autoreleasepool { CFRunLoopRunInMode(kCFRunLoopDefaultMode,0.05,true); }
    }
    return dispatch_semaphore_wait(done,DISPATCH_TIME_NOW)==0;
}

/* A report an earlier build saved can hold text a person chose: a display's own name, a map's, a line of the settings
   file, a path in the system's wording of a failure. The outbox keeps every original byte, so the copy that is sent is
   where each becomes what this build would have written, in the blocks that carry them, at any depth. */
static NSDictionary *checked_block(NSString *key, NSDictionary *block) {
    NSMutableDictionary *checked=[block mutableCopy];
    NSString *(^text)(NSString *)=^NSString *(NSString *name) {
        return [block[name] isKindOfClass:NSString.class] ? block[name] : nil;
    };
    /* (earlier builds left the name empty for the device's own display) */
    if([key isEqual:@"output"] && block[@"name"])
        checked[@"name"]=@(host_report_display_kind([block[@"kind"] isEqual:@"builtin"] ? "built-in" : text(@"name").UTF8String));
    if([key isEqual:@"shader_capture"] && text(@"map"))checked[@"map"]=host_report_map_name(text(@"map"));
    if([key isEqual:@"benchmark_catalog"] && text(@"note"))checked[@"note"]=host_report_catalog_note(text(@"note"));
    if([key isEqual:@"settings"] || [key isEqual:@"values"])
        for(NSString *name in block) /* a dotted name is the settings file's; the others are words the report made itself */
            if([name containsString:@"."] && text(name))checked[name]=host_report_setting_text(name,text(name));
    if(text(@"requested_output"))
        checked[@"requested_output"]=host_report_setting_text(@"debug.external_mode",text(@"requested_output"));
    return checked;
}
static id with_checked_text(id value, NSString *key) {
    if([value isKindOfClass:NSArray.class]) {
        NSMutableArray *checked=[NSMutableArray arrayWithCapacity:[value count]];
        for(id one in value)[checked addObject:with_checked_text(one,nil)];
        return checked;
    }
    if(![value isKindOfClass:NSDictionary.class])return value;
    NSMutableDictionary *checked=[NSMutableDictionary dictionaryWithCapacity:[value count]];
    for(NSString *name in value)checked[name]=with_checked_text(value[name],name);
    return checked_block(key,checked);
}
/* the bytes to send for a saved report: its own bytes when nothing in it had to change */
static NSData *report_to_send(NSData *saved) {
    id whole=[NSJSONSerialization JSONObjectWithData:saved options:0 error:nil];
    if(![whole isKindOfClass:NSDictionary.class])return nil;
    id checked=with_checked_text(whole,nil);
    return [checked isEqual:whole] ? saved : [NSJSONSerialization dataWithJSONObject:checked options:NSJSONWritingSortedKeys error:nil];
}

/* saves the record; 1 sent, 0 not, with a sentence for the screen either way */
static int upload(NSData *saved, NSString *record_name, double seconds, NSString **message) {
    NSData *report = report_to_send(saved);
    NSDictionary *whole = report ? [NSJSONSerialization JSONObjectWithData:report options:0 error:nil] : nil;
    NSDictionary *device = whole[@"device"], *app = whole[@"app"];
    CKContainer *container = [CKContainer containerWithIdentifier:@HALO_BENCHMARK_CLOUD];
    NSURL *file = [[NSURL fileURLWithPath:NSTemporaryDirectory()] URLByAppendingPathComponent:
        [NSString stringWithFormat:@"visr-benchmark-%@.json.gz", record_name]];
    NSDateFormatter *minutes = host_fixed_date_formatter(@"yyyy-MM-dd'T'HH:mm'Z'", [NSTimeZone timeZoneForSecondsFromGMT:0]);
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    __block CKAccountStatus account = CKAccountStatusCouldNotDetermine;
    __block NSError *failure = nil;
    CFAbsoluteTime until = CFAbsoluteTimeGetCurrent() + seconds;
    CKRecord *record;

    if (![whole isKindOfClass:NSDictionary.class] || ![gzipped(report) writeToURL:file atomically:YES]) {
        *message = host_player_text(_text_benchmark_not_prepared);
        return 0;
    }
    [container accountStatusWithCompletionHandler:^(CKAccountStatus status, NSError *error) {
        (void)error;
        account = status;
        dispatch_semaphore_signal(done);
    }];
    BOOL account_answered=wait_for(done,until);
    if (!account_answered || account != CKAccountStatusAvailable) {
        *message = host_player_text(_text_benchmark_not_signed_in);
        host_logf(HOST_LOG_INFO, "benchmark: not sent: iCloud account status %ld", (long)account);
        return 0;
    }
    record = [[CKRecord alloc] initWithRecordType:RECORD_TYPE recordID:
        [[CKRecordID alloc] initWithRecordName:record_name]];
    record[@"code"] = whole[@"code"];
    record[@"schema"] = whole[@"format"];
    record[@"suite"] = whole[@"suite"];
    record[@"mode"] = whole[@"mode"];
    record[@"model"] = device[@"model"];
    record[@"platform"] = device[@"platform"];
    record[@"osVersion"] = device[@"os"];
    record[@"appVersion"] = app[@"version"];
    record[@"appBuild"] = app[@"build"];
    record[@"started"] = [minutes dateFromString:whole[@"started"] ?: @""];
    record[@"runs"] = @([whole[@"runs"] count]);
    if ([whole[@"flags"] count]) record[@"flags"] = whole[@"flags"];
    record[@"summary"] = summary_json(report);
    record[@"report"] = [[CKAsset alloc] initWithFileURL:file];
    CKModifyRecordsOperation *operation = [[CKModifyRecordsOperation alloc] initWithRecordsToSave:@[record] recordIDsToDelete:nil];
    operation.savePolicy = CKRecordSaveAllKeys;
    operation.atomic = YES;
    operation.configuration.timeoutIntervalForRequest = seconds;
    operation.configuration.timeoutIntervalForResource = seconds;
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
    operation.modifyRecordsCompletionBlock = ^(NSArray<CKRecord *> *saved, NSArray<CKRecordID *> *deleted, NSError *error) {
        (void)saved; (void)deleted;
        failure = error;
        dispatch_semaphore_signal(done);
    };
#pragma clang diagnostic pop
    [container.publicCloudDatabase addOperation:operation];
    if(!wait_for(done,until)) {
        [operation cancel];
        *message=host_player_text(_text_benchmark_send_slow);
        host_logf(HOST_LOG_INFO,"benchmark: upload pending after bounded attempt");
        return 0;
    }
    [NSFileManager.defaultManager removeItemAtURL:file error:nil];
    if (failure) {
        *message = host_player_text(_text_benchmark_not_sent);
        host_logf(HOST_LOG_INFO, "benchmark: not sent: " HOST_LOG_FAILURE,
            HOST_LOG_FAILURE_OF(failure));
        return 0;
    }
    *message = host_player_text_filled(_text_benchmark_sent, PLAYER_TEXT_STRING("code", [whole[@"code"] UTF8String]));
    host_logf(HOST_LOG_INFO, "benchmark: report %s sent as record %s", [whole[@"code"] UTF8String], record.recordID.recordName.UTF8String);
    return 1;
}


/* sends the saved reports in turn until one fails or the time is up; the paths of those that were sent. A damaged one
   is set aside, so it does not hold up the ones after it, now or the next time. One that cannot be read now is passed
   over and stays pending: it may only be locked. */
static NSArray<NSString *> *send_pending(NSArray<NSString *> *pending, double seconds, BOOL (^send)(NSData *data, NSString *name, double left)) {
    NSMutableArray *sent=[NSMutableArray array];
    CFAbsoluteTime deadline=CFAbsoluteTimeGetCurrent()+seconds;
    for(NSString *path in pending) {
        double left=deadline-CFAbsoluteTimeGetCurrent();
        if(left<=0)break;
        NSData *data=[NSData dataWithContentsOfFile:path];
        if(!data){host_logf(HOST_LOG_INFO,"benchmark: a saved report cannot be read now; it is kept for later");continue;}
        if(!host_benchmark_outbox_sendable(data)) {
            BOOL noted=host_benchmark_outbox_set_aside(path,nil);
            host_logf(HOST_LOG_INFO,"benchmark: a saved report is damaged and cannot be sent%s",noted ? "; it is set aside" : "");
            continue;
        }
        if(!send(data,path.lastPathComponent.stringByDeletingPathExtension,left))break;
        if(!host_benchmark_outbox_acknowledge(path,nil))break;
        [sent addObject:path];
    }
    return sent;
}

int host_benchmark_send(const char *report_path, const char *summary, char *message, unsigned long size) {
    (void)summary;
    NSString *folder=@"benchmark/outbox";
    NSData *report=report_path ? [NSData dataWithContentsOfFile:@(report_path)] : nil;
    NSError *error=nil;
    NSString *current=report ? host_benchmark_outbox_store(folder,report,&error) : nil;
    if(report_path && !current) {
        snprintf(message,size,"%s",player_text(_text_benchmark_not_kept));
        host_logf(HOST_LOG_INFO, "benchmark: outbox could not preserve report: " HOST_LOG_FAILURE,
            HOST_LOG_FAILURE_OF(error));
        return 0;
    }
    NSMutableArray *pending=[host_benchmark_outbox_pending(folder) mutableCopy];
    if(current && [pending containsObject:current]) { [pending removeObject:current]; [pending insertObject:current atIndex:0]; }
    if(!current && !pending.count) { if(size)message[0]=0; return 1; }
    BOOL current_sent=!current || ![pending containsObject:current];
    NSArray *sent=send_pending(pending,SEND_SECONDS,^BOOL(NSData *data, NSString *name, double left) {
        NSString *result=nil;
        return upload(data,name,left,&result);
    });
    current_sent|=[sent containsObject:current ?: @""];
    NSUInteger count=host_benchmark_outbox_pending(folder).count;
    if(!current && !count && !sent.count) { if(size)message[0]=0; return 1; } /* (all of them were damaged) */
    snprintf(message,size,"%s",count ? host_player_text_filled(count==1 ? _text_benchmark_saved_one : _text_benchmark_saved_many,
        PLAYER_TEXT_NUMBER("count",(long)count)).UTF8String : player_text(_text_benchmark_uploaded));
    return current_sent;
}

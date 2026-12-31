/* Immutable reports survive replacement of benchmark/report.json and failed delivery. */
#import <Foundation/Foundation.h>
NSString *host_benchmark_outbox_store(NSString *folder, NSData *report, NSError **error);
NSArray<NSString *> *host_benchmark_outbox_pending(NSString *folder);
BOOL host_benchmark_outbox_acknowledge(NSString *path, NSError **error);
/* A saved file that is not a whole report can never be sent: set aside, it stays on the device but is not pending. */
BOOL host_benchmark_outbox_sendable(NSData *report);
BOOL host_benchmark_outbox_set_aside(NSString *path, NSError **error);

/* Copy and verify the old raw suite before an incompatible snapshot can replace it. */
BOOL host_benchmark_archive_interrupted(NSString *folder, NSError **error);

/* Each report family validates its own immutable payload and owns its record prefix. */
typedef BOOL (^HostOutboxValidator)(NSDictionary *payload);
NSString *host_typed_outbox_store(NSString *folder, NSData *payload, NSString *prefix, HostOutboxValidator validate, NSError **error);
NSArray<NSString *> *host_typed_outbox_pending(NSString *folder, NSString *prefix);
/* The reports set aside as damaged; one whose own file is already gone is listed while its note remains. */
NSArray<NSString *> *host_typed_outbox_damaged(NSString *folder, NSString *prefix);
/* Asset validators stream decoded bytes and compare the duplicated metadata. */
typedef BOOL (^HostOutboxAssetValidator)(NSString *asset, NSDictionary *metadata, NSString *payload_hash);
NSString *host_typed_outbox_store_asset(NSString *folder, NSString *asset, NSDictionary *metadata, NSString *prefix, NSString *payload_hash, HostOutboxAssetValidator validate, NSError **error);

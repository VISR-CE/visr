#import "host_qr.h"
/* tvOS first-run import. Apple TV has no Files app, so the app serves a small
   web page on the local network: the player opens it on a phone or computer,
   sends their own XISO, and it is imported like the iOS Files importer does
   (host_import.m) before the game starts. Uploads need the pairing code shown
   on the TV and are accepted only from private or link-local addresses
   (host_tv_upload.m). */
#import <UIKit/UIKit.h>
#import <CoreImage/CoreImage.h>
#import "host_text.h"
#import "host_tv_upload.h"
#include "ios_host.h"
#include "host_modal_wait.h"
#include "xiso.h"
#include "host_astc_store.h"
#include "host_texture_upscale.h"
#import "host_upscale_tick.h"
#include "host_player_text.h"
#include <stdatomic.h>

#if !__has_feature(objc_arc)
#error The importer requires Objective-C ARC.
#endif

#define IMPORT_MARKER @"Halo tvOS import v1"
#define IMPORT_PREFIX @".halo-import-"

static NSString *documents,*staging,*upload_path;
static atomic_int preparing_textures, skip_textures, menu_phase_textures;
static atomic_int retry_textures, retry_available, retry_busy;
/* the upscaling bar's "ready to start", in ten-thousandths of the bar; -1 while it is not known */
static atomic_int upscale_tick=-1;
/* the work was refused (no storage, too warm): the second, smaller line under the message, or NULL */
static const char *_Atomic upscale_detail;

/* ---------- import */

static int extract_progress(void *context,const char *file,uint64_t done,uint64_t total) {
    (void)context;
    host_tv_status_importing(file,done,total);
    return 1;
}

static int texture_progress(void *context,uint64_t done,uint64_t total) {
    (void)context;
    atomic_store(&preparing_textures,1);
    host_tv_status_set(import_extracting,done,total,host_player_text(_text_import_preparing_textures));
    return !atomic_load(&skip_textures);
}

/* the on-device upscaler's import phase (rule 2), skipped with the same button */
static int upscale_progress(void *context,const struct host_texture_upscale_import_status *upscale) {
    (void)context;
    atomic_store(&preparing_textures,1);
    /* the main menu's textures come first: Start playing is not offered until they are made */
    atomic_store(&menu_phase_textures,upscale->menu_phase);
    atomic_store(&upscale_tick,upscale->tick<0?-1:(int)(upscale->tick*10000));
    /* (the bar's fraction over the setup and the whole set, in ten-thousandths; rounded down in the label) */
    unsigned shown=(unsigned)(upscale->fraction*10000);
    atomic_store(&upscale_detail,upscale->message?(upscale->retry_note?upscale->retry_note:upscale->detail):NULL);
    atomic_store(&retry_available,upscale->can_retry);
    if(!atomic_load(&retry_textures))atomic_store(&retry_busy,!upscale->can_retry);
    host_tv_status_set(import_extracting,shown,10000,upscale->message?@(upscale->message):host_player_text_filled(_text_import_upscaling_percent, PLAYER_TEXT_NUMBER("percent", shown/100)));
    if(atomic_load(&skip_textures))return HOST_TEXTURE_UPSCALE_START_PLAYING;
    if(atomic_exchange(&retry_textures,0)){atomic_store(&retry_busy,1);return HOST_TEXTURE_UPSCALE_TRY_AGAIN;}
    return HOST_TEXTURE_UPSCALE_WAIT;
}
/* Called with a complete upload; runs on its own thread. */
static void import_image(void) {
    @autoreleasepool {
        char error[1024]={0};
        NSFileManager *files=NSFileManager.defaultManager;
        host_tv_status_set(import_extracting,0,0,host_player_text(_text_import_checking));
        BOOL imported=xiso_extract_maps_consuming(upload_path.fileSystemRepresentation,staging.fileSystemRepresentation,
            extract_progress,NULL,error,sizeof(error));
        [files removeItemAtPath:upload_path error:nil];
        NSString *failure=imported?nil:host_text(error);
        if(imported) {
            /* Only reached without complete maps, so anything here is a
               partial or purged copy and safe to replace. */
            NSString *target=[documents stringByAppendingPathComponent:@"maps"];
            [files removeItemAtPath:target error:nil];
            if(![files moveItemAtPath:[staging stringByAppendingPathComponent:@"maps"] toPath:target error:nil]) {
                imported=NO;failure=host_player_text(_text_import_tv_not_finished);
            }
        }
        if(imported) {
            /* the intro and credits movies, when the build plays them and the disc has them (xiso.c) */
            NSString *movies=[documents stringByAppendingPathComponent:@"bink"];
            if([files fileExistsAtPath:[staging stringByAppendingPathComponent:@"bink"]]) {
                [files removeItemAtPath:movies error:nil];
                [files moveItemAtPath:[staging stringByAppendingPathComponent:@"bink"] toPath:movies error:nil];
            }
            host_logf(HOST_LOG_INFO,"XISO import complete");
            atomic_store(&skip_textures,0);
            host_astc_store_prepare_import(documents.fileSystemRepresentation,texture_progress,NULL);
            host_texture_upscale_prepare_import(documents.fileSystemRepresentation,upscale_progress,NULL);
            atomic_store(&preparing_textures,0);atomic_store(&menu_phase_textures,0);atomic_store(&upscale_tick,-1);atomic_store(&upscale_detail,NULL);
            [files removeItemAtPath:staging error:nil];
            host_tv_status_set(import_done,1,1,host_player_text(_text_import_tv_imported));
        } else {
            host_logf(HOST_LOG_ERROR,"XISO import failed: %s",failure.UTF8String);
            /* A fresh staging folder for the next attempt. */
            [files removeItemAtPath:[staging stringByAppendingPathComponent:@"maps.partial"] error:nil];
            [files removeItemAtPath:[staging stringByAppendingPathComponent:@"maps"] error:nil];
            [files removeItemAtPath:[staging stringByAppendingPathComponent:@"bink.partial"] error:nil];
            [files removeItemAtPath:[staging stringByAppendingPathComponent:@"bink"] error:nil];
            host_tv_status_set(import_failed,0,0,failure);
        }
    }
}

/* ---------- setup screen */

@interface HaloTVImportController : UIViewController
@property(nonatomic,strong) UILabel *addressLabel,*codeLabel,*statusLabel;
@property(nonatomic,strong) UIImageView *qr;
@property(nonatomic,strong) UILabel *introLabel;
@property(nonatomic,strong) UIProgressView *progress;
@property(nonatomic,strong) HaloUpscaleTick *tick; /* "ready to start" on the upscaling bar */
@property(nonatomic,strong) UIButton *skipTexturesButton,*retryTexturesButton;
@property(nonatomic,strong) NSLayoutConstraint *actionsCentered,*startCentered;
@property(nonatomic) BOOL shownRefusal;
@property(nonatomic,copy) NSString *shownURL,*shownCode;
@property(nonatomic) unsigned shownSerial;
@end

@implementation HaloTVImportController
- (UILabel *)label:(UIFontTextStyle)style color:(UIColor *)color {
    UILabel *label=[UILabel new];label.font=[UIFont preferredFontForTextStyle:style];label.textColor=color;
    label.numberOfLines=0;label.textAlignment=NSTextAlignmentCenter;return label;
}
- (void)viewDidLoad {
    [super viewDidLoad];
    self.view.backgroundColor=[UIColor colorWithRed:0.025 green:0.045 blue:0.055 alpha:1];
    self.overrideUserInterfaceStyle=UIUserInterfaceStyleDark;
    UIStackView *stack=[UIStackView new];stack.axis=UILayoutConstraintAxisVertical;stack.spacing=28;
    stack.alignment=UIStackViewAlignmentCenter;stack.translatesAutoresizingMaskIntoConstraints=NO;[self.view addSubview:stack];
    UILabel *title=[self label:UIFontTextStyleTitle1 color:UIColor.labelColor];title.text=@"VISR";[stack addArrangedSubview:title];
    UILabel *body=[self label:UIFontTextStyleBody color:UIColor.secondaryLabelColor];
    body.text=host_player_text(_text_import_tv_send);
    self.introLabel=body;[stack addArrangedSubview:body];
    self.qr=[UIImageView new];self.qr.layer.magnificationFilter=kCAFilterNearest;
    self.qr.backgroundColor=UIColor.whiteColor;self.qr.contentMode=UIViewContentModeScaleAspectFit;
    [self.qr.widthAnchor constraintEqualToConstant:300].active=YES;[self.qr.heightAnchor constraintEqualToConstant:300].active=YES;
    [stack addArrangedSubview:self.qr];
    self.addressLabel=[self label:UIFontTextStyleHeadline color:UIColor.labelColor];[stack addArrangedSubview:self.addressLabel];
    self.codeLabel=[self label:UIFontTextStyleTitle2 color:[UIColor colorWithRed:0.45 green:0.78 blue:0.38 alpha:1]];
    [stack addArrangedSubview:self.codeLabel];
    self.progress=[[UIProgressView alloc] initWithProgressViewStyle:UIProgressViewStyleDefault];self.progress.hidden=YES;
    [self.progress.widthAnchor constraintEqualToConstant:900].active=YES;[stack addArrangedSubview:self.progress];
    /* (room under the bar for the upscaling phase's "ready to start") */
    self.tick=[HaloUpscaleTick tickOnBar:self.progress];[stack setCustomSpacing:56 afterView:self.progress];
    self.statusLabel=[self label:UIFontTextStyleCallout color:UIColor.secondaryLabelColor];[stack addArrangedSubview:self.statusLabel];
    self.skipTexturesButton=[UIButton buttonWithType:UIButtonTypeSystem];
    [self.skipTexturesButton setTitle:host_player_text(_text_import_start_playing) forState:UIControlStateNormal];
    [self.skipTexturesButton addTarget:self action:@selector(skipTexturePreparation) forControlEvents:UIControlEventPrimaryActionTriggered];
    UIButtonConfiguration *startStyle=UIButtonConfiguration.filledButtonConfiguration;
    startStyle.title=host_player_text(_text_import_start_playing);startStyle.baseBackgroundColor=halo_upscale_bar_blue();startStyle.baseForegroundColor=UIColor.blackColor;
    self.skipTexturesButton.configuration=startStyle;
    self.skipTexturesButton.alpha=0;self.skipTexturesButton.enabled=NO;
    self.retryTexturesButton=[UIButton buttonWithType:UIButtonTypeSystem];
    UIButtonConfiguration *retryStyle=UIButtonConfiguration.borderedButtonConfiguration;retryStyle.title=host_player_text(_text_import_try_again);
    self.retryTexturesButton.configuration=retryStyle;
    self.retryTexturesButton.alpha=0;self.retryTexturesButton.enabled=NO;
    [self.retryTexturesButton addTarget:self action:@selector(retryTexturePreparation) forControlEvents:UIControlEventPrimaryActionTriggered];
    UIView *actionArea=[UIView new];[stack addArrangedSubview:actionArea];
    UIStackView *actions=[[UIStackView alloc] initWithArrangedSubviews:@[self.retryTexturesButton,self.skipTexturesButton]];
    actions.axis=UILayoutConstraintAxisHorizontal;actions.spacing=28;
    actions.translatesAutoresizingMaskIntoConstraints=NO;[actionArea addSubview:actions];
    self.actionsCentered=[actions.centerXAnchor constraintEqualToAnchor:actionArea.centerXAnchor];
    self.startCentered=[self.skipTexturesButton.centerXAnchor constraintEqualToAnchor:actionArea.centerXAnchor];
    self.startCentered.active=YES;
    [NSLayoutConstraint activateConstraints:@[
        [actionArea.widthAnchor constraintEqualToAnchor:stack.widthAnchor],
        [actions.topAnchor constraintEqualToAnchor:actionArea.topAnchor],
        [actions.bottomAnchor constraintEqualToAnchor:actionArea.bottomAnchor],
        [self.retryTexturesButton.heightAnchor constraintEqualToAnchor:self.skipTexturesButton.heightAnchor]]];
    [self.statusLabel.widthAnchor constraintEqualToConstant:1100].active=YES;
    [self.statusLabel.heightAnchor constraintEqualToConstant:100].active=YES;
    [NSLayoutConstraint activateConstraints:@[
        [stack.centerXAnchor constraintEqualToAnchor:self.view.centerXAnchor],
        [stack.centerYAnchor constraintEqualToAnchor:self.view.centerYAnchor],
        [stack.widthAnchor constraintLessThanOrEqualToAnchor:self.view.widthAnchor multiplier:0.85]]];
    self.shownSerial=~0u;
}
- (NSArray<id<UIFocusEnvironment>> *)preferredFocusEnvironments {
    if(self.skipTexturesButton.enabled)return @[self.skipTexturesButton];
    return [super preferredFocusEnvironments];
}
- (void)skipTexturePreparation { atomic_store(&skip_textures,1); }
- (void)retryTexturePreparation {
    if(!self.retryTexturesButton.enabled)return;
    self.retryTexturesButton.enabled=NO;atomic_store(&retry_busy,1);atomic_store(&retry_textures,1);
}
- (BOOL)canBecomeFirstResponder { return YES; }
- (void)viewDidAppear:(BOOL)animated { [super viewDidAppear:animated];[self becomeFirstResponder]; }
- (NSArray<UIKeyCommand *> *)keyCommands {
    NSMutableArray *commands=[NSMutableArray new];
    for(NSString *input in @[@"\r",@"\x03"]){
        UIKeyCommand *command=[UIKeyCommand keyCommandWithInput:input modifierFlags:0 action:@selector(startPlayingKey:)];
        command.wantsPriorityOverSystemBehavior=YES;[commands addObject:command];
    }
    return commands;
}
- (void)startPlayingKey:(UIKeyCommand *)command {
    (void)command;if(self.skipTexturesButton.enabled)[self skipTexturePreparation];
}
/* Called from the wait loop; returns YES once the import is done. */
- (BOOL)refresh {
    NSString *url=host_tv_upload_url(),*code=host_tv_upload_code();
    /* (too many wrong codes change it: the label and the QR code follow) */
    BOOL changed=![code isEqualToString:self.shownCode];
    if(changed) {self.shownCode=code;self.codeLabel.text=host_player_text_filled(_text_tv_upload_code,PLAYER_TEXT_STRING("code",code.UTF8String));}
    if(url && (changed || ![url isEqualToString:self.shownURL])) {
        self.shownURL=url;
        self.addressLabel.text=host_player_text_filled(_text_import_tv_address, PLAYER_TEXT_STRING("address", url.UTF8String));
        self.qr.image=host_qr_image([NSString stringWithFormat:@"%@/?code=%@",url,code], 12, 1);
    } else if(!url && !self.shownURL) {
        self.addressLabel.text=host_player_text(_text_import_tv_connect);
    }
    struct host_tv_status status;
    NSString *message=host_tv_status(&status);
    unsigned serial=status.serial;uint64_t done=status.done,total=status.total;
    /* once the disc is imported and textures are being prepared, only the progress shows */
    BOOL preparing=atomic_load(&preparing_textures);
    self.introLabel.hidden=self.qr.hidden=self.addressLabel.hidden=self.codeLabel.hidden=preparing;
    /* (while textures are prepared the button keeps its place, unseen until it may be used, so nothing moves) */
    BOOL wasShown=!self.skipTexturesButton.hidden&&self.skipTexturesButton.enabled;
    BOOL usable=atomic_load(&preparing_textures)&&!atomic_load(&menu_phase_textures);
    /* Both actions retain their layout space, including before texture preparation. */
    self.skipTexturesButton.accessibilityElementsHidden=!usable;
    BOOL refused=preparing&&atomic_load(&upscale_detail)!=NULL;
    if(refused!=self.actionsCentered.active){
        self.startCentered.active=NO;self.actionsCentered.active=NO;
        if(refused)self.actionsCentered.active=YES;else self.startCentered.active=YES;
    }
    self.retryTexturesButton.alpha=refused?1:0;self.retryTexturesButton.accessibilityElementsHidden=!refused;
    self.retryTexturesButton.enabled=refused&&atomic_load(&retry_available)&&!atomic_load(&retry_busy);
    self.skipTexturesButton.alpha=usable?1:0;self.skipTexturesButton.enabled=usable;
    if(usable&&(!wasShown||(refused&&!self.shownRefusal)))[self setNeedsFocusUpdate];
    self.shownRefusal=refused;
    if(serial!=self.shownSerial) {
        self.shownSerial=serial;
        const char *detail=preparing?atomic_load(&upscale_detail):NULL;
        if(detail){
            /* the work refused: the line says so in place of the bar, which keeps its place */
            NSMutableAttributedString *text=[[NSMutableAttributedString alloc] initWithString:message
                attributes:@{NSFontAttributeName:self.statusLabel.font,NSForegroundColorAttributeName:UIColor.labelColor}];
            [text appendAttributedString:[[NSAttributedString alloc] initWithString:[@"\n" stringByAppendingString:@(detail)]
                attributes:@{NSFontAttributeName:[UIFont preferredFontForTextStyle:UIFontTextStyleFootnote],NSForegroundColorAttributeName:UIColor.secondaryLabelColor}]];
            self.statusLabel.attributedText=text;
        } else self.statusLabel.text=message;
        self.progress.hidden=!total;self.progress.alpha=detail?0:1;
        self.progress.progressTintColor=atomic_load(&preparing_textures)&&atomic_load(&menu_phase_textures)?UIColor.systemGrayColor:halo_upscale_bar_blue();
        if(total)self.progress.progress=(float)((double)done/total);
        int tick=atomic_load(&upscale_tick);
        [self.tick setPosition:preparing&&tick>=0&&!detail?tick/10000.0:-1];
    }
    return status.state==import_done;
}
@end

/* Recover from an import interrupted by a crash, the Home button or a purge:
   only folders carrying our marker are removed. */
static void import_cleanup(NSString *root) {
    NSFileManager *files=NSFileManager.defaultManager;
    for(NSString *name in [files contentsOfDirectoryAtPath:root error:nil]) {
        if(![name hasPrefix:IMPORT_PREFIX] || ![[NSUUID alloc] initWithUUIDString:[name substringFromIndex:IMPORT_PREFIX.length]])continue;
        NSString *folder=[root stringByAppendingPathComponent:name];
        if([[NSString stringWithContentsOfFile:[folder stringByAppendingPathComponent:@"owner.txt"] encoding:NSUTF8StringEncoding error:nil] isEqualToString:IMPORT_MARKER])
            [files removeItemAtPath:folder error:nil];
    }
}

void host_tv_import(const char *root) {
    NSFileManager *files=NSFileManager.defaultManager;
    documents=[NSString stringWithUTF8String:root];
    import_cleanup(documents);
    staging=[documents stringByAppendingPathComponent:[IMPORT_PREFIX stringByAppendingString:NSUUID.UUID.UUIDString]];
    if(![files createDirectoryAtPath:staging withIntermediateDirectories:NO attributes:nil error:nil])
        host_fatal_text(player_text(_text_fatal_tv_import_folder),
            "Could not create the import folder. Check the Apple TV's free storage.");
    [IMPORT_MARKER writeToFile:[staging stringByAppendingPathComponent:@"owner.txt"] atomically:YES encoding:NSUTF8StringEncoding error:nil];
    upload_path=[staging stringByAppendingPathComponent:@"upload.iso"];
    host_tv_status_set(import_waiting,0,0,@"Starting…");
    host_tv_upload_start(upload_path,HOST_TV_UPLOAD_PORT,^{[NSThread detachNewThreadWithBlock:^{import_image();}];});

    __block HaloTVImportController *controller;
    __block UIWindow *window;
    host_main_sync(^{
        UIWindowScene *scene=nil;
        for(UIScene *candidate in UIApplication.sharedApplication.connectedScenes)
            if([candidate isKindOfClass:UIWindowScene.class]) {scene=(UIWindowScene *)candidate;break;}
        if(!scene)host_fatal_text(player_text(_text_fatal_import_screen), "Could not open the game import screen.");
        controller=[HaloTVImportController new];
        window=[[UIWindow alloc] initWithWindowScene:scene];window.frame=scene.coordinateSpace.bounds;
        window.windowLevel=UIWindowLevelNormal+2;window.rootViewController=controller;[window makeKeyAndVisible];
        host_logf(HOST_LOG_INFO,"waiting for an XISO upload");
    });
    if (!window) return;
    if (!host_on_main_thread()) {
        host_modal_wait(0.1, ^bool { return [controller refresh]; });
    } else {
        while(![controller refresh]) {
            @autoreleasepool {CFRunLoopRunInMode(kCFRunLoopDefaultMode,0.1,true);}
        }
    }
    /* Let the browser's last status poll see "done" before the server stops. */
    if (host_on_main_thread()) {
        for(int i=0;i<15;i++) @autoreleasepool {CFRunLoopRunInMode(kCFRunLoopDefaultMode,0.1,true);}
    } else {
        CFAbsoluteTime deadline = CFAbsoluteTimeGetCurrent() + 1.5;
        host_modal_wait(0.1, ^bool { return CFAbsoluteTimeGetCurrent() >= deadline; });
    }
    host_tv_upload_stop();
    host_main_sync(^{ window.hidden=YES;window.rootViewController=nil; });
}

/* an already-imported game's one-time upscaling bar (host_texture_upscale_first_run_phase): the import screen with
   only the progress, no upload server */
static void host_tv_upscale_only(const char *root) {
    documents=[NSString stringWithUTF8String:root];
    atomic_store(&skip_textures,0);atomic_store(&preparing_textures,1);atomic_store(&menu_phase_textures,1);
    host_tv_status_set(import_extracting,0,0,host_player_text(_text_import_upscaling));
    __block HaloTVImportController *controller;
    __block UIWindow *window;
    host_main_sync(^{
        UIWindowScene *scene=nil;
        for(UIScene *candidate in UIApplication.sharedApplication.connectedScenes)
            if([candidate isKindOfClass:UIWindowScene.class]) {scene=(UIWindowScene *)candidate;break;}
        if(!scene)return;
        controller=[HaloTVImportController new];
        window=[[UIWindow alloc] initWithWindowScene:scene];window.frame=scene.coordinateSpace.bounds;
        window.windowLevel=UIWindowLevelNormal+2;window.rootViewController=controller;[window makeKeyAndVisible];
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0),^{
            host_texture_upscale_prepare_import(documents.fileSystemRepresentation,upscale_progress,NULL);
            atomic_store(&preparing_textures,0);atomic_store(&menu_phase_textures,0);atomic_store(&upscale_tick,-1);atomic_store(&upscale_detail,NULL);
            host_tv_status_set(import_done,1,1,@"Done");
        });
    });
    if (!window) return;
    if (!host_on_main_thread()) {
        host_modal_wait(0.1, ^bool { return [controller refresh]; });
    } else {
        while(![controller refresh]) @autoreleasepool {CFRunLoopRunInMode(kCFRunLoopDefaultMode,0.1,true);}
    }
    host_main_sync(^{ window.hidden=YES;window.rootViewController=nil; });
}

/* tvOS: the player's XISO is imported into root/maps over the local network
   (host_tv_import, above). */
void host_ios_prepare_assets(const char *root) {
    NSString *imported=[[NSString stringWithUTF8String:root] stringByAppendingPathComponent:@"maps"];
    char reason[1024]={0};
    /* Caches is purgeable, so the import runs again if tvOS evicted the maps. That is the intended recovery: the
       game data is the player's own disc image and cannot be fetched, only imported again. */
    if(!xiso_maps_ready(imported.fileSystemRepresentation,reason,sizeof(reason))){
        host_logf(HOST_LOG_INFO,"maps: game data is missing or incomplete (" HOST_LOG_PRIVATE "); asking for the disc image again",reason[0]?reason:"no reason given");
        reason[0]=0;
        host_tv_import(root);
    }
    else if(host_texture_upscale_first_run_phase(root))host_tv_upscale_only(root);
    if(!xiso_maps_ready(imported.fileSystemRepresentation,reason,sizeof(reason)))
        host_fatal_text(host_player_text_filled(_text_fatal_maps_unusable,
            PLAYER_TEXT_STRING("reason", reason)).UTF8String, "The imported maps are not usable (" HOST_LOG_PRIVATE ").",reason);
    host_logf(HOST_LOG_INFO,"maps: " HOST_LOG_PRIVATE,imported.fileSystemRepresentation);
}

/* Apple TV keeps its existing network importer; map preparation is currently offered on flat iOS and Mac hosts. */
int host_map_pictures_import_stage(void) { return 0; }
int host_map_pictures_begin_refresh(void) { return 0; }
void host_map_pictures_import_progress(int done,int total,const char *name) { (void)done;(void)total;(void)name; }
void host_map_pictures_import_done(int rendered,int cached,int failed) { (void)rendered;(void)cached;(void)failed; }

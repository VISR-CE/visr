/* Native Files picker and transactional XISO import before the game starts. */
#import <UIKit/UIKit.h>
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>
#import "host_text.h"
#include "ios_host.h"
#include "host_modal_wait.h"
#include "xiso.h"
#import "host_orientation.h"
#include "host_astc_store.h"
#include "host_texture_upscale.h"
#include "texture_upscale_schedule.h"
#import "host_upscale_tick.h"
#import "host_import_source.h"
#include "host_map_pictures_progress.h"
#include "host_player_text.h"
#include <stdatomic.h>
#include <string.h>

#if !__has_feature(objc_arc)
#error The asynchronous importer requires Objective-C ARC.
#endif

/* Kept in the data root, beside maps, so a relaunch resumes an interrupted stage. */
static NSString *pictures_marker;
/* the data folder host_ios_prepare_assets was given, for a stage started later from the main menu */
static NSString *import_documents;
static atomic_int pictures_pending;
static UIWindow *pictures_window;
static BOOL pictures_previous_idle_timer;

static BOOL pictures_supported(void) {
#if TARGET_OS_VISION
    /* Compositor Services owns stereo presentation; this stage uses flat offscreen frames. */
    return NO;
#else
    return YES;
#endif
}
/* NO when the marker cannot be saved (a full disk); a refresh from the main menu then does not start */
static BOOL pictures_try_mark_pending(NSString *root,NSError **error) {
    if (!pictures_supported()) return YES;
    pictures_marker=[root stringByAppendingPathComponent:@".map-pictures-pending"];
    return [@"VISR map pictures v1" writeToFile:pictures_marker atomically:YES encoding:NSUTF8StringEncoding error:error];
}
static void pictures_mark_pending(NSString *root) {
    NSError *error=nil;
    if (!pictures_try_mark_pending(root,&error))
        host_fatal_text(host_player_text_filled(_text_fatal_save_progress,
            PLAYER_TEXT_STRING("error", error.localizedDescription.UTF8String)).UTF8String,
            "Could not save map preparation progress: " HOST_LOG_PRIVATE, error.localizedDescription.UTF8String);
}

@interface HaloImportController : HaloLandscapeController <UIDocumentPickerDelegate>
@property(nonatomic, copy) NSString *documents;
@property(nonatomic, strong) UILabel *statusLabel;
@property(nonatomic, strong) UILabel *introLabel;
@property(nonatomic, strong) UIButton *chooseButton;
@property(nonatomic, strong) UIButton *cancelButton;
@property(nonatomic, strong) UIButton *retryButton;
@property(nonatomic, strong) UIStackView *stack, *actions;
@property(nonatomic, strong) UIView *actionArea;
@property(nonatomic, copy) NSArray *layoutInputs;
@property(nonatomic, strong) NSLayoutConstraint *iconSize, *statusReserve, *topPadding, *bottomPadding, *actionsWidth;
@property(atomic) BOOL retryRequested; /* Try Again pressed, read by the import worker */
@property(nonatomic, strong) UIProgressView *progress;
@property(nonatomic, strong) HaloUpscaleTick *tick; /* "ready to start" on the upscaling bar */
@property(nonatomic, strong) UIActivityIndicatorView *spinner;
@property(nonatomic, strong) NSURL *pendingImage;
@property(atomic) BOOL cancelled;
@property(atomic, strong) NSFileCoordinator *coordinator;
@property(nonatomic) BOOL importing;
@property(nonatomic) BOOL ready;
@property(nonatomic) BOOL preparingMaps;
@property(atomic) BOOL extracted; /* this launch extracted the disc: the map pictures take the bar's last part */
- (void)prepareMaps;
@property(atomic) BOOL upscaling; /* the upscaling phase is on screen */
@property(nonatomic) UIBackgroundTaskIdentifier backgroundTask;
@property(nonatomic) double lastProgressTime; /* extraction thread only */
@end

static int import_progress(void *context, const char *file, uint64_t done, uint64_t total) {
    HaloImportController *controller=(__bridge HaloImportController *)context;
    if (controller.cancelled) return 0;
    double now=NSProcessInfo.processInfo.systemUptime;
    if (done!=total && done && now-controller.lastProgressTime<0.1) return 1;
    controller.lastProgressTime=now;
    NSString *name=host_text(file);
    float fraction=total?(float)((double)done/total):0;
    dispatch_async(dispatch_get_main_queue(), ^{
        controller.progress.hidden=NO;
        [controller.spinner stopAnimating];
        controller.progress.progress=host_import_bar_fraction(HOST_IMPORT_BAR_EXTRACT,fraction,1);
        controller.statusLabel.text=host_player_text_filled(_text_import_importing_file,PLAYER_TEXT_STRING("file",name.UTF8String));
    });
    return 1;
}

static int texture_progress(void *context,uint64_t done,uint64_t total) {
    HaloImportController *controller=(__bridge HaloImportController *)context;
    if(controller.cancelled)return 0;
    double now=NSProcessInfo.processInfo.systemUptime;
    if(now-controller.lastProgressTime<0.1)return 1;controller.lastProgressTime=now;
    dispatch_async(dispatch_get_main_queue(),^{
        controller.progress.hidden=NO;[controller.spinner stopAnimating];
        controller.progress.progress=host_import_bar_fraction(HOST_IMPORT_BAR_TEXTURES,total?(float)done/total:0,1);
        controller.statusLabel.text=host_player_text(_text_import_preparing_textures);
        [controller.cancelButton setTitle:host_player_text(_text_import_start_playing) forState:UIControlStateNormal];
    });return 1;
}
/* Start playing as a filled button in the bar's blue, the size of Choose XISO: the plain text button it replaces was a
   small target that a Mac's mouse missed (a Catalyst build did not respond to clicks on it) */
static void start_playing_style(UIButton *button) {
    UIButtonConfiguration *style=UIButtonConfiguration.filledButtonConfiguration;
    style.title=host_player_text(_text_import_start_playing);style.baseBackgroundColor=halo_upscale_bar_blue();style.baseForegroundColor=UIColor.blackColor;
    style.cornerStyle=UIButtonConfigurationCornerStyleLarge;style.contentInsets=NSDirectionalEdgeInsetsMake(14,24,14,24);
    button.configuration=style;
    /* (a configuration's title is not the button's accessibility label on the Mac: VoiceOver and other assistive tools
       found an unnamed button) */
    button.accessibilityLabel=host_player_text(_text_import_start_playing);
}
/* the on-device upscaler's import phase (rule 2): the same bar and the same "Start playing" skip */
static int upscale_progress(void *context,const struct host_texture_upscale_import_status *status) {
    HaloImportController *controller=(__bridge HaloImportController *)context;
    controller.upscaling=YES;
    /* (the main menu's textures come first; Skip is not offered, and a cancel is not honored, until they are made) */
    int menu_phase=status->menu_phase;
    if(controller.cancelled&&!menu_phase)return 0;
    double now=NSProcessInfo.processInfo.systemUptime;
    if(now-controller.lastProgressTime<0.1)return 1;controller.lastProgressTime=now;
    float fraction=(float)status->fraction;double tick=status->tick;
    NSString *message=status->message?@(status->message):nil,*detail=status->detail?@(status->detail):nil;
    if(status->retry_note)detail=@(status->retry_note);
#if TARGET_OS_MACCATALYST
    if(status->needed_bytes){
        NSString *found=[NSByteCountFormatter stringFromByteCount:(int64_t)status->found_bytes countStyle:NSByteCountFormatterCountStyleFile];
        NSString *needed=[NSByteCountFormatter stringFromByteCount:(int64_t)status->needed_bytes countStyle:NSByteCountFormatterCountStyleFile];
        char line[512];
        texture_upscale_import_storage_line(line,sizeof(line),found.UTF8String,needed.UTF8String,status->retry_note!=NULL);
        detail=[NSString stringWithFormat:@"%@\n%@",host_text(line),host_text(TEXTURE_UPSCALE_IMPORT_NO_STORAGE_DETAIL)];
    }
#endif
    BOOL can_retry=status->can_retry;
    /* (decided here, on the import worker, from the controller's atomic flags: the screen is updated asynchronously, so a
       main thread that is held, as when the app is in the background, never holds the import with it) */
    int action=HOST_TEXTURE_UPSCALE_WAIT;
    BOOL requested=NO;
    @synchronized(controller){requested=controller.retryRequested;controller.retryRequested=NO;}
    if(requested)action=HOST_TEXTURE_UPSCALE_TRY_AGAIN;
    dispatch_async(dispatch_get_main_queue(),^{
        controller.progress.hidden=NO;[controller.spinner stopAnimating];
        controller.progress.progress=fraction;
        /* one bar over the setup and the whole set: gray until the main menu's textures are made, then blue with Start
           playing; "ready to start" marks where that happens */
        controller.progress.progressTintColor=menu_phase?UIColor.systemGrayColor:halo_upscale_bar_blue();
        /* the work refused (no storage, too warm): the line says so in place of the bar, which keeps its place */
        controller.progress.alpha=message?0:1;
        [controller.tick setPosition:message?-1:tick];
        if(message){
            NSMutableAttributedString *text=[[NSMutableAttributedString alloc] initWithString:message
                attributes:@{NSFontAttributeName:controller.statusLabel.font,NSForegroundColorAttributeName:UIColor.labelColor}];
            if(detail)[text appendAttributedString:[[NSAttributedString alloc] initWithString:[@"\n" stringByAppendingString:detail]
                attributes:@{NSFontAttributeName:[UIFont preferredFontForTextStyle:UIFontTextStyleCaption1],NSForegroundColorAttributeName:UIColor.secondaryLabelColor}]];
            controller.statusLabel.attributedText=text;
        }
        /* (rounded down: 100% only when every texture is made) */
        else controller.statusLabel.text=host_player_text_filled(_text_import_upscaling_percent, PLAYER_TEXT_NUMBER("percent", (int)floor(fraction*100)));
        /* (the button keeps its place while it waits, so nothing on the screen moves when it appears) */
        if(!controller.cancelButton.configuration||![controller.cancelButton.configuration.title isEqual:host_player_text(_text_import_start_playing)])start_playing_style(controller.cancelButton);
        controller.cancelButton.hidden=NO;controller.cancelButton.alpha=menu_phase?0:1;
        controller.cancelButton.enabled=!menu_phase&&!controller.cancelled;controller.cancelButton.accessibilityElementsHidden=menu_phase;
        controller.retryButton.hidden=message==nil;
        controller.retryButton.alpha=message?1:0;controller.retryButton.accessibilityElementsHidden=!message;
        [controller.view setNeedsLayout];
        controller.retryButton.enabled=can_retry&&!requested&&!controller.cancelled&&!controller.retryRequested;
    });return action;
}
@implementation HaloImportController
- (void)viewDidLoad {
    [super viewDidLoad];
    self.backgroundTask=UIBackgroundTaskInvalid;
    self.view.backgroundColor=[UIColor colorWithRed:0.025 green:0.045 blue:0.055 alpha:1];
    self.overrideUserInterfaceStyle=UIUserInterfaceStyleDark;
    UIScrollView *scroll=[UIScrollView new];scroll.translatesAutoresizingMaskIntoConstraints=NO;
    [self.view addSubview:scroll];
    UIView *content=[UIView new];content.translatesAutoresizingMaskIntoConstraints=NO;[scroll addSubview:content];
    UIStackView *stack=[UIStackView new];self.stack=stack;stack.axis=UILayoutConstraintAxisVertical;stack.spacing=14;
    stack.alignment=UIStackViewAlignmentCenter;stack.translatesAutoresizingMaskIntoConstraints=NO;[content addSubview:stack];
    UIImageView *icon=[[UIImageView alloc] initWithImage:[UIImage imageNamed:@"AppIcon60x60"]];
    icon.contentMode=UIViewContentModeScaleAspectFill;icon.clipsToBounds=YES;icon.layer.cornerRadius=16;
    self.iconSize=[icon.heightAnchor constraintEqualToConstant:72];self.iconSize.active=YES;
    [icon.widthAnchor constraintEqualToAnchor:icon.heightAnchor].active=YES;
    /* visionOS's layered icon has no AppIcon60x60 image */
    if(icon.image)[stack addArrangedSubview:icon];
    UILabel *title=[UILabel new];title.text=@"VISR";title.font=[UIFont preferredFontForTextStyle:UIFontTextStyleLargeTitle];
    title.adjustsFontForContentSizeCategory=YES;title.numberOfLines=0;
    title.textAlignment=NSTextAlignmentCenter;[stack addArrangedSubview:title];
    [title.widthAnchor constraintEqualToAnchor:stack.widthAnchor].active=YES;
    UILabel *body=[UILabel new];self.introLabel=body;body.text=host_player_text(_text_import_choose_own);
    body.font=[UIFont preferredFontForTextStyle:UIFontTextStyleBody];body.adjustsFontForContentSizeCategory=YES;
    body.numberOfLines=0;body.textAlignment=NSTextAlignmentCenter;body.textColor=UIColor.secondaryLabelColor;[stack addArrangedSubview:body];
    [body.widthAnchor constraintEqualToAnchor:stack.widthAnchor].active=YES;
    self.chooseButton=[UIButton buttonWithType:UIButtonTypeSystem];
    UIButtonConfiguration *style=UIButtonConfiguration.filledButtonConfiguration;
    style.title=host_player_text(_text_import_choose_xiso);style.baseBackgroundColor=[UIColor colorWithRed:0.36 green:0.65 blue:0.31 alpha:1];
    style.baseForegroundColor=UIColor.blackColor;style.cornerStyle=UIButtonConfigurationCornerStyleLarge;
    style.contentInsets=NSDirectionalEdgeInsetsMake(14,24,14,24);self.chooseButton.configuration=style;
    self.chooseButton.accessibilityIdentifier=@"chooseXISO";
    [self.chooseButton addTarget:self action:@selector(chooseImage) forControlEvents:UIControlEventTouchUpInside];[stack addArrangedSubview:self.chooseButton];
    self.statusLabel=[UILabel new];self.statusLabel.font=[UIFont preferredFontForTextStyle:UIFontTextStyleFootnote];
    self.statusLabel.adjustsFontForContentSizeCategory=YES;self.statusLabel.numberOfLines=0;self.statusLabel.textAlignment=NSTextAlignmentCenter;
    self.statusLabel.text=host_player_text(_text_import_kinds);
    self.statusLabel.accessibilityIdentifier=@"importStatus";[stack addArrangedSubview:self.statusLabel];
    /* Keep space for refusal details when it fits; longer text must retain its intrinsic height. */
    [self.statusLabel.widthAnchor constraintEqualToAnchor:stack.widthAnchor].active=YES;
    self.statusReserve=[self.statusLabel.heightAnchor constraintGreaterThanOrEqualToConstant:96];
    self.statusReserve.active=YES;
    self.spinner=[[UIActivityIndicatorView alloc] initWithActivityIndicatorStyle:UIActivityIndicatorViewStyleMedium];
    self.spinner.hidesWhenStopped=YES;[stack addArrangedSubview:self.spinner];
    self.progress=[[UIProgressView alloc] initWithProgressViewStyle:UIProgressViewStyleDefault];self.progress.hidden=YES;
    self.progress.accessibilityLabel=host_player_text(_text_import_progress);[stack addArrangedSubview:self.progress];
    [self.progress.widthAnchor constraintEqualToAnchor:stack.widthAnchor].active=YES;
    /* (room under the bar for the upscaling phase's "ready to start") */
    self.tick=[HaloUpscaleTick tickOnBar:self.progress];[stack setCustomSpacing:34 afterView:self.progress];
    self.cancelButton=[UIButton buttonWithType:UIButtonTypeSystem];[self.cancelButton setTitle:host_player_text(_text_import_cancel) forState:UIControlStateNormal];
    self.cancelButton.accessibilityIdentifier=@"cancelImport";
    [self.cancelButton addTarget:self action:@selector(cancelImport) forControlEvents:UIControlEventTouchUpInside];
    self.cancelButton.hidden=YES;
    self.retryButton=[UIButton buttonWithType:UIButtonTypeSystem];
    UIButtonConfiguration *retryStyle=UIButtonConfiguration.borderedButtonConfiguration;
    retryStyle.title=host_player_text(_text_import_try_again);retryStyle.cornerStyle=UIButtonConfigurationCornerStyleLarge;
    retryStyle.contentInsets=NSDirectionalEdgeInsetsMake(14,16,14,16);self.retryButton.configuration=retryStyle;
    self.retryButton.hidden=YES;self.retryButton.alpha=0;self.retryButton.enabled=NO;self.retryButton.accessibilityElementsHidden=YES;
    self.retryButton.accessibilityIdentifier=@"retryUpscale";
    [self.retryButton addTarget:self action:@selector(retryUpscale) forControlEvents:UIControlEventTouchUpInside];
    /* Only the transition into a refusal changes the action alignment; notes keep the same constraints. */
    UIView *actionArea=[UIView new];self.actionArea=actionArea;[stack addArrangedSubview:actionArea];
    UIStackView *actions=[[UIStackView alloc] initWithArrangedSubviews:@[self.retryButton,self.cancelButton]];
    self.actions=actions;actions.axis=UILayoutConstraintAxisHorizontal;actions.spacing=12;actions.alignment=UIStackViewAlignmentFill;
    actions.translatesAutoresizingMaskIntoConstraints=NO;[actionArea addSubview:actions];
    self.actionsWidth=[actions.widthAnchor constraintEqualToAnchor:actionArea.widthAnchor];
    [NSLayoutConstraint activateConstraints:@[
        [actionArea.widthAnchor constraintEqualToAnchor:stack.widthAnchor],
        [actions.centerXAnchor constraintEqualToAnchor:actionArea.centerXAnchor],
        [actions.widthAnchor constraintLessThanOrEqualToAnchor:actionArea.widthAnchor],
        [actions.topAnchor constraintEqualToAnchor:actionArea.topAnchor],
        [actions.bottomAnchor constraintEqualToAnchor:actionArea.bottomAnchor]]];
    for(UILabel *label in @[title,body,self.statusLabel])
        [label setContentCompressionResistancePriority:UILayoutPriorityRequired forAxis:UILayoutConstraintAxisVertical];
    for(UIButton *button in @[self.chooseButton,self.cancelButton,self.retryButton]){
        button.titleLabel.numberOfLines=0;button.titleLabel.textAlignment=NSTextAlignmentCenter;
        NSLayoutConstraint *height=[button.heightAnchor constraintGreaterThanOrEqualToConstant:44];
        height.priority=999;height.active=YES;
        [button.widthAnchor constraintLessThanOrEqualToAnchor:stack.widthAnchor].active=YES;
        [button setContentCompressionResistancePriority:UILayoutPriorityRequired forAxis:UILayoutConstraintAxisVertical];
    }
#if TARGET_OS_MACCATALYST
    CGFloat maximumWidth=640;
#else
    CGFloat maximumWidth=520;
#endif
    NSLayoutConstraint *width=[stack.widthAnchor constraintEqualToAnchor:content.widthAnchor constant:-48];width.priority=999;
    self.topPadding=[stack.topAnchor constraintGreaterThanOrEqualToAnchor:content.topAnchor constant:24];
    self.bottomPadding=[stack.bottomAnchor constraintLessThanOrEqualToAnchor:content.bottomAnchor constant:-24];
    [NSLayoutConstraint activateConstraints:@[
        [scroll.topAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.topAnchor],
        [scroll.bottomAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.bottomAnchor],
        [scroll.leadingAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.leadingAnchor],[scroll.trailingAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.trailingAnchor],
        [content.topAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.topAnchor],[content.bottomAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.bottomAnchor],
        [content.leadingAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.leadingAnchor],[content.trailingAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.trailingAnchor],
        [content.widthAnchor constraintEqualToAnchor:scroll.frameLayoutGuide.widthAnchor],[content.heightAnchor constraintGreaterThanOrEqualToAnchor:scroll.frameLayoutGuide.heightAnchor],
        [stack.centerXAnchor constraintEqualToAnchor:content.centerXAnchor],[stack.centerYAnchor constraintEqualToAnchor:content.centerYAnchor],
        self.topPadding,self.bottomPadding,
        [stack.widthAnchor constraintLessThanOrEqualToConstant:maximumWidth],width]];
}
/* Fit the same centered stack before growing the scroll content for accessibility text. Measuring the actual
   labels also handles multiline storage refusals and the button's change from Cancel import to Start playing. */
- (void)viewDidLayoutSubviews {
    [super viewDidLayoutSubviews];
    CGFloat width=MAX(1,self.stack.bounds.size.width);
    CGFloat available=self.view.safeAreaLayoutGuide.layoutFrame.size.height;
    NSArray *inputs=@[@(width),@(available),self.traitCollection.preferredContentSizeCategory,
        self.statusLabel.attributedText?:[[NSAttributedString alloc] initWithString:self.statusLabel.text?:@""],
        @(self.chooseButton.hidden),@(self.introLabel.hidden),@(self.spinner.hidden),@(self.progress.hidden),
        @(self.cancelButton.hidden),@(self.retryButton.hidden),
        self.cancelButton.configuration.title?:[self.cancelButton titleForState:UIControlStateNormal]?:@""];
    if([inputs isEqual:self.layoutInputs])return;
    self.layoutInputs=inputs;
    self.actionArea.hidden=self.cancelButton.hidden&&self.retryButton.hidden;
    CGFloat actionWidth=0;NSUInteger visible=0;
    for(UIButton *button in self.actions.arrangedSubviews){
        if(button.hidden)continue;
        actionWidth+=[button sizeThatFits:CGSizeMake(CGFLOAT_MAX,CGFLOAT_MAX)].width;visible++;
    }
    if(visible>1)actionWidth+=12;
    BOOL vertical=actionWidth>width;
    self.actions.axis=vertical?UILayoutConstraintAxisVertical:UILayoutConstraintAxisHorizontal;
    self.actionsWidth.active=vertical;
    self.stack.spacing=14;self.iconSize.constant=72;self.statusReserve.constant=96;
    CGFloat tickSpacing=[self.tick minimumBottomSpacing];
    [self.stack setCustomSpacing:MAX(34,tickSpacing) afterView:self.progress];
    CGFloat height=[self.stack systemLayoutSizeFittingSize:CGSizeMake(width,UILayoutFittingCompressedSize.height)
        withHorizontalFittingPriority:UILayoutPriorityRequired verticalFittingPriority:UILayoutPriorityFittingSizeLevel].height;
    BOOL compact=height+48>available;
    if(compact){
        self.stack.spacing=6;self.iconSize.constant=40;self.statusReserve.constant=0;
        [self.stack setCustomSpacing:tickSpacing afterView:self.progress];
    }
    self.topPadding.constant=compact?8:24;self.bottomPadding.constant=compact?-8:-24;
}
- (void)viewDidAppear:(BOOL)animated {
    [super viewDidAppear:animated];
    /* (first responder, so a keyboard's Return reaches keyCommands) */
    [self becomeFirstResponder];
    if (self.pendingImage && !self.importing) {NSURL *url=self.pendingImage;self.pendingImage=nil;[self importImage:url];}
}
- (void)chooseImage {
    if (self.importing) return;
    /* Some Files providers classify .xiso as generic data. Validate the file's
       contents ourselves, allowing both that type and normal ISO disk images. */
    UIDocumentPickerViewController *picker=[[HaloLandscapeDocumentPicker alloc] initForOpeningContentTypes:@[UTTypeData] asCopy:NO];
    picker.delegate=self;picker.allowsMultipleSelection=NO;
    [self presentViewController:picker animated:YES completion:nil];
}
- (void)documentPicker:(UIDocumentPickerViewController *)controller didPickDocumentsAtURLs:(NSArray<NSURL *> *)urls {
    (void)controller;if (urls.count) [self importImage:urls.firstObject];
}
- (void)documentPickerWasCancelled:(UIDocumentPickerViewController *)controller {
    (void)controller;self.statusLabel.text=host_player_text(_text_import_choose_later);
}
/* Development only (HALO_TEXTURE_UPSCALE_IMPORT_PHASE): the import's upscaling phase alone, over game data already
   imported, so a device test can reach it, and its continued processing, without importing the disc again. */
- (void)upscalePhaseOnly {
    self.importing=YES;self.cancelled=NO;self.lastProgressTime=0;
    self.chooseButton.hidden=YES;self.introLabel.hidden=YES;self.cancelButton.hidden=NO;self.cancelButton.enabled=YES;
    start_playing_style(self.cancelButton);
    /* (Skip appears once the main menu's textures are made; until then it keeps its place, unseen) */
    self.cancelButton.alpha=0;self.cancelButton.enabled=NO;self.cancelButton.accessibilityElementsHidden=YES;
    self.progress.progressTintColor=UIColor.systemGrayColor;self.statusLabel.text=host_player_text(_text_import_upscaling);[self.spinner startAnimating];
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0),^{
        host_texture_upscale_prepare_import(self.documents.fileSystemRepresentation,upscale_progress,(__bridge void *)self);
        dispatch_async(dispatch_get_main_queue(),^{
            [self.spinner stopAnimating];self.importing=NO;self.ready=YES;
        });
    });
}
- (void)prepareMaps {
    [self loadViewIfNeeded];
    self.preparingMaps=YES;self.upscaling=NO;self.cancelled=NO;self.importing=YES;
    self.chooseButton.hidden=YES;self.introLabel.hidden=YES;
    self.cancelButton.hidden=YES;self.cancelButton.enabled=NO;
    self.retryButton.hidden=YES;self.retryButton.enabled=NO;
    self.progress.hidden=NO;self.progress.alpha=1;self.progress.progress=host_import_bar_fraction(HOST_IMPORT_BAR_PICTURES,0,self.extracted);
    self.progress.progressTintColor=halo_upscale_bar_blue();[self.tick setPosition:-1];
    [self.spinner stopAnimating];self.statusLabel.text=host_player_text(_text_import_maps_starting);
    pictures_previous_idle_timer=UIApplication.sharedApplication.idleTimerDisabled;
    UIApplication.sharedApplication.idleTimerDisabled=YES;
    atomic_store(&pictures_pending,1);
    /* the on-device upscaler runs alongside the pictures (each map's own textures are the originals); its bar follows
       only if it is still going when the last picture is made */
    host_texture_upscale_stage_begin(self.documents.fileSystemRepresentation);
    self.ready=YES;
}
/* after the map pictures: the upscaling bar with Start playing, only while upscaling is still running */
- (void)upscaleAfterMaps {
    self.preparingMaps=NO;self.ready=NO;self.progress.progress=0;
    [self upscalePhaseOnly];
}
- (BOOL)canBecomeFirstResponder { return YES; }
/* Return or Enter presses Start playing once it is offered (a Mac's or an iPad's keyboard) */
- (NSArray<UIKeyCommand *> *)keyCommands {
    NSMutableArray *commands=[NSMutableArray new];
    for(NSString *input in @[@"\r",@"\x03"]){UIKeyCommand *command=[UIKeyCommand keyCommandWithInput:input modifierFlags:0 action:@selector(startPlayingKey:)];
        command.wantsPriorityOverSystemBehavior=YES;[commands addObject:command];}
    return commands;
}
- (void)startPlayingKey:(UIKeyCommand *)command {
    (void)command;
    if(self.upscaling&&!self.cancelButton.hidden&&self.cancelButton.alpha>0&&self.cancelButton.enabled)[self cancelImport];
}
- (void)retryUpscale {
    if(!self.retryButton.enabled)return;
    self.retryButton.enabled=NO;@synchronized(self){self.retryRequested=YES;}
}
- (void)cancelImport {if(self.preparingMaps)return;self.cancelled=YES;[self.coordinator cancel];self.cancelButton.enabled=NO;self.retryButton.enabled=NO;self.statusLabel.text=self.upscaling?host_player_text(_text_import_starting):host_player_text(_text_import_canceling);}
- (void)importImage:(NSURL *)url {
    if (self.importing) return;
    self.importing=YES;self.cancelled=NO;self.lastProgressTime=0;self.extracted=YES;
    self.chooseButton.hidden=YES;self.introLabel.hidden=YES;self.cancelButton.hidden=NO;self.cancelButton.enabled=YES;
    self.progress.hidden=YES;self.progress.progress=0;[self.spinner startAnimating];
    self.statusLabel.text=host_player_text(_text_import_opening);
    BOOL scoped=[url startAccessingSecurityScopedResource];
    self.backgroundTask=[UIApplication.sharedApplication beginBackgroundTaskWithName:host_player_text(_text_import_title) expirationHandler:^{
        /* the disc's extraction stops; the upscaling phase does not (iOS 26's continued processing carries it, where
           there is one, and otherwise it goes on in the menus): only the extra background time ends */
        if(!self.upscaling){self.cancelled=YES;[self.coordinator cancel];}
        if(self.backgroundTask!=UIBackgroundTaskInvalid){[UIApplication.sharedApplication endBackgroundTask:self.backgroundTask];self.backgroundTask=UIBackgroundTaskInvalid;}}];
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0), ^{
        @autoreleasepool {
            NSFileManager *files=NSFileManager.defaultManager;
            NSString *staging=[self.documents stringByAppendingPathComponent:[@".halo-import-" stringByAppendingString:NSUUID.UUID.UUIDString]];
            NSError *folderError=nil;__block NSString *failure=nil;__block BOOL imported=NO;
            if (![files createDirectoryAtPath:staging withIntermediateDirectories:NO attributes:nil error:&folderError]) failure=host_player_text(_text_disc_image_import_folder_failed);
            if (!failure) {
                [@"Halo XISO import v1" writeToFile:[staging stringByAppendingPathComponent:@"owner.txt"] atomically:YES encoding:NSUTF8StringEncoding error:nil];
                [[NSURL fileURLWithPath:staging] setResourceValue:@YES forKey:NSURLIsExcludedFromBackupKey error:nil];
                NSFileCoordinator *coordinator=[[NSFileCoordinator alloc] initWithFilePresenter:nil];NSError *coordinationError=nil;
                self.coordinator=coordinator;
                if (self.cancelled) [coordinator cancel];
                [coordinator coordinateReadingItemAtURL:url options:0 error:&coordinationError byAccessor:^(NSURL *readable) {
                    char error[1024]={0};
                    if (self.cancelled) {failure=host_player_text(_text_import_canceled);return;}
                    imported=xiso_extract_maps(readable.fileSystemRepresentation,staging.fileSystemRepresentation,import_progress,(__bridge void *)self,error,sizeof(error));
                    if (!imported) failure=host_text(error);
                }];
                if (coordinationError) {imported=NO;failure=self.cancelled?host_player_text(_text_import_canceled):host_player_text(_text_import_no_access);}
                self.coordinator=nil;
            }
            if (imported && self.cancelled) {imported=NO;failure=host_player_text(_text_import_canceled);}
            if (imported) {
                NSString *target=[self.documents stringByAppendingPathComponent:@"maps"];
                NSString *source=[staging stringByAppendingPathComponent:@"maps"];
                NSString *backup=[staging stringByAppendingPathComponent:@"previous-maps"];
                NSError *moveError=nil;
                BOOL existing=[files fileExistsAtPath:target];
                if (existing && ![files moveItemAtPath:target toPath:backup error:&moveError]) {imported=NO;failure=host_player_text(_text_import_not_replaced);}
                if (imported && ![files moveItemAtPath:source toPath:target error:&moveError]) {
                    imported=NO;failure=host_player_text(_text_import_not_finished);
                    if (existing && ![files moveItemAtPath:backup toPath:target error:nil])
                        failure=@"Could not finish the import. Existing maps remain in the import backup folder.";
                }
                if (imported) {
                    /* the intro and credits movies, when the build plays them and the disc has them
                       (xiso.c); a bink folder already here is the player's own and stays */
                    NSString *movies=[self.documents stringByAppendingPathComponent:@"bink"];
                    if ([files fileExistsAtPath:[staging stringByAppendingPathComponent:@"bink"]] && ![files fileExistsAtPath:movies] &&
                        [files moveItemAtPath:[staging stringByAppendingPathComponent:@"bink"] toPath:movies error:nil])
                        [[NSURL fileURLWithPath:movies] setResourceValue:@YES forKey:NSURLIsExcludedFromBackupKey error:nil];
                    NSURL *mapsURL=[NSURL fileURLWithPath:target];[mapsURL setResourceValue:@YES forKey:NSURLIsExcludedFromBackupKey error:nil];
                    /* Catalyst's data root can be a player-owned folder. Only mobile platforms have private Documents. */
                    NSString *privateDocuments=nil;
#if !TARGET_OS_MACCATALYST
                    privateDocuments=NSSearchPathForDirectoriesInDomains(NSDocumentDirectory,NSUserDomainMask,YES).firstObject;
#endif
                    enum host_import_source_result cleanup=host_import_remove_source(url,self.documents,privateDocuments,
                        imported,^BOOL{return self.cancelled;});
                    if(cleanup==HOST_IMPORT_SOURCE_REMOVED)
                        host_logf(HOST_LOG_INFO,"Removed imported disc image from VISR's Documents folder");
                    else if(cleanup==HOST_IMPORT_SOURCE_REMOVE_FAILED)
                        host_logf(HOST_LOG_WARN,"Could not remove imported disc image from VISR's Documents folder");
                    /* Successful completion marker used only for diagnostics; game data stays separate. */
                    host_logf(HOST_LOG_INFO,"XISO import complete; original map bytes preserved");
                    /* Persist before the texture work too: interruption there must still prepare pictures next launch. */
                    pictures_mark_pending(self.documents);
                    host_astc_store_prepare_import(self.documents.fileSystemRepresentation,texture_progress,(__bridge void *)self);
                    /* where the map pictures are made, upscaling runs alongside them and its bar comes after (prepareMaps) */
                    if(!pictures_supported())
                        host_texture_upscale_prepare_import(self.documents.fileSystemRepresentation,upscale_progress,(__bridge void *)self);
                }
                /* Preserve the backup if an unexpected restore failure left it here. */
                if (!imported && [files fileExistsAtPath:backup]) staging=nil;
            }
            if (staging) [files removeItemAtPath:staging error:nil];
            if (scoped) [url stopAccessingSecurityScopedResource];
            dispatch_async(dispatch_get_main_queue(), ^{
                [self.spinner stopAnimating];self.cancelButton.hidden=YES;self.importing=NO;
                if (self.backgroundTask!=UIBackgroundTaskInvalid) { [UIApplication.sharedApplication endBackgroundTask:self.backgroundTask];self.backgroundTask=UIBackgroundTaskInvalid; }
                if (imported) {
                    if(pictures_supported())[self prepareMaps];
                    else {self.statusLabel.text=host_player_text(_text_import_ready);self.ready=YES;}
                }
                else {self.statusLabel.text=failure?:host_player_text(_text_import_not_imported);self.chooseButton.hidden=NO;self.introLabel.hidden=NO;self.progress.hidden=YES;}
            });
        }
    });
}
@end

void host_ios_prepare_assets(const char *root) {
    NSString *documents=[NSString stringWithUTF8String:root];
    import_documents=documents;
    pictures_marker=[documents stringByAppendingPathComponent:@".map-pictures-pending"];
    NSFileManager *files=NSFileManager.defaultManager;
    NSString *maps=[documents stringByAppendingPathComponent:@"maps"];
    /* Recover only directories carrying our own marker. Interrupted copies
       can be discarded; a displaced maps folder is restored before retrying. */
    for (NSString *name in [files contentsOfDirectoryAtPath:documents error:nil]) {
        if (![name hasPrefix:@".halo-import-"] || ![[NSUUID alloc] initWithUUIDString:[name substringFromIndex:13]]) continue;
        NSString *staging=[documents stringByAppendingPathComponent:name];
        if (![[NSString stringWithContentsOfFile:[staging stringByAppendingPathComponent:@"owner.txt"] encoding:NSUTF8StringEncoding error:nil] isEqualToString:@"Halo XISO import v1"]) continue;
        NSString *backup=[staging stringByAppendingPathComponent:@"previous-maps"];
        if ([files fileExistsAtPath:backup]) {
            if (![files fileExistsAtPath:maps]) [files moveItemAtPath:backup toPath:maps error:nil];
            if ([files fileExistsAtPath:backup] && !xiso_maps_ready(maps.fileSystemRepresentation,NULL,0)) continue;
        }
        [files removeItemAtPath:staging error:nil];
    }
    char reason[1024]={0};
    BOOL upscale_phase=NO,picture_phase=NO;
    if (xiso_maps_ready(maps.fileSystemRepresentation,reason,sizeof(reason))) {
        BOOL forced=NO;
#ifdef HALO_DEVELOPMENT_HOOKS
        forced=getenv("HALO_TEXTURE_UPSCALE_IMPORT_PHASE")!=NULL;   /* (the development switch is compiled out otherwise) */
        const char *picture_force=getenv("HALO_MAP_PICTURES_IMPORT_STAGE");
        if(picture_force&&!strcmp(picture_force,"1"))pictures_mark_pending(documents);
#endif
        picture_phase=pictures_supported()&&[files fileExistsAtPath:pictures_marker];
        /* a game imported before the upscaling bar existed shows it once, where upscaling is on */
        if(forced||host_texture_upscale_first_run_phase(root)){
            host_texture_upscale_init(root);
            upscale_phase=host_texture_upscale_enabled();
        }
        if(!picture_phase&&!upscale_phase)return;
    }
    __block HaloImportController *controller;
    __block UIWindow *window;
    host_main_sync(^{
        UIWindowScene *scene=nil;
        for (UIScene *candidate in UIApplication.sharedApplication.connectedScenes)
            if ([candidate isKindOfClass:UIWindowScene.class]) {scene=(UIWindowScene *)candidate;break;}
        if (!scene) host_fatal_text(player_text(_text_fatal_import_screen), "Could not open the game import screen.");
        controller=[HaloImportController new];controller.documents=documents;
        /* Dropping an XISO into the app with Finder/Files also works. Only choose
           automatically when exactly one image is present; cleanup follows verified import. */
        NSMutableArray<NSURL *> *images=[NSMutableArray new];
        for (NSString *directory in @[documents,[documents stringByAppendingPathComponent:@"Inbox"]]) {
            for (NSURL *url in [files contentsOfDirectoryAtURL:[NSURL fileURLWithPath:directory] includingPropertiesForKeys:@[NSURLIsRegularFileKey] options:NSDirectoryEnumerationSkipsHiddenFiles error:nil]) {
                NSString *extension=url.pathExtension.lowercaseString;NSNumber *regular=nil;[url getResourceValue:&regular forKey:NSURLIsRegularFileKey error:nil];
                if (regular.boolValue && ([extension isEqualToString:@"iso"] || [extension isEqualToString:@"xiso"])) [images addObject:url];
            }
        }
        if (images.count==1 && !upscale_phase && !picture_phase) controller.pendingImage=images.firstObject;
        window=[[UIWindow alloc] initWithWindowScene:scene];window.frame=scene.coordinateSpace.bounds;
        window.windowLevel=UIWindowLevelNormal+2;window.rootViewController=controller;[window makeKeyAndVisible];
        /* the pictures first, with upscaling alongside them; its own bar follows if it is still running */
        if(picture_phase)[controller prepareMaps];
        else if(upscale_phase)[controller upscalePhaseOnly];
    });
    if (!host_on_main_thread()) {
        host_modal_wait(0.01, ^bool { return controller.ready; });
    } else {
        while (!controller.ready) {
            @autoreleasepool {
                /* Like SDL's UIKit event pump, service tracking as well as the
                   default mode so controls inside the scroll view receive taps. */
                CFRunLoopRunInMode(kCFRunLoopDefaultMode,0.01,true);
                CFRunLoopRunInMode((__bridge CFStringRef)UITrackingRunLoopMode,0.01,true);
            }
        }
    }
    if(atomic_load(&pictures_pending))pictures_window=window;
    else host_main_sync(^{ window.hidden=YES;window.rootViewController=nil; });
}

int host_map_pictures_import_stage(void) { return atomic_load(&pictures_pending); }
/* A launch whose cached pictures are stale or missing (the guest found out at the main menu): the same stage a disc
   import runs, started from the menu. The marker lets a quit during it resume at the next launch. 1 once it is up. */
int host_map_pictures_begin_refresh(void) {
    __block int started=0;
    if(!pictures_supported())return 0;
    host_main_sync(^{
        if(atomic_load(&pictures_pending)){started=1;return;}
        if(!import_documents.length)return;
        UIWindowScene *scene=nil;
        for (UIScene *candidate in UIApplication.sharedApplication.connectedScenes)
            if ([candidate isKindOfClass:UIWindowScene.class]) {scene=(UIWindowScene *)candidate;break;}
        if(!scene)return;
        HaloImportController *controller=[HaloImportController new];controller.documents=import_documents;
        UIWindow *window=[[UIWindow alloc] initWithWindowScene:scene];window.frame=scene.coordinateSpace.bounds;
        window.windowLevel=UIWindowLevelNormal+2;window.rootViewController=controller;[window makeKeyAndVisible];
        NSError *error=nil;
        if(!pictures_try_mark_pending(import_documents,&error)){
            host_logf(HOST_LOG_WARN, "Map refresh not started: " HOST_LOG_FAILURE, HOST_LOG_FAILURE_OF(error));
            window.hidden=YES;window.rootViewController=nil;return;
        }
        [controller prepareMaps];
        pictures_window=window;started=1;
    });
    return started;
}
void host_map_pictures_import_progress(int done,int total,const char *name) {
    (void)name;
    dispatch_async(dispatch_get_main_queue(),^{
        if(!atomic_load(&pictures_pending))return;
        HaloImportController *controller=(HaloImportController *)pictures_window.rootViewController;
        controller.statusLabel.text=host_player_text_filled(_text_import_maps, PLAYER_TEXT_NUMBER("done", MAX(done,0)),
            PLAYER_TEXT_NUMBER("total", MAX(total,0)));
        controller.progress.progress=host_import_bar_fraction(HOST_IMPORT_BAR_PICTURES,host_map_pictures_progress_fraction(done,total),controller.extracted);
    });
}
void host_map_pictures_import_done(int rendered,int cached,int failed) {
    (void)rendered;(void)cached;(void)failed;
    void (^finish)(void)=^{
        if(!atomic_load(&pictures_pending))return;
        host_texture_upscale_stage_end();
        /* upscaling still running: its bar with Start playing, on the same screen, before the menu */
        if(host_texture_upscale_busy()) {
            HaloImportController *controller=(HaloImportController *)pictures_window.rootViewController;
            [controller upscaleAfterMaps];
            while(!controller.ready) {
                @autoreleasepool {
                    CFRunLoopRunInMode(kCFRunLoopDefaultMode,0.01,true);
                    CFRunLoopRunInMode((__bridge CFStringRef)UITrackingRunLoopMode,0.01,true);
                }
            }
        }
        NSError *error=nil;
        if(![NSFileManager.defaultManager removeItemAtPath:pictures_marker error:&error])
            host_logf(HOST_LOG_WARN, "Could not clear map preparation marker: " HOST_LOG_FAILURE, HOST_LOG_FAILURE_OF(error));
        UIWindowScene *scene=pictures_window.windowScene;
        pictures_window.hidden=YES;pictures_window.rootViewController=nil;pictures_window=nil;
        /* SDL created the game window after the importer; it could not be remembered as a previous key window. */
        for(UIWindow *window in scene.windows){
            if(!window.hidden&&window.windowLevel==UIWindowLevelNormal){[window makeKeyWindow];break;}
        }
        UIApplication.sharedApplication.idleTimerDisabled=pictures_previous_idle_timer;
        atomic_store(&pictures_pending,0);
    };
    if(NSThread.isMainThread)finish();else dispatch_sync(dispatch_get_main_queue(),finish);
}

//
//  AppViewController.m
//  AirFloat
//
//  Copyright (c) 2013, Kristian Trenskow All rights reserved.
//
//  Redistribution and use in source and binary forms, with or
//  without modification, are permitted provided that the following
//  conditions are met:
//
//  Redistributions of source code must retain the above copyright
//  notice, this list of conditions and the following disclaimer.
//  Redistributions in binary form must reproduce the above
//  copyright notice, this list of conditions and the following
//  disclaimer in the documentation and/or other materials provided
//  with the distribution. THIS SOFTWARE IS PROVIDED BY THE
//  COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND ANY EXPRESS OR
//  IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
//  WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR
//  PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER
//  OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
//  SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
//  LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS
//  OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
//  CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT,
//  STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
//  ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF
//  ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
//

#import <MediaPlayer/MediaPlayer.h>
#import <libairfloat/webserverconnection.h>
#import <libairfloat/dacpclient.h>
#import <libairfloat/raopsession.h>
#import "UIImage+AirFloatAdditions.h"
#import "AirFloatAppDelegate.h"
#import "AirFloatAdView.h"
#import "AirFloatBarButton.h"
#import "AirFloatScrollingLabel.h"
#import "AirFloatReflectionView.h"
#import "SupportViewController.h"
#import "SettingsViewController.h"
#import "AppViewController.h"

@interface AppViewController () {
    
    raop_server_p _server;
    dacp_client_p _dacp_client;
    UIViewController* _overlaidViewController;
    UIImage* _artworkImage;
    NSString* _albumTitle;
    
}

@property (nonatomic, strong) IBOutlet UIView *containerView;
@property (nonatomic, strong) IBOutlet UIButton* supportButton;
@property (nonatomic, strong) IBOutlet UIButton* settingsButton;
@property (nonatomic, strong) IBOutlet AirFloatAdView* adView;
@property (nonatomic, strong) IBOutlet UIView* topView;
@property (nonatomic, strong) IBOutlet UIView* bottomView;
@property (nonatomic, strong) IBOutlet UIImageView* artworkImageView;
@property (nonatomic, strong) IBOutlet UIImageView* blurredArtworkImageView;
@property (nonatomic, strong) IBOutlet UILabel* trackTitelLabel;
@property (nonatomic, strong) IBOutlet UILabel* artistNameLabel;
@property (nonatomic, strong) IBOutletCollection(UIButton) NSArray* controlButtons;
@property (nonatomic, strong) IBOutlet UIButton* playButton;
@property (nonatomic, strong) IBOutlet UIView* overlaidViewContainer;

- (void)clientStartedRecording;
- (void)clientEndedRecording;
- (void)clientEnded;
- (void)clientUpdatedArtwork:(UIImage *)image;
- (void)clientUpdatedTrackInfo:(NSString *)trackTitle artistName:(NSString *)artistName andAlbumTitle:(NSString *)albumTitle;
- (void)setDacpClient:(NSValue*)pointer;
- (void)updatePlaybackState;
- (void)updateControlsAvailability;
- (void)startDelayedBackgroundTask;

@end

static const int MAXIMUM_BACKGROUND_TASKS = 2;
static int backgroundTaskTimeLimit = 0;
static int backgroundTaskCount = 0;
static BOOL clientIsStreaming = false;
static BOOL recordingUIActive = false;

UIBackgroundTaskIdentifier backgroundTask = 0;
UIBackgroundTaskIdentifier helperBackgroundTask = 0;

void dacpClientControlsBecameAvailable(dacp_client_p client, void* ctx) {
    
    AppViewController* viewController = (AppViewController*)ctx;
    
    [viewController performSelectorOnMainThread:@selector(updateControlsAvailability) withObject:nil waitUntilDone:NO];
    
}

void dacpClientPlaybackStateUpdated(dacp_client_p client, enum dacp_client_playback_state state, void* ctx) {
    
    AppViewController* viewController = (AppViewController*)ctx;
    
    [viewController performSelectorOnMainThread:@selector(updatePlaybackState) withObject:nil waitUntilDone:NO];
    
}

void dacpClientControlsBecameUnavailable(dacp_client_p client, void* ctx) {
    
    AppViewController* viewController = (AppViewController*)ctx;
    
    [viewController performSelectorOnMainThread:@selector(updateControlsAvailability) withObject:nil waitUntilDone:NO];
    
}

void clientStartedRecording(raop_session_p raop_session, void* ctx) {
    
    AppViewController* viewController = (AppViewController*)ctx;
    
    clientIsStreaming = true;
    recordingUIActive = true;
    
    dacp_client_p client = raop_session_get_dacp_client(raop_session);
    
    if (client != NULL) {
        
        NSAutoreleasePool* pool = [[NSAutoreleasePool alloc] init];
        
        /* Pair the raw DACP pointer handoff with the synchronous teardown
           cleanup. This prevents a delayed main-thread selector from writing
           a freed DACP pointer back after an immediate disconnect. */
        [viewController performSelectorOnMainThread:@selector(setDacpClient:) withObject:[NSValue valueWithPointer:client] waitUntilDone:YES];
        
        [pool release];
        
        dacp_client_set_controls_became_available_callback(client, dacpClientControlsBecameAvailable, ctx);
        dacp_client_set_playback_state_changed_callback(client, dacpClientPlaybackStateUpdated, ctx);
        dacp_client_set_controls_became_unavailable_callback(client, dacpClientControlsBecameUnavailable, ctx);
        
    }
    
    [viewController performSelectorOnMainThread:@selector(clientStartedRecording) withObject:nil waitUntilDone:NO];
    
}

void clientEndedRecording(raop_session_p raop_session, void* ctx) {

    AppViewController* viewController = (AppViewController*)ctx;
    recordingUIActive = false;

    if ([UIApplication sharedApplication].applicationState == UIApplicationStateBackground) {
        dispatch_async(dispatch_get_main_queue(), ^{
            UIApplication* application = [UIApplication sharedApplication];
            
            if (backgroundTask != UIBackgroundTaskInvalid) {
                UIBackgroundTaskIdentifier oldTask = backgroundTask;
                backgroundTask = UIBackgroundTaskInvalid;
                [application endBackgroundTask:oldTask];
            }
            
            __block UIBackgroundTaskIdentifier newTask = UIBackgroundTaskInvalid;
            newTask = [application beginBackgroundTaskWithExpirationHandler:^{
                UIBackgroundTaskIdentifier expiredTask = newTask;
                newTask = UIBackgroundTaskInvalid;
                if (backgroundTask == expiredTask)
                    backgroundTask = UIBackgroundTaskInvalid;
                if (expiredTask != UIBackgroundTaskInvalid)
                    [application endBackgroundTask:expiredTask];
            }];
            backgroundTask = newTask;
        });
    }

    /* The session destroys its DACP client immediately after teardown. Wait
       until the main thread has dropped the raw pointer before returning. */
    [viewController performSelectorOnMainThread:@selector(clientEndedRecording) withObject:nil waitUntilDone:YES];

}

void clientEnded(raop_session_p raop_session, void* ctx) {
    
    AppViewController* viewController = (AppViewController*)ctx;
    BOOL wasStreaming = clientIsStreaming;
    BOOL needsRecordingCleanup = recordingUIActive;
    clientIsStreaming = false;
    recordingUIActive = false;
    
    if ([UIApplication sharedApplication].applicationState == UIApplicationStateBackground && wasStreaming)
        [AirFloatSharedAppDelegate showNotification:@"Client disconnected."];
    
    /* Abrupt TCP/Wi-Fi loss bypasses the RTSP TEARDOWN handler and therefore
       has no ended_recording callback. Perform the same cleanup synchronously
       while the session's DACP object is still alive. */
    if (needsRecordingCleanup)
        [viewController performSelectorOnMainThread:@selector(clientEndedRecording) withObject:nil waitUntilDone:YES];
    
    [viewController performSelectorOnMainThread:@selector(clientEnded) withObject:nil waitUntilDone:NO];
    
}

void clientUpdatedArtwork(raop_session_p raop_session, const void* data, size_t data_size, const char* mime_type, void* ctx) {
    
    NSAutoreleasePool* pool = [[NSAutoreleasePool alloc] init];
    
    AppViewController* viewController = (AppViewController*)ctx;
    
    UIImage* image = nil;
    
    if (mime_type != NULL && data != NULL && data_size > 0 && strcmp(mime_type, "image/none") != 0) {
        NSData* imageData = [[NSData alloc] initWithBytes:data length:data_size];
        image = [[UIImage imageWithData:imageData] imageWithScale:[UIScreen mainScreen].scale];
        [imageData release];
    }
    
    [viewController performSelectorOnMainThread:@selector(clientUpdatedArtwork:) withObject:image waitUntilDone:NO];
    
    [pool release];
    
}

void clientUpdatedTrackInfo(raop_session_p raop_session, const char* title, const char* artist, const char* album, void* ctx) {
    
    NSAutoreleasePool* pool = [[NSAutoreleasePool alloc] init];
    
    AppViewController* viewController = (AppViewController*)ctx;
    
    const char* safeTitle = title != NULL ? title : "";
    const char* safeArtist = artist != NULL ? artist : "";
    const char* safeAlbum = album != NULL ? album : "";
    NSString* trackTitle = [[NSString alloc] initWithCString:safeTitle encoding:NSUTF8StringEncoding];
    NSString* artistTitle = [[NSString alloc] initWithCString:safeArtist encoding:NSUTF8StringEncoding];
    NSString* albumTitle = [[NSString alloc] initWithCString:safeAlbum encoding:NSUTF8StringEncoding];
    
    NSInvocation* invocation = [NSInvocation invocationWithMethodSignature:[viewController methodSignatureForSelector:@selector(clientUpdatedTrackInfo:artistName:andAlbumTitle:)]];
    [invocation setSelector:@selector(clientUpdatedTrackInfo:artistName:andAlbumTitle:)];
    [invocation setTarget:viewController];
    [invocation setArgument:&trackTitle atIndex:2];
    [invocation setArgument:&artistTitle atIndex:3];
    [invocation setArgument:&albumTitle atIndex:4];
    [invocation retainArguments];
    
    [invocation performSelectorOnMainThread:@selector(invoke) withObject:nil waitUntilDone:YES];
    
    [trackTitle release];
    [artistTitle release];
    [albumTitle release];
    
    [pool release];
    
}

void newServerSession(raop_server_p server, raop_session_p new_session, void* ctx) {
    
    raop_session_set_client_started_recording_callback(new_session, clientStartedRecording, ctx);
    raop_session_set_client_ended_recording_callback(new_session, clientEndedRecording, ctx);
    raop_session_set_client_updated_artwork_callback(new_session, clientUpdatedArtwork, ctx);
    raop_session_set_client_updated_track_info_callback(new_session, clientUpdatedTrackInfo, ctx);
    raop_session_set_ended_callback(new_session, clientEnded, ctx);
    
}

@implementation AppViewController

- (void)loadView {
    
    CGRect screenBounds = [[UIScreen mainScreen] bounds];
    
    UIView* view = [[UIView alloc] initWithFrame:screenBounds];
    view.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleHeight;
    view.backgroundColor = [UIColor colorWithWhite:0.1046811996 alpha:1.0];
    
    UIView* containerView = [[UIView alloc] initWithFrame:view.bounds];
    containerView.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleHeight;
    [view addSubview:containerView];
    self.containerView = containerView;
    
    // Malfunction indicator.
    UIImageView* malfunctionImageView = [[UIImageView alloc] initWithImage:[UIImage imageNamed:@"Malfunction.png"]];
    malfunctionImageView.frame = CGRectMake(97, 200, 126, 112);
    malfunctionImageView.contentMode = UIViewContentModeCenter;
    malfunctionImageView.clipsToBounds = YES;
    malfunctionImageView.opaque = NO;
    [containerView addSubview:malfunctionImageView];
    [malfunctionImageView release];
    
    // Artwork reflection container.
    AirFloatReflectionView* reflectionView = [[AirFloatReflectionView alloc] initWithFrame:CGRectMake(0, 48, 320, 405)];
    reflectionView.backgroundColor = [UIColor blackColor];
    reflectionView.opaque = NO;
    [containerView addSubview:reflectionView];
    [reflectionView release];
    
    // Ad view.
    self.adView = [[[AirFloatAdView alloc] initWithFrame:CGRectMake(0, 0, 320, 405)] autorelease];
    self.adView.backgroundColor = [UIColor colorWithWhite:0.1 alpha:1.0];
    self.adView.clipsToBounds = YES;
    [reflectionView addSubview:self.adView];
    
    // Artwork image view.
    self.artworkImageView = [[[UIImageView alloc] initWithFrame:CGRectMake(0, 48, 320, 357)] autorelease];
    self.artworkImageView.image = [UIImage imageNamed:@"NoArtwork.png"];
    self.artworkImageView.contentMode = UIViewContentModeScaleAspectFill;
    self.artworkImageView.clipsToBounds = YES;
    self.artworkImageView.userInteractionEnabled = NO;
    self.artworkImageView.alpha = 0.0;
    [reflectionView addSubview:self.artworkImageView];
    
    // Overlaid view container.
    self.overlaidViewContainer = [[[UIView alloc] initWithFrame:CGRectMake(0, 0, 320, 405)] autorelease];
    self.overlaidViewContainer.backgroundColor = [UIColor colorWithWhite:0.8 alpha:1.0];
    self.overlaidViewContainer.alpha = 0.0;
    [reflectionView addSubview:self.overlaidViewContainer];
    
    // Top bar.
    self.topView = [[[UIView alloc] initWithFrame:CGRectMake(0, 0, 320, 48)] autorelease];
    [containerView addSubview:self.topView];
    
    UIImageView* topBarBackground = [[UIImageView alloc] initWithImage:[UIImage imageNamed:@"TopBar.png"]];
    topBarBackground.frame = CGRectMake(0, 0, 320, 48);
    topBarBackground.contentMode = UIViewContentModeTop;
    topBarBackground.opaque = NO;
    [self.topView addSubview:topBarBackground];
    [topBarBackground release];
    
    self.trackTitelLabel = [[[AirFloatScrollingLabel alloc] initWithFrame:CGRectMake(10, 5, 300, 21)] autorelease];
    self.trackTitelLabel.text = @"Track Title";
    self.trackTitelLabel.font = [UIFont boldSystemFontOfSize:15];
    self.trackTitelLabel.textColor = [UIColor whiteColor];
    self.trackTitelLabel.textAlignment = UITextAlignmentCenter;
    self.trackTitelLabel.minimumFontSize = 10;
    self.trackTitelLabel.backgroundColor = [UIColor clearColor];
    self.trackTitelLabel.opaque = NO;
    self.trackTitelLabel.alpha = 0.0;
    self.trackTitelLabel.userInteractionEnabled = NO;
    [self.topView addSubview:self.trackTitelLabel];
    
    self.artistNameLabel = [[[AirFloatScrollingLabel alloc] initWithFrame:CGRectMake(10, 22, 300, 21)] autorelease];
    self.artistNameLabel.text = @"Artist Name";
    self.artistNameLabel.font = [UIFont systemFontOfSize:12];
    self.artistNameLabel.textColor = [UIColor whiteColor];
    self.artistNameLabel.textAlignment = UITextAlignmentCenter;
    self.artistNameLabel.minimumFontSize = 10;
    self.artistNameLabel.backgroundColor = [UIColor clearColor];
    self.artistNameLabel.opaque = NO;
    self.artistNameLabel.alpha = 0.0;
    self.artistNameLabel.userInteractionEnabled = NO;
    [self.topView addSubview:self.artistNameLabel];
    
    self.settingsButton = [[[AirFloatBarButton alloc] initWithFrame:CGRectMake(10, 9, 61, 30)] autorelease];
    [self.settingsButton setTitle:@"Settings" forState:UIControlStateNormal];
    self.settingsButton.titleLabel.font = [UIFont boldSystemFontOfSize:12];
    [self.settingsButton addTarget:self action:@selector(settingsButtonTouchUpInside:) forControlEvents:UIControlEventTouchUpInside];
    [self.topView addSubview:self.settingsButton];
    
    self.supportButton = [[[AirFloatBarButton alloc] initWithFrame:CGRectMake(250, 9, 61, 30)] autorelease];
    [self.supportButton setTitle:@"Support" forState:UIControlStateNormal];
    self.supportButton.titleLabel.font = [UIFont boldSystemFontOfSize:12];
    [self.supportButton addTarget:self action:@selector(supportButtonTouchUpInside:) forControlEvents:UIControlEventTouchUpInside];
    [self.topView addSubview:self.supportButton];
    
    // Bottom bar.
    UIView* bottomBarContainer = [[UIView alloc] initWithFrame:CGRectMake(0, 452, 320, 96)];
    [containerView addSubview:bottomBarContainer];
    [bottomBarContainer release];
    
    UIImageView* bottomImageView = [[UIImageView alloc] initWithFrame:CGRectMake(0, 0, 320, 96)];
    bottomImageView.image = [UIImage imageNamed:@"BottomBar.png"];
    bottomImageView.contentMode = UIViewContentModeCenter;
    self.bottomView = bottomImageView;
    [bottomBarContainer addSubview:bottomImageView];
    [bottomImageView release];
    
    UIView* controlContainer = [[UIView alloc] initWithFrame:CGRectMake(61, 15, 197, 67)];
    controlContainer.backgroundColor = [UIColor blackColor];
    controlContainer.opaque = NO;
    [bottomBarContainer addSubview:controlContainer];
    [controlContainer release];
    
    UIButton* prevButton = [[UIButton alloc] initWithFrame:CGRectMake(20, 20, 31, 27)];
    [prevButton setImage:[UIImage imageNamed:@"Prev.png"] forState:UIControlStateNormal];
    prevButton.contentMode = UIViewContentModeCenter;
    prevButton.showsTouchWhenHighlighted = YES;
    [prevButton addTarget:self action:@selector(playPrevious:) forControlEvents:UIControlEventTouchUpInside];
    [controlContainer addSubview:prevButton];
    [prevButton release];
    
    self.playButton = [[[UIButton alloc] initWithFrame:CGRectMake(83, 20, 30, 27)] autorelease];
    [self.playButton setImage:[UIImage imageNamed:@"Play.png"] forState:UIControlStateNormal];
    self.playButton.contentMode = UIViewContentModeCenter;
    self.playButton.showsTouchWhenHighlighted = YES;
    [self.playButton addTarget:self action:@selector(playPause:) forControlEvents:UIControlEventTouchUpInside];
    [controlContainer addSubview:self.playButton];
    
    UIButton* nextButton = [[UIButton alloc] initWithFrame:CGRectMake(146, 20, 31, 27)];
    [nextButton setImage:[UIImage imageNamed:@"Next.png"] forState:UIControlStateNormal];
    nextButton.contentMode = UIViewContentModeCenter;
    nextButton.showsTouchWhenHighlighted = YES;
    [nextButton addTarget:self action:@selector(playNext:) forControlEvents:UIControlEventTouchUpInside];
    [controlContainer addSubview:nextButton];
    [nextButton release];
    
    self.controlButtons = [NSArray arrayWithObjects:self.playButton, prevButton, nextButton, nil];
    
    self.view = view;
    
    [containerView release];
    [view release];
    
}

- (int)getBackgroundTaskCount {
    return backgroundTaskCount;
}

- (void)incrementBackgroundTaskCount {
    if (backgroundTaskCount >= 0) {
        backgroundTaskCount++;
    }
}

- (void)resetBackgroundTaskCount {
    backgroundTaskCount = 0;
}

- (void)dealloc {
    
    [[NSNotificationCenter defaultCenter] removeObserver:self];
    
    self.adView = nil;
    self.topView = self.bottomView = nil;
    self.artworkImageView = nil;
    self.trackTitelLabel = self.artistNameLabel = nil;
    
    [_artworkImage release];
    [_albumTitle release];
    
    [super dealloc];
    
}

- (raop_server_p)server {
    
    return _server;
    
}

- (void)setServer:(raop_server_p)server {
    
    [self willChangeValueForKey:@"server"];
    
    if (server) {
        raop_server_set_new_session_callback(server, newServerSession, self);
        [self.adView startAnimation];
    } else
        [self.adView stopAnimation];
    
    _server = server;
    [self didChangeValueForKey:@"server"];
    
}

- (void)updateBlurredArtwork {
    
    if (raop_server_is_recording(self.server))
        [NSThread detachNewThreadSelector:@selector(setAndScaleImage:) toTarget:self withObject:self.artworkImageView.image];
    
}

- (void)applicationDidBecomeActive:(NSNotification *)notification {
    
    // OpenGL ES is not always ready at this point. Wait a sec.
    [self performSelector:@selector(updateBlurredArtwork) withObject:nil afterDelay:1.0];
    
}

- (void)viewDidLoad {
    
    [super viewDidLoad];
    
    if ([UIDevice currentDevice].userInterfaceIdiom == UIUserInterfaceIdiomPhone)
        [self.adView setImages:[NSArray arrayWithContentsOfFile:[[NSBundle mainBundle] pathForResource:@"Images" ofType:@"plist"]]];
    else
        [self.adView setImages:[NSArray arrayWithContentsOfFile:[[NSBundle mainBundle] pathForResource:@"Images~ipad" ofType:@"plist"]]];
    
    if ([UIDevice currentDevice].userInterfaceIdiom == UIUserInterfaceIdiomPad)
        self.artworkImageView.contentMode = UIViewContentModeScaleAspectFit;
    
    if ([[UIDevice currentDevice].systemVersion floatValue] >= 6) {
        
        self.blurredArtworkImageView = [[[UIImageView alloc] initWithFrame:self.artworkImageView.frame] autorelease];
        self.blurredArtworkImageView.autoresizingMask = self.artworkImageView.autoresizingMask;
        self.blurredArtworkImageView.contentMode = self.artworkImageView.contentMode;
        self.blurredArtworkImageView.clipsToBounds = self.artworkImageView.clipsToBounds;
        self.blurredArtworkImageView.alpha = 0.0;
        
        [self.artworkImageView.superview insertSubview:self.blurredArtworkImageView aboveSubview:self.artworkImageView];
        
        [[NSNotificationCenter defaultCenter] addObserver:self
                                                 selector:@selector(applicationDidBecomeActive:)
                                                     name:UIApplicationDidBecomeActiveNotification
                                                   object:nil];
        
    }
    
    [[NSNotificationCenter defaultCenter] addObserver:self selector:@selector(settingsUpdated:) name:SettingsUpdatedNotification object:nil];
    [[NSNotificationCenter defaultCenter] addObserver:self selector:@selector(batteryStateChanged:) name:UIDeviceBatteryStateDidChangeNotification object:nil];
    
    [UIDevice currentDevice].batteryMonitoringEnabled = YES;
    
    [self updateScreenIdleState];
    
}

- (void)viewDidUnload {
    
    [super viewDidUnload];
    
    self.adView = nil;
    self.topView = self.bottomView = nil;
    self.artworkImageView = nil;
    self.trackTitelLabel = self.artistNameLabel = nil;
    
    [[NSNotificationCenter defaultCenter] removeObserver:self];
    
}

- (void)viewWillAppear:(BOOL)animated {
    
    [super viewWillAppear:animated];
    
    if ([[UIDevice currentDevice].systemVersion floatValue] >= 7.0) {
        CGRect frame = self.containerView.frame;
        frame.origin.y = 20.0;
        frame.size.height -= 20.0;
        self.containerView.frame = frame;
    }
    
}

- (void)viewDidAppear:(BOOL)animated {
    
    [super viewDidAppear:animated];
    
    if (self.server)
        [self.adView startAnimation];
}

- (UIStatusBarStyle)preferredStatusBarStyle {
    
    return UIStatusBarStyleLightContent;
}

- (void)displayViewControllerAsOverlay:(UIViewController*)viewController {
    
    _overlaidViewController = [viewController retain];
    _overlaidViewController.view.frame = self.overlaidViewContainer.bounds;
    [self.overlaidViewContainer addSubview:viewController.view];
    
    [_overlaidViewController viewWillAppear:YES];
    
    [UIView animateWithDuration:0.3
                          delay:0.0
                        options:UIViewAnimationOptionCurveEaseOut
                     animations:^{
                         
                         if (self.server && raop_server_is_recording(self.server)) {
                             self.blurredArtworkImageView.alpha = 1.0;
                             self.artworkImageView.alpha = 0.5;
                         }
                         
                         self.overlaidViewContainer.alpha = 1.0;
                         
                     } completion:^(BOOL finished) {
                         
                         [_overlaidViewController viewDidAppear:YES];
                         
                     }];
    
}

- (void)dismissOverlayViewController {
    
    [_overlaidViewController viewWillDisappear:YES];
    
    [UIView animateWithDuration:0.3
                          delay:0.0
                        options:UIViewAnimationOptionCurveEaseOut
                     animations:^{
                         
                         if (self.server && raop_server_is_recording(self.server)) {
                             self.blurredArtworkImageView.alpha = 0.0;
                             self.artworkImageView.alpha = 1.0;
                         }
                         
                         self.overlaidViewContainer.alpha = 0.0;
                         
                     } completion:^(BOOL finished) {
                         
                         while ([self.overlaidViewContainer.subviews count] > 0)
                             [[self.overlaidViewContainer.subviews lastObject] removeFromSuperview];
                         
                         [_overlaidViewController viewDidDisappear:YES];
                         
                         [_overlaidViewController release];
                         _overlaidViewController = nil;
                         
                     }];
    
}

- (IBAction)supportButtonTouchUpInside:(id)sender {
    
    BOOL visible = (_overlaidViewController != nil);
    
    if (!visible)
        [self displayViewControllerAsOverlay:[[[SupportViewController alloc] init] autorelease]];
    else
        [self dismissOverlayViewController];
    
    [self.supportButton setTitle:(!visible ? @"Close" : @"Support")
                        forState:UIControlStateNormal];
    
    self.settingsButton.userInteractionEnabled = visible;
    
    [UIView animateWithDuration:0.3
                          delay:0.0
                        options:UIViewAnimationOptionCurveEaseOut
                     animations:^{
                         self.settingsButton.alpha = (!visible ? 0.0 : 1.);
                     } completion:nil];
    
}

- (IBAction)settingsButtonTouchUpInside:(id)sender {
    
    BOOL visible = (_overlaidViewController != nil);
    
    if (!visible)
        [self displayViewControllerAsOverlay:[[[SettingsViewController alloc] init] autorelease]];
    else
        [self dismissOverlayViewController];
    
    [self.settingsButton setTitle:(!visible ? @"Close" : @"Settings")
                         forState:UIControlStateNormal];
    
    self.supportButton.userInteractionEnabled = visible;
    
    [UIView animateWithDuration:0.3
                          delay:0.0
                        options:UIViewAnimationOptionCurveEaseOut
                     animations:^{
                         self.supportButton.alpha = (!visible ? 0.0 : 1.);
                     } completion:nil];
    
}

- (void)updateNowPlayingInfoCenter {
    
    if (NSClassFromString(@"MPNowPlayingInfoCenter")) {
        
        if (raop_server_is_recording(self.server)) {
            
            NSMutableDictionary* nowPlayingInfo = [[NSMutableDictionary alloc] init];
            
            if (self.trackTitelLabel.text) {
                
                [nowPlayingInfo setObject:self.trackTitelLabel.text forKey:MPMediaItemPropertyTitle];
                if (self.artistNameLabel.text)
                    [nowPlayingInfo setObject:self.artistNameLabel.text forKey:MPMediaItemPropertyArtist];
                
                if (_albumTitle)
                    [nowPlayingInfo setObject:_albumTitle forKey:MPMediaItemPropertyAlbumTitle];
                
                if (_artworkImage)
                    [nowPlayingInfo setObject:[[[MPMediaItemArtwork alloc] initWithImage:_artworkImage] autorelease]
                                       forKey:MPMediaItemPropertyArtwork];
                
                [MPNowPlayingInfoCenter defaultCenter].nowPlayingInfo = nowPlayingInfo;
                
            }
            
            [nowPlayingInfo release];
            
        } else
            [MPNowPlayingInfoCenter defaultCenter].nowPlayingInfo = nil;
        
    }
    
}

- (BOOL)canBecomeFirstResponder {
    
    return YES;
}

- (void)clientStartedRecording {
    
    [[UIApplication sharedApplication] beginReceivingRemoteControlEvents];
    [self becomeFirstResponder];
    
    CGRect topViewFrame = self.topView.frame;
    topViewFrame.size.height = 96;
    
    CGRect overlaidViewContainerFrame = self.overlaidViewContainer.frame;
    overlaidViewContainerFrame.origin.y = 47;
    overlaidViewContainerFrame.size.height = self.overlaidViewContainer.superview.bounds.size.height - 47;
    
    self.blurredArtworkImageView.alpha = (_overlaidViewController != nil ? 1.0 : 0.0);
    
    [UIView animateWithDuration:0.5
                          delay:0.0
                        options:UIViewAnimationOptionCurveEaseOut
                     animations:^{
                         self.topView.frame = topViewFrame;
                         self.trackTitelLabel.alpha = self.artistNameLabel.alpha = 1.0;
                         self.overlaidViewContainer.frame = overlaidViewContainerFrame;
                     } completion:nil];
    
    [UIView animateWithDuration:1.0
                          delay:0.0
                        options:UIViewAnimationOptionCurveEaseOut
                     animations:^{
                         self.artworkImageView.alpha = 1.0;
                     } completion:nil];
    
    [self.adView stopAnimation];
    
    self.trackTitelLabel.text = self.artistNameLabel.text = nil;
    
    [self updateControlsAvailability];
    
    [self updateScreenIdleState];
}

- (void)clientEndedRecording {
    
    _dacp_client = NULL;
    [self updateControlsAvailability];
    
    CGRect topViewFrame = self.topView.frame;
    topViewFrame.size.height = 48;
    
    CGRect overlaidViewContainerFrame = self.overlaidViewContainer.frame;
    overlaidViewContainerFrame.origin.y = 0;
    overlaidViewContainerFrame.size.height = self.overlaidViewContainer.superview.bounds.size.height;
    
    [UIView animateWithDuration:0.5
                          delay:0.0
                        options:UIViewAnimationOptionCurveEaseOut
                     animations:^{
                         self.topView.frame = topViewFrame;
                         self.trackTitelLabel.alpha = self.artistNameLabel.alpha = 0.0;
                         self.overlaidViewContainer.frame = overlaidViewContainerFrame;
                     } completion:nil];
    
    [UIView animateWithDuration:1.0
                          delay:0.0
                        options:UIViewAnimationOptionCurveEaseOut
                     animations:^{
                         self.artworkImageView.alpha = 0.0;
                         self.blurredArtworkImageView.alpha = 0.0;
                     } completion:^(BOOL finished) {
                         self.blurredArtworkImageView.alpha = 0.0;
                         self.artworkImageView.image = [UIImage imageNamed:@"NoArtwork.png"];
                         self.blurredArtworkImageView.image = nil;
                         [_artworkImage release];
                         _artworkImage = nil;
                         [_albumTitle release];
                         _albumTitle = nil;
                     }];
    
    [self.adView startAnimation];
    
    [self updateNowPlayingInfoCenter];
    
    [self updateScreenIdleState];
}

- (void)stopBackgroundTask {
    
    NSLog(@"stopBackgroundTask called");
    if (backgroundTask != UIBackgroundTaskInvalid) {
        UIBackgroundTaskIdentifier identifier = backgroundTask;
        backgroundTask = UIBackgroundTaskInvalid;
        [[UIApplication sharedApplication] endBackgroundTask:identifier];
    }
}

- (void)clientEnded {
    
//    if ([UIApplication sharedApplication].applicationState == UIApplicationStateBackground && backgroundTask != UIBackgroundTaskInvalid) {
//        raop_server_stop(self.server);
//        [self performSelector:@selector(stopBackgroundTask) withObject:nil afterDelay:1.0];
//    }
}

- (void)setAndScaleImage:(UIImage *)image {
    
    CGSize size = self.artworkImageView.bounds.size;
    
    if ([UIDevice currentDevice].userInterfaceIdiom == UIUserInterfaceIdiomPad) {
        
        CGSize screenSize = [UIScreen mainScreen].bounds.size;
        size = CGSizeMake(MAX(screenSize.width, screenSize.height),
                          MAX(screenSize.width, screenSize.height));
    }
    
    UIImage* actualImage = [image imageAspectedFilledWithSize:size];
    UIImage* blurredImage = [actualImage imageGaussianBlurredWithRadius:10.0];
    
    [self.artworkImageView performSelectorOnMainThread:@selector(setImage:) withObject:actualImage waitUntilDone:NO];
    [self.blurredArtworkImageView performSelectorOnMainThread:@selector(setImage:) withObject:blurredImage waitUntilDone:NO];
}

- (void)clientUpdatedArtwork:(UIImage *)image {
    
    [self setAndScaleImage:(image ?: [UIImage imageNamed:@"NoArtwork.png"])];
    
    [_artworkImage release];
    _artworkImage = [image retain];
    
    [self updateNowPlayingInfoCenter];
}

- (void)clientUpdatedTrackInfo:(NSString *)trackTitle artistName:(NSString *)artistName andAlbumTitle:(NSString *)albumTitle {
    
    self.trackTitelLabel.text = trackTitle;
    self.artistNameLabel.text = artistName;
    
    [_albumTitle release];
    _albumTitle = [albumTitle retain];
    
    [self updateNowPlayingInfoCenter];
}

- (void)setDacpClient:(NSValue*)pointer {
    
    _dacp_client = (dacp_client_p)[pointer pointerValue];
}

- (void)updatePlaybackState {
    
    if (_dacp_client != NULL) {
        
        bool playing = (dacp_client_get_playback_state(_dacp_client) == dacp_client_playback_state_playing);
        
        [self.playButton setImage:[UIImage imageNamed:(playing ? @"Pause.png" : @"Play.png")]
                         forState:UIControlStateNormal];
    }
}

- (void)updateControlsAvailability {
    
    BOOL isAvailable = (_dacp_client != NULL && dacp_client_is_available(_dacp_client));
    
    UIButton* lastControl = [self.controlButtons lastObject];
    
    if (isAvailable && lastControl.hidden) {
        for (UIButton* button in self.controlButtons) {
            button.alpha = 0.0;
            button.hidden = NO;
        }
    }
    
    [UIView animateWithDuration:1.0
                          delay:0.0
                        options:UIViewAnimationOptionCurveEaseOut
                     animations:^{
                         
                         for (UIButton* button in self.controlButtons)
                             button.alpha = (isAvailable ? 1.0 : 0.0);
                         
                     } completion:^(BOOL finished) {
                         
                         for (UIButton* button in self.controlButtons)
                             button.hidden = !isAvailable;
                     }];
    
    if (isAvailable)
        dacp_client_update_playback_state(_dacp_client);
}

- (IBAction)playNext:(id)sender {
    
    if (_dacp_client != NULL)
        dacp_client_next(_dacp_client);
}

- (IBAction)playPause:(id)sender {
    
    if (_dacp_client != NULL) {
        dacp_client_toggle_playback(_dacp_client);
        dacp_client_update_playback_state(_dacp_client);
    }
}

- (IBAction)playPrevious:(id)sender {
    
    if (_dacp_client != NULL)
        dacp_client_previous(_dacp_client);
}

- (void)remoteControlReceivedWithEvent:(UIEvent *)event {
    
    if (event.type == UIEventTypeRemoteControl)
        switch (event.subtype) {
            case UIEventSubtypeRemoteControlNextTrack:
                [self playNext:nil];
                break;
            case UIEventSubtypeRemoteControlPause:
            case UIEventSubtypeRemoteControlPlay:
            case UIEventSubtypeRemoteControlTogglePlayPause:
            case UIEventSubtypeRemoteControlStop:
                [self playPause:nil];
                break;
            case UIEventSubtypeRemoteControlPreviousTrack:
                [self playPrevious:nil];
                break;
            default:
                break;
        }
}

- (BOOL)shouldAutorotate {
    
    return ([UIDevice currentDevice].userInterfaceIdiom == UIUserInterfaceIdiomPad);
}

- (BOOL)shouldAutorotateToInterfaceOrientation:(UIInterfaceOrientation)toInterfaceOrientation {
    
    return ([UIDevice currentDevice].userInterfaceIdiom == UIUserInterfaceIdiomPad || toInterfaceOrientation == UIDeviceOrientationPortrait);
}

- (void)updateScreenIdleState {
    
    BOOL disabled = [[[AirFloatSharedAppDelegate getSettings] objectForKey:@"keepScreenLit"] boolValue];
    
    disabled &= (![[[AirFloatSharedAppDelegate getSettings] objectForKey:@"keepScreenLitOnlyWhenReceiving"] boolValue] || (_server != NULL && raop_server_is_recording(_server)));
    
    disabled &= (![[[AirFloatSharedAppDelegate getSettings] objectForKey:@"keepScreenLitOnlyWhenConnectedToPower"] boolValue] || ([UIDevice currentDevice].batteryState == UIDeviceBatteryStateCharging || [UIDevice currentDevice].batteryState == UIDeviceBatteryStateFull));
    
    [UIApplication sharedApplication].idleTimerDisabled = disabled;
}

- (void)settingsUpdated:(NSNotification *)notification {
    
    [self updateScreenIdleState];
}

- (void)batteryStateChanged:(NSNotification *)notification {
    
    [self updateScreenIdleState];
}


#pragma mark - Workaround for iOS Background Mode restrictions

dispatch_block_t helperBackgroundTaskBlock = ^{
    [[NSThread currentThread] setName:@"helperBackgroundTaskBlock.init"];
    UIApplication* application = [UIApplication sharedApplication];
    UIBackgroundTaskIdentifier expiredTask = helperBackgroundTask;
    helperBackgroundTask = UIBackgroundTaskInvalid;
    if (expiredTask != UIBackgroundTaskInvalid)
        [application endBackgroundTask:expiredTask];
    
    if (application.applicationState == UIApplicationStateBackground)
        helperBackgroundTask = [application beginBackgroundTaskWithExpirationHandler:helperBackgroundTaskBlock];
};


#pragma mark - Handler for background/foreground state switch

-(void)handleForegroundTasks {
    NSLog(@"handleForegroundTasks called");
    [self resetBackgroundTaskCount];
    [self stopHelperBackgroundTask];
    [self stopBackgroundTask];
}

-(void)handleBackgroundTasks {
    NSLog(@"handleBackgroundTasks called");
    UIDevice *device = [UIDevice currentDevice];
    BOOL backgroundSupported = NO;
    if ([device respondsToSelector:@selector(isMultitaskingSupported)]) {
        backgroundSupported = device.multitaskingSupported;
    }
    if (backgroundSupported) {
        [self setBackgroundTaskTimeLimit];
        [self doBackgroundTaskAsync:@selector(keepAlive)];
        [self performSelector:@selector(startDelayedBackgroundTask) withObject:nil afterDelay:[self getBackgroundTaskStartupDelay]];
    }
}

-(void)setBackgroundTaskTimeLimit {
    [self startHelperBackgroundTask];
    
    dispatch_semaphore_t semaphore = dispatch_semaphore_create(0);
    
    dispatch_async(dispatch_get_global_queue(DISPATCH_QUEUE_PRIORITY_BACKGROUND, 0), ^{
        @autoreleasepool {
            [[NSThread currentThread] setName:@"setBackgroundTaskTimeLimit.dispatch_async"];
            backgroundTaskTimeLimit = (int)[[UIApplication sharedApplication] backgroundTimeRemaining];
            NSLog(@"setBackgroundTaskTimeLimit to: %i", backgroundTaskTimeLimit);
        }
        dispatch_semaphore_signal(semaphore);
    });
    
    dispatch_semaphore_wait(semaphore, DISPATCH_TIME_FOREVER);
    dispatch_release(semaphore);
    [self stopHelperBackgroundTask];
}

-(void)stopHelperBackgroundTask {
    NSLog(@"stopHelperBackgroundTask called");
    if (helperBackgroundTask != UIBackgroundTaskInvalid) {
        UIBackgroundTaskIdentifier identifier = helperBackgroundTask;
        helperBackgroundTask = UIBackgroundTaskInvalid;
        [[UIApplication sharedApplication] endBackgroundTask:identifier];
    }
}

-(void)startHelperBackgroundTask {
    NSLog(@"startHelperBackgroundTask called");
    if (helperBackgroundTask != UIBackgroundTaskInvalid) {
        UIBackgroundTaskIdentifier identifier = helperBackgroundTask;
        helperBackgroundTask = UIBackgroundTaskInvalid;
        [[UIApplication sharedApplication] endBackgroundTask:identifier];
    }
    
    helperBackgroundTask = [[UIApplication sharedApplication] beginBackgroundTaskWithExpirationHandler:helperBackgroundTaskBlock];
}

-(void)restartHelperBackgroundTask {
    NSLog(@"restartHelperBackgroundTask called");
    [self stopHelperBackgroundTask];
    [self startHelperBackgroundTask];
}

-(int)getBackgroundTaskStartupDelay {
    int target = 10;
    int startupDelay = 0;
    
    if (backgroundTaskTimeLimit >= target) {
        startupDelay = backgroundTaskTimeLimit - target;
    }
    
    return startupDelay;
}

-(void)startDelayedBackgroundTask {
    [self doBackgroundTaskAsync:@selector(keepAlive)];
}

-(void)doBackgroundTaskAsync:(SEL)selector {
    
    NSLog(@"doBackgroundTaskAsync called");
    if ([[UIApplication sharedApplication] applicationState] != UIApplicationStateBackground
       || [self getBackgroundTaskCount] >= MAXIMUM_BACKGROUND_TASKS
       || selector == NULL
       || ![self respondsToSelector:selector]) {
        NSLog(@"doBackgroundTaskAsync denied start");
        return;
    }
    
    [self startHelperBackgroundTask];
    
    [self incrementBackgroundTaskCount];
    dispatch_async(dispatch_get_global_queue(DISPATCH_QUEUE_PRIORITY_BACKGROUND, 0), ^{
        @autoreleasepool {
            [[NSThread currentThread] setName:@"doBackgroundTaskAsync.dispatch_async"];
            while ([[UIApplication sharedApplication] applicationState] == UIApplicationStateBackground) {
                NSLog(@"doBackgroundTaskAsync in while loop. TR: %f", [[UIApplication sharedApplication] backgroundTimeRemaining]);
                [self performSelector:selector];
                sleep(5.0);
            }
            NSLog(@"doBackgroundTaskAsync task ended");
        }
    });
}


#pragma mark - Restarts RAOP instance when needed

-(void)keepAlive {
    [AirFloatSharedAppDelegate startRaopServer];
    NSLog(@"keepAlive");
}
@end

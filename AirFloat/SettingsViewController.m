//
//  SettingsViewController.m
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

#import "UIView+AirFloatAdditions.h"

#import "AirFloatAppDelegate.h"
#import "AirFloatSwitch.h"
#import "SettingsViewController.h"

NSString *const SettingsUpdatedNotification = @"SettingsUpdatedNotification";

@interface SettingsViewController () <UITextFieldDelegate, UIScrollViewDelegate>

@property (nonatomic, strong) IBOutlet UITextField* nameField;
@property (nonatomic, strong) IBOutlet UIView* nameFieldHighlightedBackground;
@property (nonatomic, strong) IBOutlet UIButton* nameClearButton;
@property (nonatomic, strong) IBOutlet UITextField* authenticationField;
@property (nonatomic, strong) IBOutlet UIView* authenticationFieldHighlightedBackground;
@property (nonatomic, strong) IBOutlet UIButton* authenticationClearButton;
@property (nonatomic, strong) IBOutlet AirFloatSwitch* authenticationEnabledSwitch;
@property (nonatomic, strong) IBOutlet AirFloatSwitch* keepScreenLitSwitch;
@property (nonatomic, strong) IBOutlet UILabel* keepScreenLitOnlyWhenReceivingLabel;
@property (nonatomic, strong) IBOutlet AirFloatSwitch* keepScreenLitOnlyWhenReceivingSwitch;
@property (nonatomic, strong) IBOutlet UILabel* keepScreenLitOnlyWhenConnectedToPowerLabel;
@property (nonatomic, strong) IBOutlet AirFloatSwitch* keepScreenLitOnlyWhenConnectedToPowerSwitch;

- (void)updateVisuals:(NSDictionary *)visuals;

@end

@implementation SettingsViewController

- (UILabel *)settingsHeaderLabelWithText:(NSString *)text frame:(CGRect)frame {
    
    UILabel* label = [[UILabel alloc] initWithFrame:frame];
    label.text = text;
    label.font = [UIFont boldSystemFontOfSize:12];
    label.textColor = [UIColor whiteColor];
    label.backgroundColor = [UIColor clearColor];
    label.opaque = NO;
    label.userInteractionEnabled = NO;
    return [label autorelease];
    
}

- (UILabel *)settingsSwitchLabelWithText:(NSString *)text frame:(CGRect)frame {
    
    UILabel* label = [[UILabel alloc] initWithFrame:frame];
    label.text = text;
    label.font = [UIFont systemFontOfSize:13];
    label.textColor = [UIColor whiteColor];
    label.backgroundColor = [UIColor clearColor];
    label.opaque = NO;
    label.userInteractionEnabled = NO;
    return [label autorelease];
    
}

- (UIImageView *)settingsImageViewWithName:(NSString *)name frame:(CGRect)frame {
    
    UIImageView* imageView = [[UIImageView alloc] initWithImage:[UIImage imageNamed:name]];
    imageView.frame = frame;
    imageView.userInteractionEnabled = NO;
    return [imageView autorelease];
    
}

- (UITextField *)settingsTextFieldWithPlaceholder:(NSString *)placeholder frame:(CGRect)frame {
    
    UITextField* textField = [[UITextField alloc] initWithFrame:frame];
    textField.placeholder = placeholder;
    textField.font = [UIFont systemFontOfSize:13];
    textField.borderStyle = UITextBorderStyleNone;
    textField.backgroundColor = [UIColor clearColor];
    textField.textColor = [UIColor whiteColor];
    textField.delegate = self;
    return [textField autorelease];
    
}

- (UIButton *)settingsClearButtonWithFrame:(CGRect)frame {
    
    UIButton* button = [[UIButton alloc] initWithFrame:frame];
    [button setImage:[UIImage imageNamed:@"SettingsInputClearButton.png"] forState:UIControlStateNormal];
    [button addTarget:self action:@selector(clearButtonTouchedUpInside:) forControlEvents:UIControlEventTouchUpInside];
    return [button autorelease];
    
}

- (AirFloatSwitch *)settingsSwitchWithFrame:(CGRect)frame {
    
    AirFloatSwitch* airFloatSwitch = [[AirFloatSwitch alloc] initWithFrame:frame];
    return [airFloatSwitch autorelease];
    
}

- (void)loadView {
    
    UIScrollView* scrollView = [[UIScrollView alloc] initWithFrame:CGRectMake(0, 0, 320, 568)];
    scrollView.contentSize = CGSizeMake(320, 358);
    scrollView.multipleTouchEnabled = YES;
    scrollView.delegate = self;
    
    UIView* contentView = [[UIView alloc] initWithFrame:CGRectMake(0, 0, 320, 358)];
    contentView.opaque = NO;
    [scrollView addSubview:contentView];
    
    // Name group.
    [contentView addSubview:[self settingsHeaderLabelWithText:@"NAME" frame:CGRectMake(19, 20, 42, 18)]];
    [contentView addSubview:[self settingsImageViewWithName:@"SettingsGroupBackground.png" frame:CGRectMake(10, 40, 300, 50)]];
    
    self.nameFieldHighlightedBackground = [self settingsImageViewWithName:@"SettingsInputHighlightedBackground.png" frame:CGRectMake(20, 53, 280, 25)];
    self.nameFieldHighlightedBackground.alpha = 0.0;
    [contentView addSubview:self.nameFieldHighlightedBackground];
    
    [contentView addSubview:[self settingsImageViewWithName:@"SettingsInputBackground.png" frame:CGRectMake(20, 53, 280, 25)]];
    
    self.nameField = [self settingsTextFieldWithPlaceholder:@"AirFloat" frame:CGRectMake(28, 53, 252, 25)];
    [contentView addSubview:self.nameField];
    
    self.nameClearButton = [self settingsClearButtonWithFrame:CGRectMake(281, 59, 13, 13)];
    self.nameClearButton.hidden = YES;
    [contentView addSubview:self.nameClearButton];
    
    // Authentication group.
    [contentView addSubview:[self settingsHeaderLabelWithText:@"AUTHENTICATION" frame:CGRectMake(19, 106, 119, 18)]];
    [contentView addSubview:[self settingsImageViewWithName:@"SettingsGroupBackground.png" frame:CGRectMake(10, 126, 300, 50)]];
    
    self.authenticationFieldHighlightedBackground = [self settingsImageViewWithName:@"SettingsInputHighlightedBackground.png" frame:CGRectMake(20, 139, 184, 25)];
    self.authenticationFieldHighlightedBackground.alpha = 0.0;
    [contentView addSubview:self.authenticationFieldHighlightedBackground];
    
    [contentView addSubview:[self settingsImageViewWithName:@"SettingsInputBackground.png" frame:CGRectMake(20, 139, 184, 25)]];
    
    self.authenticationField = [self settingsTextFieldWithPlaceholder:@"Password" frame:CGRectMake(28, 139, 155, 25)];
    [contentView addSubview:self.authenticationField];
    
    self.authenticationClearButton = [self settingsClearButtonWithFrame:CGRectMake(184, 145, 13, 13)];
    self.authenticationClearButton.hidden = YES;
    [contentView addSubview:self.authenticationClearButton];
    
    self.authenticationEnabledSwitch = [self settingsSwitchWithFrame:CGRectMake(212, 139, 88, 25)];
    [contentView addSubview:self.authenticationEnabledSwitch];
    
    // Screen group.
    [contentView addSubview:[self settingsHeaderLabelWithText:@"SCREEN" frame:CGRectMake(19, 192, 119, 18)]];
    [contentView addSubview:[self settingsImageViewWithName:@"SettingsGroupBackground.png" frame:CGRectMake(10, 212, 300, 118)]];
    
    self.keepScreenLitSwitch = [self settingsSwitchWithFrame:CGRectMake(212, 225, 88, 25)];
    [contentView addSubview:self.keepScreenLitSwitch];
    [contentView addSubview:[self settingsSwitchLabelWithText:@"Keep screen lit" frame:CGRectMake(20, 230, 186, 18)]];
    
    self.keepScreenLitOnlyWhenReceivingSwitch = [self settingsSwitchWithFrame:CGRectMake(212, 257, 88, 25)];
    [contentView addSubview:self.keepScreenLitOnlyWhenReceivingSwitch];
    self.keepScreenLitOnlyWhenReceivingLabel = [self settingsSwitchLabelWithText:@"Only while receiving" frame:CGRectMake(20, 262, 186, 18)];
    [contentView addSubview:self.keepScreenLitOnlyWhenReceivingLabel];
    
    self.keepScreenLitOnlyWhenConnectedToPowerSwitch = [self settingsSwitchWithFrame:CGRectMake(212, 289, 88, 25)];
    [contentView addSubview:self.keepScreenLitOnlyWhenConnectedToPowerSwitch];
    self.keepScreenLitOnlyWhenConnectedToPowerLabel = [self settingsSwitchLabelWithText:@"Only when charging or full" frame:CGRectMake(20, 294, 186, 18)];
    [contentView addSubview:self.keepScreenLitOnlyWhenConnectedToPowerLabel];
    
    self.view = scrollView;
    
    [contentView release];
    [scrollView release];
    
}

- (void)viewDidLoad {
    
    [super viewDidLoad];
    
    ((UIScrollView*)self.view).contentSize = CGSizeMake(320, 358);
    
    NSDictionary* settings = [AirFloatSharedAppDelegate getSettings];
    
    self.nameField.text = [settings objectForKey:@"name"];
    self.authenticationField.text = [settings objectForKey:@"password"];
    self.authenticationEnabledSwitch.on = [[settings objectForKey:@"authenticationEnabled"] boolValue];
    self.keepScreenLitSwitch.on = [[settings objectForKey:@"keepScreenLit"] boolValue];
    self.keepScreenLitOnlyWhenReceivingSwitch.on = [[settings objectForKey:@"keepScreenLitOnlyWhenReceiving"] boolValue];
    self.keepScreenLitOnlyWhenConnectedToPowerSwitch.on = [[settings objectForKey:@"keepScreenLitOnlyWhenConnectedToPower"] boolValue];
    
    [self updateVisuals:settings];
    
    [self.authenticationEnabledSwitch addTarget:self action:@selector(authenticationSwitchValueChanged:) forControlEvents:UIControlEventValueChanged];
    [self.keepScreenLitSwitch addTarget:self action:@selector(litSwitchChangedValue:) forControlEvents:UIControlEventValueChanged];
    [self.keepScreenLitOnlyWhenReceivingSwitch addTarget:self action:@selector(litSwitchChangedValue:) forControlEvents:UIControlEventValueChanged];
    [self.keepScreenLitOnlyWhenConnectedToPowerSwitch addTarget:self action:@selector(litSwitchChangedValue:) forControlEvents:UIControlEventValueChanged];
    
}

- (void)viewWillAppear:(BOOL)animated {
    
    [super viewWillAppear:animated];
    
    [self centerContent];
    
}

- (void)viewWillDisappear:(BOOL)animated {
    
    [super viewWillDisappear:animated];
    
    [self.nameField resignFirstResponder];
    [self.authenticationField resignFirstResponder];
    
}

- (IBAction)clearButtonTouchedUpInside:(id)sender {
    
    UITextField* textField = (sender == self.nameClearButton ? self.nameField : self.authenticationField);
    
    textField.text = @"";
    [textField becomeFirstResponder];
    
}

- (void)updateVisuals:(NSDictionary *)settings {
    
    self.keepScreenLitOnlyWhenReceivingSwitch.userInteractionEnabled = self.keepScreenLitOnlyWhenConnectedToPowerSwitch.userInteractionEnabled = self.keepScreenLitSwitch.on;
    
    [UIView animateWithDuration:0.3f
                          delay:0.0f
                        options:UIViewAnimationOptionCurveEaseOut
                     animations:^{
                         self.keepScreenLitOnlyWhenConnectedToPowerLabel.alpha = self.keepScreenLitOnlyWhenConnectedToPowerSwitch.alpha = self.keepScreenLitOnlyWhenReceivingLabel.alpha = self.keepScreenLitOnlyWhenReceivingSwitch.alpha = (self.keepScreenLitSwitch.on ? 1.0f : 0.3f);
                     } completion:nil];
    
}

- (void)updateSettings {
    
    NSMutableDictionary* settings = [[NSMutableDictionary alloc] init];
    
    if (self.nameField.text)
        [settings setObject:self.nameField.text forKey:@"name"];
    
    if (self.authenticationField.text)
        [settings setObject:self.authenticationField.text forKey:@"password"];
    
    if (self.authenticationEnabledSwitch.on)
        [settings setObject:[NSNumber numberWithBool:self.authenticationEnabledSwitch.on] forKey:@"authenticationEnabled"];
    
    if (self.keepScreenLitSwitch.on) {
        
        [settings setObject:[NSNumber numberWithBool:self.keepScreenLitSwitch.on] forKey:@"keepScreenLit"];
        
        if (self.keepScreenLitOnlyWhenReceivingSwitch.on)
            [settings setObject:[NSNumber numberWithBool:self.keepScreenLitOnlyWhenReceivingSwitch.on] forKey:@"keepScreenLitOnlyWhenReceiving"];
        if (self.keepScreenLitOnlyWhenConnectedToPowerSwitch.on)
            [settings setObject:[NSNumber numberWithBool:self.keepScreenLitOnlyWhenConnectedToPowerSwitch.on] forKey:@"keepScreenLitOnlyWhenConnectedToPower"];
        
    }
    
    [AirFloatSharedAppDelegate setSettings: settings];
    
    [self updateVisuals:settings];
    
    [[NSNotificationCenter defaultCenter] postNotificationName:SettingsUpdatedNotification object:nil userInfo:settings];
    
    [settings release];
    
}

- (void)setAuthenticationEnabledSwitchOff {
    
    [self.authenticationEnabledSwitch setOn:NO animated:YES];
    
    [self.authenticationField becomeFirstResponder];
    
}

- (IBAction)authenticationSwitchValueChanged:(id)sender {
    
    if ([self.authenticationField.text length] == 0 && self.authenticationEnabledSwitch.on && !self.authenticationField.isFirstResponder) {
        
        [self.authenticationField shake];
        
        [self performSelector:@selector(setAuthenticationEnabledSwitchOff) withObject:nil afterDelay:0.5];
        
    }
    
    if (![self.authenticationField isFirstResponder])
        [self updateSettings];
    
}

- (IBAction)litSwitchChangedValue:(id)sender {
    
    [self updateSettings];
    
}

- (void)textFieldDidBeginEditing:(UITextField *)textField {
    
    UIButton* clearButton = (textField == self.nameField ? self.nameClearButton : self.authenticationClearButton);
    UIView* highlightedBackgroundView = (textField == self.nameField ? self.nameFieldHighlightedBackground : self.authenticationFieldHighlightedBackground);
    
    if (clearButton.hidden) {
        clearButton.alpha = 0.0;
        clearButton.hidden = NO;
    
        [UIView animateWithDuration:0.5
                              delay:0.0
                            options:UIViewAnimationOptionCurveEaseOut
                         animations:^{
                             clearButton.alpha = 1.0;
                             highlightedBackgroundView.alpha = 1.0;
                         } completion:nil];
        
    }
    
}

- (void)textFieldDidEndEditing:(UITextField *)textField {
    
    UIButton* clearButton = (textField == self.nameField ? self.nameClearButton : self.authenticationClearButton);
    UIView* highlightedBackgroundView = (textField == self.nameField ? self.nameFieldHighlightedBackground : self.authenticationFieldHighlightedBackground);
    
    [self updateSettings];
    
    [UIView animateWithDuration:0.5
                          delay:0.0
                        options:UIViewAnimationOptionCurveEaseOut
                     animations:^{
                         highlightedBackgroundView.alpha = 0.0;
                         if ([textField.text length] == 0)
                             clearButton.alpha = 0.0;
                     } completion:^(BOOL finished) {
                         if ([textField.text length] == 0)
                             clearButton.hidden = YES;
                     }];
    
    if (textField == self.authenticationField && [self.authenticationField.text length] == 0)
        [self.authenticationEnabledSwitch setOn:NO animated:YES];
    
}

- (BOOL)textFieldShouldReturn:(UITextField *)textField {
    
    [textField resignFirstResponder];
    
    return YES;
    
}

- (BOOL)textField:(UITextField *)textField shouldChangeCharactersInRange:(NSRange)range replacementString:(NSString *)string {
    
    if (textField == self.authenticationField)
        [self.authenticationEnabledSwitch setOn:([[textField.text stringByReplacingCharactersInRange:range withString:string] length] > 0)
                                       animated:YES];
    
    return YES;
    
}

- (void)scrollViewDidScroll:(UIScrollView *)scrollView {
    
    [self.nameField resignFirstResponder];
    [self.authenticationField resignFirstResponder];
    
}

@end

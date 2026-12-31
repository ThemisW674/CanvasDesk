#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>
#import <objc/runtime.h>

// Supply the optional WebKit callbacks missing from the default UI delegate.
// Keep its normal file chooser, download and new-window handling.
static NSAlert *panel(NSString *message, BOOL choice) {
    NSAlert *alert = [NSAlert new];
    alert.messageText = @"CanvasDesk";
    alert.informativeText = message ?: @"";
    [alert addButtonWithTitle:@"确定"];
    if (choice) {
        [[alert addButtonWithTitle:@"取消"] setKeyEquivalent:@"\e"];
    }
    return alert;
}
void showStorageError(const char *text) {
    [NSApp activateIgnoringOtherApps:YES];
    [panel([NSString stringWithUTF8String:text], NO) runModal];
}

char *chooseDataFolder(void) {
    NSOpenPanel *picker = [NSOpenPanel openPanel];
    picker.canChooseDirectories = YES;
    picker.canChooseFiles = NO;
    picker.canCreateDirectories = YES;
    picker.message = @"将在所选文件夹内新建「CanvasDesk 项目数据」。请选择本地磁盘。";
    if ([picker runModal] != NSModalResponseOK || !picker.URL.isFileURL) return NULL;
    return strdup(picker.URL.path.UTF8String);
}

int confirmDataChange(const char *text, const char *action) {
    NSAlert *alert = panel([NSString stringWithUTF8String:text], NO);
    alert.alertStyle = NSAlertStyleWarning;
    alert.buttons.firstObject.title = @"取消";
    [alert addButtonWithTitle:[NSString stringWithUTF8String:action]];
    return [alert runModal] == NSAlertSecondButtonReturn;
}

static void confirmDialog(id __unused self, SEL __unused cmd, WKWebView *__unused view, NSString *text, WKFrameInfo *frame, void (^done)(BOOL)) {
    done(frame.mainFrame && [panel(text, YES) runModal]==NSAlertFirstButtonReturn);
}
static void notice(id __unused self, SEL __unused cmd, WKWebView *__unused view, NSString *text, WKFrameInfo *frame, void (^done)(void)) {
    if (frame.mainFrame) [panel(text, NO) runModal];
    done();
}
static void prompt(id __unused self, SEL __unused cmd, WKWebView *__unused view, NSString *text, NSString *value, WKFrameInfo *frame, void (^done)(NSString *)) {
    if (!frame.mainFrame) { done(nil); return; }
    NSAlert *alert=panel(text,YES);
    NSTextField *input=[[NSTextField alloc] initWithFrame:NSMakeRect(0,0,310,24)];
    input.stringValue=value ?: @"";
    alert.accessoryView=input;
    alert.window.initialFirstResponder=input;
    done([alert runModal]==NSAlertFirstButtonReturn ? input.stringValue : nil);
}
// On macOS Wry also applies the window's navigation rule to subframes.
// Keep its policy for the main document, popups, downloads and every other URL.
@interface CanvasFramePolicy : NSObject <WKNavigationDelegate>
@property(nonatomic,strong) id<WKNavigationDelegate> original;
@end
@implementation CanvasFramePolicy
- (BOOL)respondsToSelector:(SEL)sel {
    return [super respondsToSelector:sel] || [self.original respondsToSelector:sel];
}
- (id)forwardingTargetForSelector:(SEL)sel { return self.original; }
- (void)webView:(WKWebView *)view decidePolicyForNavigationAction:(WKNavigationAction *)action
        decisionHandler:(void (^)(WKNavigationActionPolicy))done {
    NSURL *url=action.request.URL;
    if (action.targetFrame && !action.targetFrame.mainFrame && !action.shouldPerformDownload) {
        BOOL https=[url.scheme isEqualToString:@"https"] && !url.user && !url.password && (!url.port || url.port.integerValue==443);
        BOOL form=[url.host isEqualToString:@"docs.google.com"] && [url.path hasPrefix:@"/forms/d/e/"] &&
            ([@[@"viewform",@"formResponse"] containsObject:url.lastPathComponent]);
        BOOL chart=[url.host isEqualToString:@"www.tradingview-widget.com"] &&
            [url.path isEqualToString:@"/embed-widget/advanced-chart"];
        // An opaque data: document keeps the provider module outside the app origin.
        BOOL wrapper=action.sourceFrame.mainFrame && url.absoluteString.length<4096 &&
            [url.absoluteString hasPrefix:@"data:text/html;charset=utf-8,%3C!doctype%20html%3E%3C!--cd-view--%3E"];
        if (wrapper || (https && (form || chart))) {
            done(WKNavigationActionPolicyAllow);
            return;
        }
    }
    [self.original webView:view decidePolicyForNavigationAction:action decisionHandler:done];
}
@end

// Capture this application's own WKWebView only. No screen, microphone or file access.
API_AVAILABLE(macos(11.0))
@interface CanvasRecorder : NSObject <WKScriptMessageHandlerWithReply>
@property(nonatomic) NSInteger port;
@property(nonatomic,copy) NSString *key;
@property(nonatomic,copy) NSString *page;
@property(nonatomic) NSTimeInterval deadline;
@property(nonatomic) BOOL busy;
@end
@implementation CanvasRecorder
- (void)userContentController:(WKUserContentController *)controller
      didReceiveScriptMessage:(WKScriptMessage *)message replyHandler:(void (^)(id, NSString *))reply {
    WKWebView *view=message.webView;
    NSURL *url=view.URL;
    WKSecurityOrigin *origin=message.frameInfo.securityOrigin;
    NSString *path=url.path;
    if (!view || !message.frameInfo.mainFrame || self.port < 1 ||
        ![origin.protocol isEqual:@"http"] || ![origin.host isEqual:@"127.0.0.1"] ||
        origin.port!=self.port || ![url.host isEqual:origin.host] || url.port.integerValue!=self.port ||
        ![url.scheme isEqual:origin.protocol] || !path ||
        [path rangeOfString:@"^(/|/p/[a-f0-9]{24}/edit)$" options:NSRegularExpressionSearch].location==NSNotFound ||
        ![message.body isKindOfClass:NSDictionary.class]) {
        reply(nil,@"仅限本机搭建页录屏。");
        return;
    }
    NSDictionary *body=message.body;
    NSString *action=body[@"action"];
    NSTimeInterval now=NSProcessInfo.processInfo.systemUptime;
    if ([action isEqual:@"start"] && !self.busy) {
        self.key=nil;
        self.busy=YES;
        NSAlert *alert=panel(@"允许录制当前 CanvasDesk 窗口内的项目操作？画面将包含可见数据。请避开敏感内容，完成后在本机预览并导出。",YES);
        alert.buttons.firstObject.title=@"允许本次录屏";
        NSModalResponse result=[alert runModal];
        self.busy=NO;
        if (result!=NSAlertFirstButtonReturn || ![view.URL.path isEqual:path]) {
            reply(nil,@"已取消录屏。");
            return;
        }
        self.key=NSUUID.UUID.UUIDString;
        self.page=path;
        self.deadline=NSProcessInfo.processInfo.systemUptime+180;
        reply(self.key,nil);
        return;
    }
    if (!self.key || ![self.key isEqual:body[@"key"]] || ![self.page isEqual:path] || now>self.deadline) {
        reply(nil,@"录屏许可已结束。");
        return;
    }
    if ([action isEqual:@"stop"]) {self.key=nil;reply(@YES,nil);return;}
    if (![action isEqual:@"frame"] || self.busy) {reply(nil,@"上一帧尚未完成。");return;}
    for (NSString *k in @[@"x",@"y",@"w",@"h"]) {
        if (![body[k] isKindOfClass:NSNumber.class] || !(0 <= [body[k] doubleValue] && [body[k] doubleValue] <= 1)) {
            reply(nil,@"画面区域无效。");
            return;
        }
    }
    CGRect bounds=view.bounds;
    CGFloat w=CGRectGetWidth(bounds), h=CGRectGetHeight(bounds);
    CGRect rect=CGRectIntersection(bounds,CGRectMake(w*[body[@"x"] doubleValue],h*[body[@"y"] doubleValue],
                                            w*[body[@"w"] doubleValue],h*[body[@"h"] doubleValue]));
    if (CGRectIsNull(rect) || rect.size.width<24 || rect.size.height<24) {reply(nil,@"未找到项目画面。");return;}
    WKSnapshotConfiguration *cfg=[WKSnapshotConfiguration new];
    cfg.rect=rect;
    cfg.snapshotWidth=@(MIN(1440.0,MIN(rect.size.width,1080.0*rect.size.width/rect.size.height)));
    self.busy=YES;
    NSString *key=self.key;
    [view takeSnapshotWithConfiguration:cfg completionHandler:^(NSImage *image, NSError *err) {
        self.busy=NO;
        if (!image || err || ![self.key isEqual:key] || ![view.URL isEqual:url]) {
            reply(nil,@"当前画面已改变，请重新录制。");
            return;
        }
        CGImageRef pixels=[image CGImageForProposedRect:NULL context:nil hints:nil];
        NSBitmapImageRep *rep=pixels?[[NSBitmapImageRep alloc] initWithCGImage:pixels]:nil;
        NSData *data=[rep representationUsingType:NSBitmapImageFileTypeJPEG
                                      properties:@{NSImageCompressionFactor:@0.88}];
        if (!data || data.length>6*1024*1024) {reply(nil,@"画面过大，请缩小窗口。");return;}
        reply([data base64EncodedStringWithOptions:0],nil);
    }];
}
@end

void setupDialogs(void *ptr, unsigned short port) {
    WKWebView *view=(__bridge WKWebView *)ptr;
    if (@available(macOS 11.0,*)) {
        CanvasRecorder *capture=[CanvasRecorder new];
        capture.port=port;
        [view.configuration.userContentController addScriptMessageHandlerWithReply:capture
                contentWorld:WKContentWorld.pageWorld name:@"canvasRecorder"];
    }
    CanvasFramePolicy *policy=[CanvasFramePolicy new];
    policy.original=view.navigationDelegate;
    objc_setAssociatedObject(view,@selector(navigationDelegate),policy,OBJC_ASSOCIATION_RETAIN_NONATOMIC);
    view.navigationDelegate=policy;
    id<WKUIDelegate> delegate=view.UIDelegate;
    Class cls=object_getClass(delegate);
    if (!cls) return;
    class_addMethod(cls,@selector(webView:runJavaScriptConfirmPanelWithMessage:initiatedByFrame:completionHandler:),(IMP)confirmDialog,"v@:@@@@?");
    class_addMethod(cls,@selector(webView:runJavaScriptAlertPanelWithMessage:initiatedByFrame:completionHandler:),(IMP)notice,"v@:@@@@?");
    class_addMethod(cls,@selector(webView:runJavaScriptTextInputPanelWithPrompt:defaultText:initiatedByFrame:completionHandler:),(IMP)prompt,"v@:@@@@@?");
    view.UIDelegate=nil;
    view.UIDelegate=delegate;
}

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
void setupDialogs(void *ptr) {
    WKWebView *view=(__bridge WKWebView *)ptr;
    id<WKUIDelegate> delegate=view.UIDelegate;
    Class cls=object_getClass(delegate);
    if (!cls) return;
    class_addMethod(cls,@selector(webView:runJavaScriptConfirmPanelWithMessage:initiatedByFrame:completionHandler:),(IMP)confirmDialog,"v@:@@@@?");
    class_addMethod(cls,@selector(webView:runJavaScriptAlertPanelWithMessage:initiatedByFrame:completionHandler:),(IMP)notice,"v@:@@@@?");
    class_addMethod(cls,@selector(webView:runJavaScriptTextInputPanelWithPrompt:defaultText:initiatedByFrame:completionHandler:),(IMP)prompt,"v@:@@@@@?");
    view.UIDelegate=nil;
    view.UIDelegate=delegate;
}

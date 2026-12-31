import Cocoa
import WebKit

final class Viewer: NSObject, NSApplicationDelegate, WKUIDelegate, WKNavigationDelegate, WKDownloadDelegate {
    private let host = Process()
    private let pipe = Pipe()
    private let lifetime = Pipe()
    private var window: NSWindow!
    private var view: WKWebView!
    private var didOpen = false
    private var stopping = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        window = NSWindow(contentRect: NSRect(x:0,y:0,width:1200,height:780),
                          styleMask:[.titled,.resizable,.closable,.miniaturizable],backing:.buffered,defer:false)
        window.title = (Bundle.main.object(forInfoDictionaryKey:"CFBundleName") as? String) ?? "Workspace"
        window.center()
        view = WKWebView(frame:window.contentView!.bounds)
        view.uiDelegate = self
        view.navigationDelegate = self
        window.contentView = view
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps:true)
        host.executableURL = Bundle.main.resourceURL!.appendingPathComponent("engine/ProjectHost")
        host.arguments = NSEvent.modifierFlags.contains(.option) ? ["--viewer","--setup"] : ["--viewer"]
        host.standardInput = lifetime
        host.standardOutput = pipe
        pipe.fileHandleForReading.readabilityHandler = { [weak self] file in
            let data = file.availableData
            if data.isEmpty { file.readabilityHandler = nil; return }
            guard let s = String(data:data,encoding:.utf8), s.hasPrefix("OPEN "),
                  let url = URL(string:String(s.dropFirst(5)).trimmingCharacters(in:.whitespacesAndNewlines)),
                  url.host == "127.0.0.1", url.scheme == "http" else {return}
            DispatchQueue.main.async {
                self?.didOpen = true
                self?.view.load(URLRequest(url:url))
            }
        }
        host.terminationHandler = { [weak self] proc in
            let busy = proc.terminationStatus == 73
            DispatchQueue.main.async { self?.failed(busy: busy) }
        }
        do { try host.run() } catch { failed() }
    }
    func failed(busy:Bool = false) {
        if stopping {return}
        let a = NSAlert()
        a.messageText = didOpen ? "应用服务已停止" : "无法启动项目"
        a.informativeText = busy ? "该运行目录正在使用或无法锁定。请退出旧程序后重试。" :
            "请核对版本和数据目录。按住 Option 键启动可重新选择端口。"
        a.runModal()
        NSApp.terminate(nil)
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender:NSApplication)->Bool {true}
    func applicationWillTerminate(_ notification:Notification) {
        stopping = true
        try? lifetime.fileHandleForWriting.close()
    }
    func webView(_ v:WKWebView,runJavaScriptAlertPanelWithMessage msg:String,initiatedByFrame frame:WKFrameInfo,completionHandler finish:@escaping ()->Void) {
        let a = NSAlert(); a.messageText = msg; a.runModal(); finish()
    }
    func webView(_ v:WKWebView,runJavaScriptConfirmPanelWithMessage msg:String,initiatedByFrame frame:WKFrameInfo,completionHandler finish:@escaping (Bool)->Void) {
        let a = NSAlert(); a.messageText = msg
        a.addButton(withTitle:"确认"); a.addButton(withTitle:"取消")
        finish(a.runModal() == .alertFirstButtonReturn)
    }
    func webView(_ v:WKWebView,runJavaScriptTextInputPanelWithPrompt prompt:String,defaultText:String?,initiatedByFrame frame:WKFrameInfo,completionHandler finish:@escaping (String?)->Void) {
        let a = NSAlert(); a.messageText = prompt
        let input = NSTextField(frame:NSRect(x:0,y:0,width:320,height:25))
        input.stringValue = defaultText ?? ""; a.accessoryView = input
        a.addButton(withTitle:"确认"); a.addButton(withTitle:"取消")
        finish(a.runModal() == .alertFirstButtonReturn ? input.stringValue : nil)
    }
    func webView(_ v:WKWebView,runOpenPanelWith parameters:WKOpenPanelParameters,initiatedByFrame frame:WKFrameInfo,completionHandler finish:@escaping ([URL]?)->Void) {
        let panel = NSOpenPanel(); panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.beginSheetModal(for:window){ result in finish(result == .OK ? panel.urls : nil) }
    }
    func webView(_ v:WKWebView,decidePolicyFor action:WKNavigationAction,decisionHandler decide:@escaping(WKNavigationActionPolicy)->Void) {
        if action.shouldPerformDownload {decide(.download);return}
        if let url = action.request.url, action.targetFrame?.isMainFrame != false,
           ["http","https"].contains(url.scheme ?? ""),url.host != "127.0.0.1" {
            if action.navigationType == .linkActivated { NSWorkspace.shared.open(url) }
            decide(.cancel);return
        }
        decide(.allow)
    }
    func webView(_ v:WKWebView,navigationAction:WKNavigationAction,didBecome download:WKDownload) { download.delegate = self }
    func download(_ download:WKDownload,decideDestinationUsing response:URLResponse,suggestedFilename filename:String,completionHandler finish:@escaping(URL?)->Void) {
        let panel = NSSavePanel(); panel.nameFieldStringValue = filename
        panel.beginSheetModal(for:window){ result in finish(result == .OK ? panel.url : nil) }
    }
}
let viewer = Viewer()
let app = NSApplication.shared
app.setActivationPolicy(.regular)
app.delegate = viewer
app.run()

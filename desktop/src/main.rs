#![cfg_attr(target_os = "windows", windows_subsystem = "windows")]

mod storage;
use storage::Storage;

use std::{
    io::{BufRead, BufReader, Write},
    process::{Child, Command, Stdio},
    sync::{
        atomic::{AtomicUsize, Ordering},
        Mutex,
    },
};
use tauri::{
    menu::{Menu, MenuItem},
    tray::TrayIconBuilder,
    webview::{DownloadEvent, NewWindowResponse},
    AppHandle, Manager, RunEvent, Url, WebviewUrl, WebviewWindow, WebviewWindowBuilder,
    WindowEvent,
};

struct Backend(Mutex<Child>);
impl Backend {
    fn stop(&self) {
        if let Ok(mut child) = self.0.lock() {
            drop(child.stdin.take());
            let _ = child.wait();
        }
    }
}

fn reveal(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.show();
        let _ = window.unminimize();
        let _ = window.set_focus();
    }
}

fn command(program: &str) -> Command {
    let c = Command::new(program);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        let mut c = c;
        c.creation_flags(0x08000000);
        return c;
    }
    #[cfg(not(windows))]
    c
}

fn start(app: &AppHandle) -> Result<(Backend, Url, Storage), Box<dyn std::error::Error>> {
    let exe = std::env::current_exe()?;
    #[cfg(target_os = "macos")]
    let (base, engine) = (
        exe.ancestors().nth(4).unwrap(),
        exe.parent()
            .unwrap()
            .join("../Resources/engine/canvasdesk-host"),
    );
    #[cfg(windows)]
    let (base, engine) = (
        exe.parent().unwrap(),
        exe.parent().unwrap().join("engine/canvasdesk-host.exe"),
    );
    // A trial build must not fall through to the installed profile, even after it is moved.
    let preview = cfg!(feature = "preview");
    if preview != (app.config().identifier == "app.canvasdesk.studio.preview") {
        return Err("试用程序标识不一致，未打开项目目录。".into());
    }
    let profile = if preview {
        base.join("Trial").join("CanvasDesk")
    } else {
        app.path().local_data_dir()?.join("CanvasDesk")
    };
    let shared = profile.join("Data");
    let portable = base.join("CanvasDesk Data");
    let legacy = app.path().app_local_data_dir()?;
    // Once bound, a missing catalog must be diagnosed, never replaced by a blank profile.
    let root = if preview || profile.join("storage.json").try_exists()? || shared.try_exists()? {
        shared
    } else if portable.try_exists()? {
        portable
    } else if legacy.join("catalog.db").try_exists()? {
        legacy
    } else {
        shared
    };
    let mut process = command(
        engine
            .canonicalize()?
            .to_str()
            .ok_or("Invalid backend path")?,
    );
    if preview {
        process.env_remove("CANVASDESK_PROJECT_PG");
    }
    let mut child = process
        .arg(if preview { "--desktop-preview" } else { "--desktop" })
        .arg(&root)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()?;
    let mut line = String::new();
    BufReader::new(child.stdout.take().unwrap()).read_line(&mut line)?;
    if let Some(message) = line.trim().strip_prefix('!') {
        let _ = child.wait();
        return Err(message.to_owned().into());
    }
    let port: u16 = line.trim().parse()?;
    let home = Url::parse(&format!("http://127.0.0.1:{port}/"))?;
    let storage = Storage { engine, base:root, home:home.clone(), pending:Mutex::new(None), updating:Mutex::new(false), catalog:Mutex::new(None) };
    Ok((Backend(Mutex::new(child)), home, storage))
}

fn local(url: &Url) -> bool {
    url.scheme() == "http" && url.host_str() == Some("127.0.0.1") && url.port().is_some()
}

fn window(app: &AppHandle, label: &str, url: Url) -> tauri::Result<WebviewWindow> {
    static NEXT: AtomicUsize = AtomicUsize::new(1);
    let handle = app.clone();
    #[cfg(target_os = "macos")]
    let editor = label == "main" || url.path() == "/" || url.path().ends_with("/edit");
    let builder = WebviewWindowBuilder::new(app, label, WebviewUrl::External(url));
    #[cfg(target_os = "macos")]
    let builder = if editor {
        builder
            .title_bar_style(tauri::TitleBarStyle::Overlay)
            .hidden_title(true)
            .traffic_light_position(tauri::LogicalPosition::new(16., 29.))
            .initialization_script("window.__CANVASDESK_MAC_FRAME__ = true;")
    } else {
        builder
    };
    let w = builder
        .disable_drag_drop_handler()
        .title(if cfg!(feature = "preview") { "CanvasDesk · 隔离试用" } else { "CanvasDesk" })
        .inner_size(1360., 880.)
        .min_inner_size(830., 560.)
        .on_navigation(|u| local(u) || matches!(u.scheme(), "about" | "blob"))
        .on_download(|_, event| match event {
            DownloadEvent::Requested { url, .. } => local(&url) || url.scheme() == "blob",
            _ => true,
        })
        .on_new_window(move |u, _| {
            if local(&u) {
                let h = handle.clone();
                std::thread::spawn(move || {
                    let id = NEXT.fetch_add(1, Ordering::Relaxed);
                    let _ = window(&h, &format!("view-{id}"), u);
                });
            }
            NewWindowResponse::Deny
        })
        .build()?;
    #[cfg(target_os = "macos")]
    {
        let port = app.state::<Storage>().home.port().unwrap_or_default();
        w.with_webview(move |wv| unsafe {
            extern "C" {
                fn setupDialogs(ptr: *mut std::ffi::c_void, port: u16);
            }
            setupDialogs(wv.inner(), port);
        })?;
    }
    Ok(w)
}

fn storage_error(message: &str) -> ! {
    #[cfg(target_os = "macos")]
    unsafe {
        extern "C" {
            fn showStorageError(text: *const std::ffi::c_char);
        }
        let text = std::ffi::CString::new(message).unwrap();
        showStorageError(text.as_ptr());
    }
    #[cfg(windows)]
    unsafe {
        #[link(name = "user32")]
        extern "system" {
            fn MessageBoxW(hwnd: isize, text: *const u16, title: *const u16, flags: u32) -> i32;
        }
        let text: Vec<_> = message.encode_utf16().chain([0]).collect();
        let title: Vec<_> = "CanvasDesk".encode_utf16().chain([0]).collect();
        MessageBoxW(0, text.as_ptr(), title.as_ptr(), 0x10);
    }
    std::process::exit(1);
}

fn main() {
    let app = tauri::Builder::default()
        .invoke_handler(tauri::generate_handler![storage::manage_storage, storage::client_update, storage::catalog_admin])
        .plugin(tauri_plugin_single_instance::init(|app, _, _| reveal(app)))
        .setup(|app| {
            let (backend, url, storage) =
                start(app.handle()).unwrap_or_else(|err| storage_error(&err.to_string()));
            app.manage(backend);
            app.manage(storage);
            app.add_capability(
                tauri::ipc::CapabilityBuilder::new("editor-storage")
                    .local(false)
                    .remote(url.to_string())
                    .remote(format!("{url}p/*/edit"))
                    .windows(["main", "view-*"])
                    .permission("allow-data-manager"),
            )?;
            // Only the editor served by this process may drag the window from its header.
            #[cfg(target_os = "macos")]
            app.add_capability(
                tauri::ipc::CapabilityBuilder::new("editor-titlebar")
                    .local(false)
                    .remote(url.to_string())
                    .remote(format!("{url}p/*/edit"))
                    .windows(["main", "view-*"])
                    .permission("core:window:allow-start-dragging")
                    .permission("core:window:allow-internal-toggle-maximize"),
            )?;
            let open = MenuItem::with_id(app, "open", "显示 CanvasDesk", true, None::<&str>)?;
            let files = MenuItem::with_id(app, "files", "打开项目数据目录", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "退出并停止后台", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&open, &files, &quit])?;
            TrayIconBuilder::new()
                .icon(app.default_window_icon().unwrap().clone())
                .tooltip(if cfg!(feature = "preview") { "CanvasDesk · 隔离试用" } else { "CanvasDesk" })
                .menu(&menu)
                .on_menu_event(move |app, event| match event.id.as_ref() {
                    "open" => reveal(app),
                    "files" => {
                        let _ = app.state::<Storage>().open(false);
                    }
                    "quit" => app.exit(0),
                    _ => {}
                })
                .build(app)?;
            window(app.handle(), "main", url)?;
            Ok(())
        })
        .on_window_event(|w, event| {
            if let WindowEvent::CloseRequested { api, .. } = event {
                if w.label() == "main" {
                    api.prevent_close();
                    // Hiding keeps the draft and timers alive. Revoke this page's Agent access.
                    if let Some(url) = w.get_webview_window("main").and_then(|v| v.url().ok()) {
                        if let ["", "p", pid, "edit"] =
                            url.path().split('/').collect::<Vec<_>>()[..]
                        {
                            if let Ok(mut child) = w.state::<Backend>().0.lock() {
                                if let Some(pipe) = child.stdin.as_mut() {
                                    let _ = writeln!(pipe, "{pid}");
                                }
                            }
                        }
                    }
                    let _ = w.hide();
                }
            }
        })
        .build(tauri::generate_context!())
        .expect("CanvasDesk startup failed");
    app.run(|app, event| match event {
        #[cfg(target_os = "macos")]
        RunEvent::Reopen { .. } => reveal(app),
        RunEvent::ExitRequested { api, .. } => {
            if app.state::<Storage>().updating.try_lock().is_err() {
                api.prevent_exit();
            }
        }
        RunEvent::Exit => {
            app.state::<Backend>().stop();
            app.state::<Storage>().finish();
        }
        _ => {}
    });
}

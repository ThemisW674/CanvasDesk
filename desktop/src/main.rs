#![cfg_attr(target_os = "windows", windows_subsystem = "windows")]

use std::{
    io::{BufRead, BufReader, Write},
    path::PathBuf,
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

fn start(app: &AppHandle) -> Result<(Backend, Url, PathBuf), Box<dyn std::error::Error>> {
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
    let portable = base.join("CanvasDesk Data");
    let root = if portable.is_dir() {
        portable
    } else {
        app.path().app_local_data_dir()?
    };
    std::fs::create_dir_all(&root)?;
    let log = std::fs::File::create(root.join("desktop.log"))?;
    let mut child = command(
        engine
            .canonicalize()?
            .to_str()
            .ok_or("Invalid backend path")?,
    )
    .arg("--desktop")
    .arg(&root)
    .stdin(Stdio::piped())
    .stdout(Stdio::piped())
    .stderr(log)
    .spawn()?;
    let mut line = String::new();
    BufReader::new(child.stdout.take().unwrap()).read_line(&mut line)?;
    let port: u16 = line.trim().parse()?;
    Ok((
        Backend(Mutex::new(child)),
        Url::parse(&format!("http://127.0.0.1:{port}/"))?,
        root,
    ))
}

fn local(url: &Url) -> bool {
    url.scheme() == "http" && url.host_str() == Some("127.0.0.1") && url.port().is_some()
}

fn window(app: &AppHandle, label: &str, url: Url) -> tauri::Result<WebviewWindow> {
    static NEXT: AtomicUsize = AtomicUsize::new(1);
    let handle = app.clone();
    let w = WebviewWindowBuilder::new(app, label, WebviewUrl::External(url))
        .disable_drag_drop_handler()
        .title("CanvasDesk")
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
    w.with_webview(|wv| unsafe {
        extern "C" {
            fn setupDialogs(ptr: *mut std::ffi::c_void);
        }
        setupDialogs(wv.inner());
    })?;
    Ok(w)
}

fn main() {
    let app = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _, _| reveal(app)))
        .setup(|app| {
            let (backend, url, root) = start(app.handle())?;
            app.manage(backend);
            let open = MenuItem::with_id(app, "open", "显示 CanvasDesk", true, None::<&str>)?;
            let files = MenuItem::with_id(app, "files", "打开项目数据目录", true, None::<&str>)?;
            let quit = MenuItem::with_id(app, "quit", "退出并停止后台", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&open, &files, &quit])?;
            TrayIconBuilder::new()
                .icon(app.default_window_icon().unwrap().clone())
                .tooltip("CanvasDesk")
                .menu(&menu)
                .on_menu_event(move |app, event| match event.id.as_ref() {
                    "open" => reveal(app),
                    "files" => {
                        let _ = command(if cfg!(windows) {
                            "explorer.exe"
                        } else {
                            "/usr/bin/open"
                        })
                        .arg(&root)
                        .spawn();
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
        RunEvent::Exit => app.state::<Backend>().stop(),
        _ => {}
    });
}

use super::{command, storage_error};
use serde_json::{json, Value};
use std::{io::Write, path::PathBuf, process::Stdio, sync::Mutex};
use tauri::{Manager, Url, WebviewWindow};

pub struct Storage {
    pub engine: PathBuf,
    pub base: PathBuf,
    pub home: Url,
    pub pending: Mutex<Option<Value>>,
    pub updating: Mutex<bool>,
    pub catalog: Mutex<Option<(String, std::time::Instant, Value)>>,
}

impl Storage {
    fn run(&self, request: Value) -> Result<Value, String> {
        let failed = "无法检查项目数据，请检查本机后台和磁盘权限。";
        let mut proc = command(self.engine.to_str().ok_or(failed)?)
            .arg("--storage").arg(&self.base)
            .stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null())
            .spawn().map_err(|_| failed)?;
        let mut pipe = proc.stdin.take().ok_or(failed)?;
        let sent = pipe.write_all(request.to_string().as_bytes());
        drop(pipe);
        let output = proc.wait_with_output().map_err(|_| failed)?;
        if sent.is_err() || !output.status.success() {
            return Err(failed.into());
        }
        let value: Value = serde_json::from_slice(&output.stdout).map_err(|_| failed)?;
        if let Some(error) = value["error"].as_str() {
            return Err(error.to_string());
        }
        Ok(value)
    }

    pub fn open(&self, backups: bool) -> Result<(), String> {
        let path = if backups {
            self.base.parent().unwrap().join("Backups")
        } else {
            let result = self.run(json!({"action":"path"}))?;
            PathBuf::from(result["path"].as_str().ok_or("项目数据目录不可用。")?)
        };
        if !path.is_dir() || path.is_symlink() {
            return Err("目录不存在或尚未生成备份。".into());
        }
        command(if cfg!(windows) { "explorer.exe" } else { "/usr/bin/open" })
            .arg(path).spawn().map_err(|_| "无法打开文件夹。")?;
        Ok(())
    }

    // Run once after the editor, timers and host have stopped. Never replay a request on a later boot.
    pub fn finish(&self) {
        if let Some(operation) = self.pending.lock().unwrap().take() {
            if let Err(message) = self.run(operation) {
                storage_error(&message);
            }
        }
    }
}

fn check_editor(window: &WebviewWindow, storage: &Storage) -> Result<(), String> {
    let url = window.url().map_err(|_| "无法确认编辑器来源。")?;
    if url.origin() != storage.home.origin() || !(url.path()=="/" ||
        matches!(url.path().split('/').collect::<Vec<_>>().as_slice(), ["","p",_,"edit"])) {
        return Err("请从桌面搭建器的系统设置操作。".into());
    }
    Ok(())
}

#[tauri::command]
pub async fn catalog_admin(window: WebviewWindow, action: String, key: Option<String>) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let storage = window.state::<Storage>();
        check_editor(&window, &storage)?;
        let mut session = storage.catalog.try_lock().map_err(|_| "正在核对官方目录。")?;
        if action == "logout" {
            *session = None; // Local session only. Do not sign out of the user's GitHub CLI.
            return Ok(Value::Null);
        }
        let busy = storage.updating.try_lock().map_err(|_| "正在检查更新。")?;
        if *busy || storage.pending.lock().unwrap().is_some() {
            return Err("已有重启任务。".into());
        }
        let expired = "管理员会话已过期，请重新登录。";
        let mut request = json!({"action":format!("catalog-{action}")});
        let (message, button) = match action.as_str() {
            "login" => ("使用本机 GitHub CLI 核对 CanvasDesk-Blocks 管理员身份并读取官方目录？会话仅在本窗口内有效，15 分钟后到期。".to_string(), "核对身份"),
            "browser" => ("打开 GitHub 官方登录页？GitHub CLI 将复制一次性授权码到剪贴板，并在本机保存登录。".to_string(), "浏览器登录"),
            "archive" | "restore" => {
                let (label, when, view) = session.as_ref().ok_or(expired)?;
                if label != window.label() || when.elapsed().as_secs() >= 900 {
                    return Err(expired.into());
                }
                let id = key.ok_or("请选择组件。")?;
                let item = view["items"].as_array().and_then(|list| list.iter().find(|r| r["key"] == id));
                let archived = view["policy"]["archived"].as_array().is_some_and(|a| a.contains(&json!(id)));
                if (action == "archive" && (item.is_none() || archived)) || (action == "restore" && !archived) {
                    return Err("组件状态已变动，请重新登录。".into());
                }
                let verb = if archived { "恢复上架" } else { "在线下架" };
                let name = item.and_then(|r| r["name"].as_str()).unwrap_or("历史组件");
                let account = view["account"].as_str().ok_or(expired)?;
                request["key"] = json!(id);
                for field in ["account", "sha", "version"] {
                    request[field] = view[field].clone();
                }
                (format!("GitHub @{account} · {verb}\n{name}（{id}）\n将向 CanvasDesk-Blocks（仓库 1502731292）的 main 分支提交公开目录变更。所有同步目录的新版客户端将生效。已有项目及组件文件保留。"), verb)
            }
            _ => return Err("未知的目录操作。".into()),
        };
        let (tx, rx) = std::sync::mpsc::channel();
        window.run_on_main_thread(move || {
            let _ = tx.send(confirm(&message, button));
        }).map_err(|_| "无法显示系统确认。")?;
        if !rx.recv().unwrap_or(false) {
            return Ok(Value::Null);
        }
        check_editor(&window, &storage)?;
        let last = session.take();
        let since = if matches!(action.as_str(), "login" | "browser") {
            std::time::Instant::now()
        } else {
            let (_, when, _) = last.ok_or(expired)?;
            if when.elapsed().as_secs() >= 900 {
                return Err(expired.into());
            }
            when
        };
        let view = storage.run(request)?;
        if view["account"].is_string() {
            *session = Some((window.label().into(), since, view.clone()));
        }
        Ok(view)
    }).await.map_err(|_| "无法核对官方目录。")?
}

#[tauri::command]
pub async fn client_update(window: WebviewWindow, version: Option<String>) -> Result<Value, String> {
    tauri::async_runtime::spawn_blocking(move || {
        let storage = window.state::<Storage>();
        check_editor(&window, &storage)?;
        let mut busy = storage.updating.try_lock().map_err(|_| "正在检查更新。")?;
        if *busy || storage.pending.lock().unwrap().is_some() {
            return Err("已有重启任务。".into());
        }
        let info = storage.run(json!({"action":"client-check"}))?;
        let Some(requested) = version else { return Ok(info); };
        if info["available"] != true || info["note"] != "" || info["latest"] != requested {
            return Err("版本已变动或当前程序不支持自动更新，请重新检查。".into());
        }
        if window.webview_windows().len() != 1 {
            return Err("请先保存并关闭其他项目窗口，再从主窗口更新。".into());
        }
        let message = format!("CanvasDesk {} → {}（{:.1} MB）\n从 GitHub 下载正式版，校验后退出并重启。程序旁将保留本次更新前的版本，项目数据仍在原目录。请确认已保存工作。",
            info["current"].as_str().unwrap_or_default(), requested,
            info["size"].as_u64().unwrap_or_default() as f64 / 1_000_000.0);
        let (tx, rx) = std::sync::mpsc::channel();
        window.run_on_main_thread(move || {
            let _ = tx.send(confirm(&message, "下载并重启"));
        }).map_err(|_| "无法显示系统确认。")?;
        if !rx.recv().unwrap_or(false) {
            return Ok(Value::Null);
        }
        check_editor(&window, &storage)?;
        let ticket = storage.run(json!({"action":"client-download","sha256":info["sha256"],"latest":requested}))?;
        let mut pending = storage.pending.lock().unwrap();
        if pending.is_some() || window.webview_windows().len() != 1 {
            return Err("有其他窗口或重启任务，请关闭后重新检查。".into());
        }
        *pending = Some(json!({"action":"client-finish","ticket":ticket,"parent":std::process::id()}));
        *busy = true;
        drop(pending);
        drop(busy);
        window.app_handle().exit(0);
        Ok(json!({"restarting":true}))
    }).await.map_err(|_| "无法检查更新，请稍后重试。")?
}

#[tauri::command]
pub fn manage_storage(window: WebviewWindow, action: String, id: Option<String>, project: Option<String>) -> Result<Value, String> {
    let storage = window.state::<Storage>();
    check_editor(&window, &storage)?;
    let _guard = storage.updating.try_lock().map_err(|_| "请等待更新检查结束。")?;
    let mut request = json!({"action":action});
    match action.as_str() {
        "list" => return storage.run(request),
        "open" | "backups" => {
            storage.open(action=="backups")?;
            return Ok(Value::Null);
        }
        "move" => match choose_folder() {
            Some(path) => request["folder"] = json!(path),
            None => return Ok(Value::Null),
        },
        "default" => (),
        "restore" | "projects" | "project" => {
            request["id"] = json!(id.ok_or("请选择备份。")?);
            if action=="projects" {
                return storage.run(request);
            }
            if action=="project" {
                request["project"] = json!(project.ok_or("请选择项目。")?);
            }
        }
        _ => return Err("未知操作。".into()),
    }
    let approved = storage.run(request.clone())?;
    let (detail, button) = if action=="project" {
        let item = &approved["project"];
        let note = if item["missing"]==true {
            "将恢复该项目的账户和权限，并使用共享端口。"
        } else {
            "保留当前端口、账户和权限。"
        };
        (format!("仅恢复「{}」到 {}，包括 {} 个页面及 {} 个发布版本。项目编号末六位 {}。\n{note}其他项目保持不变。",
            item["name"].as_str().unwrap_or_default().replace(['\0','\r','\n'], " "),
            approved["backup"]["time"].as_str().unwrap_or_default(), item["pages"], item["versions"],
            item["id"].as_str().and_then(|s|s.get(18..)).ok_or("项目编号无效")?), "仅恢复此项目并重启")
    } else if action=="restore" {
        let backup = &approved["backup"];
        (format!("将本机全部项目、账户和附件恢复到 {}（{} 个项目）。后续改动将由恢复前快照保留。外部 PostgreSQL 数据不变。",
            backup["time"].as_str().unwrap_or_default(), backup["projects"]), "恢复并重启")
    } else {
        (format!("将本机全部项目迁移到下方位置，原目录会保留并标注「迁移前」。\n{}",
            approved["target"].as_str().ok_or("未找到目标目录。")?), "迁移并重启")
    };
    let message = format!("{detail}\n\n请确认所有窗口已保存。程序会停止后台、自动备份并重启。");
    if confirm(&message, button) {
        let mut pending = storage.pending.lock().unwrap();
        if pending.is_some() {
            return Err("正在重启。".into());
        }
        *pending = Some(json!({"action":"apply","approved":approved,"request":request}));
        drop(pending);
        drop(_guard);
        window.app_handle().request_restart();
        return Ok(json!({"restarting":true}));
    }
    Ok(Value::Null)
}

#[cfg(target_os = "macos")]
fn choose_folder() -> Option<String> {
    use std::ffi::{c_char, CStr};
    extern "C" {
        fn chooseDataFolder() -> *mut c_char;
        fn free(ptr: *mut std::ffi::c_void);
    }
    unsafe {
        let path = chooseDataFolder();
        if path.is_null() {
            return None;
        }
        let result = CStr::from_ptr(path).to_str().ok().map(str::to_owned);
        free(path.cast());
        result
    }
}

#[cfg(target_os = "macos")]
fn confirm(message: &str, action: &str) -> bool {
    use std::ffi::{c_char, CString};
    extern "C" {
        fn confirmDataChange(message: *const c_char, action: *const c_char) -> i32;
    }
    let text = CString::new(message).unwrap();
    let button = CString::new(action).unwrap();
    unsafe { confirmDataChange(text.as_ptr(), button.as_ptr()) != 0 }
}

#[cfg(windows)]
fn choose_folder() -> Option<String> {
    #[repr(C)]
    struct BrowseInfo {
        owner: isize, root: isize, display: *mut u16, title: *const u16,
        flags: u32, callback: isize, data: isize, image: i32,
    }
    #[link(name = "shell32")]
    extern "system" {
        fn SHBrowseForFolderW(info: *mut BrowseInfo) -> isize;
        fn SHGetPathFromIDListW(item: isize, path: *mut u16) -> i32;
    }
    #[link(name = "ole32")]
    extern "system" { fn CoTaskMemFree(ptr: isize); }
    let title: Vec<_> = "请选择本地磁盘，将在该文件夹内新建「CanvasDesk 项目数据」".encode_utf16().chain([0]).collect();
    let mut display = [0u16; 260];
    let mut path = [0u16; 260];
    let mut info = BrowseInfo { owner:0, root:0, display:display.as_mut_ptr(), title:title.as_ptr(),
        flags:0x51, callback:0, data:0, image:0 };
    unsafe {
        let item = SHBrowseForFolderW(&mut info);
        if item == 0 { return None; }
        let ok = SHGetPathFromIDListW(item, path.as_mut_ptr());
        CoTaskMemFree(item);
        if ok == 0 { return None; }
    }
    String::from_utf16(&path[..path.iter().position(|&c| c==0)?]).ok()
}

#[cfg(windows)]
fn confirm(message: &str, action: &str) -> bool {
    #[link(name = "user32")]
    extern "system" {
        fn MessageBoxW(hwnd: isize, text: *const u16, title: *const u16, flags: u32) -> i32;
    }
    let text: Vec<_> = message.encode_utf16().chain([0]).collect();
    let title: Vec<_> = format!("CanvasDesk · {action}").encode_utf16().chain([0]).collect();
    unsafe { MessageBoxW(0, text.as_ptr(), title.as_ptr(), 0x134) == 6 }
}

fn main() {
    #[cfg(target_os = "macos")]
    {
        println!("cargo:rerun-if-changed=dialogs.m");
        cc::Build::new()
            .file("dialogs.m")
            .flag("-fobjc-arc")
            .compile("dialogs");
    }
    tauri_build::build()
}

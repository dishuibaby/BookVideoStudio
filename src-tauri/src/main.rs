#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::io::{Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::thread;
use std::time::{Duration, Instant};

use tauri::Manager;

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

const BACKEND_ADDR: &str = "127.0.0.1:8765";
const DEFAULT_WINDOWS_PYTHON: &str =
    r"C:\Users\m1368\AppData\Local\Programs\Python\Python313\python.exe";

struct BackendProcess(Mutex<Option<Child>>);

impl BackendProcess {
    fn terminate(&self) {
        if let Ok(mut guard) = self.0.lock() {
            if let Some(mut child) = guard.take() {
                let _ = child.kill();
                let _ = child.wait();
            }
        }
    }
}

impl Drop for BackendProcess {
    fn drop(&mut self) {
        self.terminate();
    }
}

fn is_backend_healthy() -> bool {
    let Ok(addr) = BACKEND_ADDR.parse::<SocketAddr>() else {
        return false;
    };

    let Ok(mut stream) = TcpStream::connect_timeout(&addr, Duration::from_millis(350)) else {
        return false;
    };

    let _ = stream.set_read_timeout(Some(Duration::from_millis(500)));
    let _ = stream.set_write_timeout(Some(Duration::from_millis(500)));

    let req = b"GET /api/health HTTP/1.1\r\nHost: 127.0.0.1:8765\r\nConnection: close\r\n\r\n";
    if stream.write_all(req).is_err() {
        return false;
    }

    let mut buf = [0u8; 128];
    match stream.read(&mut buf) {
        Ok(n) if n > 0 => {
            let head = String::from_utf8_lossy(&buf[..n]);
            head.starts_with("HTTP/1.1 200") || head.starts_with("HTTP/1.0 200")
        }
        _ => false,
    }
}

fn resolve_python_exe() -> String {
    if let Ok(custom) = std::env::var("BINGVBOX_PYTHON") {
        if !custom.trim().is_empty() && PathBuf::from(&custom).exists() {
            return custom;
        }
    }

    #[cfg(windows)]
    {
        if PathBuf::from(DEFAULT_WINDOWS_PYTHON).exists() {
            return DEFAULT_WINDOWS_PYTHON.to_string();
        }
        "python".to_string()
    }

    #[cfg(not(windows))]
    {
        "python3".to_string()
    }
}

fn resolve_backend_script() -> Option<(PathBuf, PathBuf)> {
    let mut candidate_roots: Vec<PathBuf> = Vec::new();

    if let Ok(cwd) = std::env::current_dir() {
        candidate_roots.push(cwd.clone());
        if let Some(parent) = cwd.parent() {
            candidate_roots.push(parent.to_path_buf());
        }
    }

    if let Ok(exe) = std::env::current_exe() {
        for ancestor in exe.ancestors().skip(1).take(4) {
            candidate_roots.push(ancestor.to_path_buf());
        }
    }

    for root in candidate_roots {
        let script = root.join("backend").join("start_backend.py");
        if script.exists() {
            return Some((root, script));
        }
    }

    None
}

fn spawn_backend_if_needed() -> Option<Child> {
    if is_backend_healthy() {
        return None;
    }

    let (project_root, script_path) = resolve_backend_script()?;
    let python_exe = resolve_python_exe();

    let mut cmd = Command::new(&python_exe);
    cmd.arg(&script_path)
        .current_dir(&project_root)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());

    #[cfg(windows)]
    {
        cmd.creation_flags(CREATE_NO_WINDOW);
    }

    let child = cmd.spawn().ok()?;

    // Wait briefly for FastAPI to start listening on /api/health
    let deadline = Instant::now() + Duration::from_secs(12);
    while Instant::now() < deadline {
        if is_backend_healthy() {
            break;
        }
        thread::sleep(Duration::from_millis(200));
    }

    Some(child)
}

#[tauri::command]
fn restart_app(app_handle: tauri::AppHandle) -> Result<(), String> {
    let exe_path = std::env::current_exe().map_err(|e| format!("获取应用路径失败: {e}"))?;
    let exe_str = exe_path.to_string_lossy().to_string();

    let state = app_handle.state::<BackendProcess>();
    state.terminate();

    #[cfg(windows)]
    {
        let escaped = exe_str.replace('\'', "''");
        let ps_script = format!(
            "Start-Sleep -Milliseconds 900; Start-Process -FilePath '{escaped}'"
        );
        let mut cmd = Command::new("powershell");
        cmd.args(["-NoProfile", "-WindowStyle", "Hidden", "-Command", &ps_script])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .creation_flags(CREATE_NO_WINDOW);
        cmd.spawn().map_err(|e| format!("重新启动应用失败: {e}"))?;
    }

    #[cfg(not(windows))]
    {
        Command::new("sh")
            .args([
                "-c",
                "sleep 1; \"$1\" >/dev/null 2>&1 &",
                "sh",
                &exe_str,
            ])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|e| format!("重新启动应用失败: {e}"))?;
    }

    app_handle.exit(0);
    Ok(())
}

fn main() {
    let app = tauri::Builder::default()
        .manage(BackendProcess(Mutex::new(None)))
        .invoke_handler(tauri::generate_handler![restart_app])
        .setup(|app| {
            if let Some(window) = app.get_webview_window("main") {
                if let Ok(Some(monitor)) = window.primary_monitor() {
                    let area = monitor.work_area();
                    let scale = monitor.scale_factor();
                    let min_w = area.size.width.min((960.0 * scale).round() as u32);
                    let min_h = area.size.height.min((620.0 * scale).round() as u32);
                    let width = area.size.width.min((1890.0 * scale).round() as u32).max(min_w);
                    let height = area.size.height.min((1392.0 * scale).round() as u32).max(min_h);
                    window.set_min_size(Some(tauri::PhysicalSize::new(min_w, min_h)))?;
                    window.set_size(tauri::PhysicalSize::new(width, height))?;
                    window.set_position(tauri::PhysicalPosition::new(
                        area.position.x + ((area.size.width.saturating_sub(width)) / 2) as i32,
                        area.position.y + ((area.size.height.saturating_sub(height)) / 2) as i32,
                    ))?;
                }
                window.show()?;
            }
            if let Some(child) = spawn_backend_if_needed() {
                let state = app.state::<BackendProcess>();
                if let Ok(mut guard) = state.0.lock() {
                    *guard = Some(child);
                }
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building BingVBox Studio");

    app.run(|app_handle, event| {
        if let tauri::RunEvent::Exit = event {
            let state = app_handle.state::<BackendProcess>();
            state.terminate();
        }
    });
}

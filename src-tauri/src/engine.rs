//! Runs the Python engine: the same `sleeper` CLI as the repo, bundled under
//! Resources/engine. Every command is called with `--json`; its stdout is the result and
//! each stderr line is forwarded to the window as an `engine-progress` event.

use serde::Serialize;
use serde_json::Value;
use std::io::{BufRead, BufReader, Read};
use std::path::PathBuf;
use std::process::{Command, Stdio};
use tauri::{AppHandle, Emitter, Manager};

/// Apps opened from the Dock get a bare PATH, so look in the usual places.
const PYTHONS: &[&str] = &[
    "/opt/homebrew/bin/python3",
    "/usr/local/bin/python3",
    "/usr/bin/python3",
];

#[derive(Clone, Serialize)]
struct Progress {
    tag: String,
    line: String,
}

#[derive(Serialize)]
pub struct Info {
    python: Option<String>,
    engine: Option<String>,
    home: String,
}

fn python() -> Result<PathBuf, String> {
    if let Ok(p) = std::env::var("SLEEPER_PYTHON") {
        return Ok(PathBuf::from(p));
    }
    PYTHONS
        .iter()
        .map(PathBuf::from)
        .find(|p| p.exists())
        .ok_or_else(|| "python3 not found in /opt/homebrew/bin, /usr/local/bin or /usr/bin".into())
}

fn engine_script(app: &AppHandle) -> Result<PathBuf, String> {
    if let Ok(dir) = app.path().resource_dir() {
        let bundled = dir.join("engine").join("sleeper");
        if bundled.exists() {
            return Ok(bundled);
        }
    }
    // `tauri dev`: run the engine straight from the repo.
    let repo = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("sleeper");
    if repo.exists() {
        return Ok(repo);
    }
    Err("the bundled engine is missing".into())
}

/// Same rule as the engine's paths.default_home() on macOS.
fn home() -> PathBuf {
    if let Ok(h) = std::env::var("SLEEPER_HOME") {
        return PathBuf::from(h);
    }
    let user = std::env::var("HOME").unwrap_or_default();
    PathBuf::from(user).join("Library/Application Support/sleeper-league")
}

#[tauri::command]
pub async fn engine(app: AppHandle, args: Vec<String>, tag: Option<String>) -> Result<Value, String> {
    let tag = tag.unwrap_or_default();
    tauri::async_runtime::spawn_blocking(move || run(&app, &args, &tag))
        .await
        .map_err(|e| e.to_string())?
}

fn run(app: &AppHandle, args: &[String], tag: &str) -> Result<Value, String> {
    let py = python()?;
    let script = engine_script(app)?;
    // -I: ignore PYTHON* variables and user site-packages. -B: write no bytecode into the bundle.
    let mut child = Command::new(&py)
        .arg("-I")
        .arg("-B")
        .arg(&script)
        .args(args)
        .arg("--json")
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("could not start {}: {e}", py.display()))?;

    let stderr = child.stderr.take().ok_or("no stderr")?;
    let events = app.clone();
    let event_tag = tag.to_string();
    let reader = std::thread::spawn(move || {
        let mut lines = Vec::new();
        for line in BufReader::new(stderr).lines().map_while(Result::ok) {
            let _ = events.emit("engine-progress", Progress { tag: event_tag.clone(), line: line.clone() });
            lines.push(line);
        }
        lines
    });

    let mut out = String::new();
    child
        .stdout
        .take()
        .ok_or("no stdout")?
        .read_to_string(&mut out)
        .map_err(|e| e.to_string())?;
    let status = child.wait().map_err(|e| e.to_string())?;
    let lines = reader.join().unwrap_or_default();
    if !status.success() {
        let tail: Vec<String> = lines.iter().rev().take(6).rev().cloned().collect();
        return Err(if tail.is_empty() { format!("engine exited with {status}") } else { tail.join("\n") });
    }
    serde_json::from_str(out.trim()).map_err(|e| format!("unreadable engine output: {e}"))
}

/// The last dashboard the engine wrote, so the window has data before the first refresh.
#[tauri::command]
pub fn read_dashboard() -> Result<Option<Value>, String> {
    let path = home().join("dashboard.json");
    if !path.exists() {
        return Ok(None);
    }
    let text = std::fs::read_to_string(&path).map_err(|e| e.to_string())?;
    serde_json::from_str(&text).map(Some).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn engine_info(app: AppHandle) -> Info {
    Info {
        python: python().ok().map(|p| p.display().to_string()),
        engine: engine_script(&app).ok().map(|p| p.display().to_string()),
        home: home().display().to_string(),
    }
}

#[tauri::command]
pub fn open_home() -> Result<(), String> {
    Command::new("open").arg(home()).spawn().map(|_| ()).map_err(|e| e.to_string())
}

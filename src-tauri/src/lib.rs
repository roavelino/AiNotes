use std::process::Command;
use std::path::PathBuf;
use std::sync::OnceLock;

// ─── Path resolution ──────────────────────────────────────────────────────────

/// Compile-time project root (E:\Pessoal\AiNotes). Used in debug builds only.
fn dev_project_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .unwrap_or(&PathBuf::from("."))
        .to_path_buf()
}

/// Global data directory, resolved once at startup.
static DATA_DIR: OnceLock<PathBuf> = OnceLock::new();

/// Path to ainotes_cli sidecar (release) or sentinel for "use python" (debug).
static CLI_PATH: OnceLock<PathBuf> = OnceLock::new();

/// Called from `run()` to initialise paths using the Tauri AppHandle.
fn init_paths(_app: &tauri::AppHandle) {
    // Data directory: AppData\Roaming\ainotes in release, project/data in debug
    let data_dir = {
        #[cfg(debug_assertions)]
        { dev_project_root().join("data") }
        #[cfg(not(debug_assertions))]
        {
            use tauri::Manager;
            _app.path().app_data_dir()
                .map(|d| d.join("data"))
                .unwrap_or_else(|_| PathBuf::from("data"))
        }
    };
    DATA_DIR.get_or_init(|| data_dir);

    // CLI binary: "python" sentinel in debug, real exe path in release
    let cli = {
        #[cfg(debug_assertions)]
        { PathBuf::from("__python__") }  // sentinel: use python -m ainotes.cli
        #[cfg(not(debug_assertions))]
        {
            // The sidecar exe is placed next to the main executable by Tauri's bundler
            std::env::current_exe()
                .ok()
                .and_then(|p| p.parent().map(|d| d.join("ainotes_cli.exe")))
                .unwrap_or_else(|| PathBuf::from("ainotes_cli.exe"))
        }
    };
    CLI_PATH.get_or_init(|| cli);
}

fn data_dir() -> PathBuf {
    DATA_DIR.get().cloned().unwrap_or_else(|| dev_project_root().join("data"))
}

fn is_dev() -> bool {
    CLI_PATH.get().map(|p| p == &PathBuf::from("__python__")).unwrap_or(true)
}

// ─── Command builders ─────────────────────────────────────────────────────────

fn build_cmd(args: &[&str]) -> Command {
    let data = data_dir();
    if is_dev() {
        let root = dev_project_root();
        let python_dir = root.join("python");
        let mut cmd = Command::new("python");
        cmd.args(&["-m", "ainotes.cli"])
            .args(args)
            .current_dir(&root)
            .env("AINOTES_DATA_DIR", data.to_str().unwrap_or("data"))
            .env("PYTHONPATH", python_dir.to_str().unwrap_or("python"));
        cmd
    } else {
        let bin = CLI_PATH.get().cloned().unwrap_or_else(|| PathBuf::from("ainotes_cli.exe"));
        let mut cmd = Command::new(&bin);
        cmd.args(args)
            .env("AINOTES_DATA_DIR", data.to_str().unwrap_or("data"));
        cmd
    }
}

/// Run a Python CLI command synchronously and return the last JSON line.
fn run_python_cli(args: &[&str]) -> Result<String, String> {
    let output = build_cmd(args)
        .output()
        .map_err(|e| format!("Failed to run CLI: {}", e))?;

    let stdout = String::from_utf8_lossy(&output.stdout).to_string();
    let stderr = String::from_utf8_lossy(&output.stderr).to_string();

    if !output.status.success() && stdout.trim().is_empty() {
        return Err(format!("CLI error: {}", stderr));
    }

    let last_line = stdout
        .lines()
        .filter(|l| !l.trim().is_empty())
        .last()
        .unwrap_or("{}")
        .to_string();

    Ok(last_line)
}

/// Spawn a CLI command detached (fire-and-forget).
fn spawn_python_detached(args: &[&str]) -> Result<(), String> {
    let data = data_dir();

    let spawn_cmd = |mut cmd: Command| -> Result<(), String> {
        #[cfg(target_os = "windows")]
        {
            use std::os::windows::process::CommandExt;
            const DETACHED_PROCESS: u32 = 0x00000008;
            const CREATE_NEW_PROCESS_GROUP: u32 = 0x00000200;
            cmd.creation_flags(DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP)
                .spawn()
                .map_err(|e| format!("Failed to spawn: {}", e))?;
        }
        #[cfg(not(target_os = "windows"))]
        {
            cmd.spawn().map_err(|e| format!("Failed to spawn: {}", e))?;
        }
        Ok(())
    };

    if is_dev() {
        let root = dev_project_root();
        let python_dir = root.join("python");
        let mut cmd = Command::new("python");
        cmd.args(&["-m", "ainotes.cli"])
            .args(args)
            .current_dir(&root)
            .env("AINOTES_DATA_DIR", data.to_str().unwrap_or("data"))
            .env("PYTHONPATH", python_dir.to_str().unwrap_or("python"));
        spawn_cmd(cmd)
    } else {
        let bin = CLI_PATH.get().cloned().unwrap_or_else(|| PathBuf::from("ainotes_cli.exe"));
        let mut cmd = Command::new(&bin);
        cmd.args(args)
            .env("AINOTES_DATA_DIR", data.to_str().unwrap_or("data"));
        spawn_cmd(cmd)
    }
}

// ─── Meeting commands ─────────────────────────────────────────────────────────

#[tauri::command]
fn create_meeting(title: String) -> Result<String, String> {
    run_python_cli(&["meeting", "create", "--title", &title])
}

#[tauri::command]
fn list_meetings() -> Result<String, String> {
    run_python_cli(&["meeting", "list"])
}

#[tauri::command]
fn delete_meeting(meeting_id: i64) -> Result<String, String> {
    let id_str = meeting_id.to_string();
    run_python_cli(&["meeting", "delete", "--id", &id_str])
}

#[tauri::command]
fn search_meetings(query: String) -> Result<String, String> {
    run_python_cli(&["meeting", "search", "--query", &query])
}

// ─── Recording commands ───────────────────────────────────────────────────────

#[tauri::command]
fn start_recording(meeting_id: i64) -> Result<String, String> {
    let id_str = meeting_id.to_string();
    spawn_python_detached(&["record", "start", "--meeting-id", &id_str])?;
    // Allow time for the lock file to appear
    std::thread::sleep(std::time::Duration::from_millis(800));
    Ok(format!(
        r#"{{"success": true, "status": "recording", "meeting_id": {}}}"#,
        meeting_id
    ))
}

#[tauri::command]
fn stop_recording() -> Result<String, String> {
    run_python_cli(&["record", "stop"])
}

#[tauri::command]
fn list_recordings(meeting_id: i64) -> Result<String, String> {
    let id_str = meeting_id.to_string();
    run_python_cli(&["recording", "list", "--meeting-id", &id_str])
}

#[tauri::command]
fn delete_recording(recording_id: i64, delete_file: bool) -> Result<String, String> {
    let id_str = recording_id.to_string();
    if delete_file {
        run_python_cli(&["recording", "delete", "--id", &id_str, "--delete-file"])
    } else {
        run_python_cli(&["recording", "delete", "--id", &id_str])
    }
}

// ─── Transcription commands ───────────────────────────────────────────────────

/// Non-blocking: creates the DB entry then spawns the worker detached.
/// Returns immediately with the transcription_id for UI polling.
#[tauri::command]
fn start_transcription(meeting_id: i64, model: String) -> Result<String, String> {
    let id_str = meeting_id.to_string();

    // Step 1: create entry synchronously (fast, just a DB write)
    let init_json = run_python_cli(&["transcribe", "init", "--meeting-id", &id_str, "--model", &model])?;

    // Parse the transcription_id from the response
    let parsed: serde_json::Value = serde_json::from_str(&init_json)
        .map_err(|e| format!("JSON parse error: {}", e))?;

    if let Some(err) = parsed.get("error") {
        return Err(err.as_str().unwrap_or("unknown error").to_string());
    }

    let t_id = parsed["transcription_id"]
        .as_i64()
        .ok_or_else(|| "transcription_id missing from init response".to_string())?
        .to_string();

    // Step 2: fire-and-forget the worker
    spawn_python_detached(&["transcribe", "exec", "--transcription-id", &t_id])?;

    Ok(init_json)
}

/// Poll a single transcription's current status (fast DB read).
#[tauri::command]
fn get_transcription_status(transcription_id: i64) -> Result<String, String> {
    let id_str = transcription_id.to_string();
    run_python_cli(&["transcription", "get", "--id", &id_str])
}

#[tauri::command]
fn list_transcriptions(meeting_id: i64) -> Result<String, String> {
    let id_str = meeting_id.to_string();
    run_python_cli(&["transcription", "list", "--meeting-id", &id_str])
}

#[tauri::command]
fn delete_transcription(transcription_id: i64) -> Result<String, String> {
    let id_str = transcription_id.to_string();
    run_python_cli(&["transcription", "delete", "--id", &id_str])
}

#[tauri::command]
fn update_transcription_content(transcription_id: i64, content: String) -> Result<String, String> {
    let id_str = transcription_id.to_string();
    run_python_cli(&["transcription", "update-content", "--id", &id_str, "--content", &content])
}

// ─── System / call detection ─────────────────────────────────────────────────

#[tauri::command]
fn detect_call() -> Result<String, String> {
    run_python_cli(&["system", "detect-call"])
}

#[tauri::command]
fn get_diarize_status() -> Result<String, String> {
    run_python_cli(&["system", "diarize-status"])
}

// ─── Tauri app entry ──────────────────────────────────────────────────────────

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_opener::init())
        .setup(|app| {
            init_paths(app.handle());
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            create_meeting,
            list_meetings,
            delete_meeting,
            search_meetings,
            start_recording,
            stop_recording,
            list_recordings,
            delete_recording,
            start_transcription,
            get_transcription_status,
            list_transcriptions,
            delete_transcription,
            update_transcription_content,
            detect_call,
            get_diarize_status,
        ])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}

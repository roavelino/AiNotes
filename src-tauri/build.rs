use std::fs;
use std::path::PathBuf;

/// Ensure a sidecar placeholder exists so `tauri dev` can compile fresh clones.
///
/// The real binary is produced by `build_app.bat` (PyInstaller). During
/// development we only need the file to exist — the Rust code uses the system
/// Python interpreter via `spawn_python_detached`, not the sidecar. So any
/// non-empty file is fine as a placeholder.
fn ensure_sidecar_placeholder() {
    // Candidate target triples we might see. Tauri chooses one based on the
    // active rustup target, so create both to be safe.
    let triples = [
        "x86_64-pc-windows-msvc",
        "x86_64-pc-windows-gnu",
    ];

    let manifest_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    let binaries_dir = manifest_dir.join("binaries");
    let _ = fs::create_dir_all(&binaries_dir);

    for triple in triples {
        let path = binaries_dir.join(format!("ainotes_cli-{}.exe", triple));
        if !path.exists() {
            // Copy cmd.exe as a benign placeholder (~300 KB, runs if accidentally invoked).
            let src = PathBuf::from(r"C:\Windows\System32\cmd.exe");
            if src.exists() {
                let _ = fs::copy(&src, &path);
            } else {
                // Fallback: write a dummy byte so the path exists.
                let _ = fs::write(&path, b"placeholder");
            }
        }
    }
}

fn main() {
    #[cfg(target_os = "windows")]
    ensure_sidecar_placeholder();

    tauri_build::build()
}

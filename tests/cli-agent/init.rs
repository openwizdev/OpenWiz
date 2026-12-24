use super::*;

fn openwiz() -> PathBuf {
    static BUILT: OnceLock<PathBuf> = OnceLock::new();
    BUILT
        .get_or_init(|| {
            let built = Command::new(env!("CARGO"))
                .args(["build", "-p", "openwiz-cli", "--bin", "openwiz", "--locked"])
                .current_dir(ROOT)
                .output()
                .unwrap();
            assert!(
                built.status.success(),
                "{}",
                String::from_utf8_lossy(&built.stderr)
            );
            Path::new(env!("CARGO_TARGET_TMPDIR"))
                .parent()
                .unwrap()
                .join("debug/openwiz")
        })
        .clone()
}

struct Installed {
    root: PathBuf,
}

impl Installed {
    fn new(name: &str, with_runtime: bool) -> Self {
        let root = std::env::temp_dir().join(format!("openwiz-init-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        dirs::private_dir_all(root.join("bin")).unwrap();
        place::place(&openwiz(), &root.join("openwiz"));
        if with_runtime {
            dirs::private_dir_all(root.join("runtime/setup")).unwrap();
            for file in ["init.py", "store.py"] {
                fs::copy(
                    Path::new(ROOT).join("tools/install/setup").join(file),
                    root.join("runtime/setup").join(file),
                )
                .unwrap();
            }
        }
        place::place(
            &Path::new(ROOT).join("tools/install/tests/init/fake_gh.py"),
            &root.join("bin/gh"),
        );
        let world = serde_json::json!({"user":{"login":"synthetic-owner","type":"User"},"faults":[],"log":[],
            "repos":{"synthetic-owner/synthetic-app":{"full_name":"synthetic-owner/synthetic-app","private":true,
            "visibility":"private","default_branch":"main","permissions":{"push":true},
            "owner":{"login":"synthetic-owner","type":"User"},"description":null,"homepage":null,
            "labels":[],"pulls":[],"branches":{"main":{}}}}});
        fs::write(root.join("world.json"), world.to_string()).unwrap();
        Installed { root }
    }

    fn run(&self, args: &[&str]) -> Output {
        self.run_with_env(args, &[])
    }

    fn run_with_env(&self, args: &[&str], extra: &[(&str, &Path)]) -> Output {
        let mut command = Command::new(self.root.join("openwiz"));
        command
            .args(args)
            .env_clear()
            .env(
                "PATH",
                format!("{}:/usr/bin:/bin", self.root.join("bin").display()),
            )
            .env("HOME", self.root.join("home"))
            .env("OPENWIZ_STATE_DIR", self.root.join("state"))
            .env("FAKE_GH_WORLD", self.root.join("world.json"))
            .stdin(Stdio::null());
        for (key, value) in extra {
            command.env(key, value);
        }
        command.output().unwrap()
    }

    fn writes(&self) -> usize {
        let world: Value =
            serde_json::from_slice(&fs::read(self.root.join("world.json")).unwrap()).unwrap();
        world["log"]
            .as_array()
            .unwrap()
            .iter()
            .filter(|c| c[0] != "GET")
            .count()
    }
}

impl Drop for Installed {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.root);
    }
}

#[test]
fn installed_init_previews_and_applies_through_the_packaged_runtime() {
    let installed = Installed::new("apply", true);
    let preview = installed.run(&["init", "--repository", "synthetic-owner/synthetic-app"]);
    assert_eq!(
        preview.status.code(),
        Some(0),
        "{}",
        String::from_utf8_lossy(&preview.stderr)
    );
    let text = String::from_utf8(preview.stdout).unwrap();
    assert!(text.starts_with(
        "Brain: in-repository synthetic-owner/synthetic-app in .openwiz/brain; change it with the brain_location setting.\n"
    ));
    let id = text
        .lines()
        .find_map(|l| l.strip_prefix("Operation: "))
        .unwrap()
        .to_owned();
    let next = format!(
        "Apply it: openwiz init --yes --operation {id} --repository synthetic-owner/synthetic-app"
    );
    assert!(text.lines().any(|l| l == next), "{text}");
    assert_eq!(installed.writes(), 0);
    let mut apply: Vec<&str> = next["Apply it: openwiz ".len()..].split(' ').collect();
    apply.push("--json");
    let applied = installed.run(&apply);
    assert_eq!(applied.status.code(), Some(0));
    let report: Value = serde_json::from_slice(&applied.stdout).unwrap();
    assert_eq!(report["kind"], "init_result");
    assert_eq!(report["outcome"], "applied");
    assert_eq!(report["operation_id"], id.as_str());
    assert_eq!(
        report["pull_requests"][0]["repository"],
        "synthetic-owner/synthetic-app"
    );
    assert!(installed.writes() > 0);
}

#[test]
fn installed_init_refuses_without_its_runtime_and_on_bad_arguments() {
    let bare = Installed::new("bare", false);
    let out = bare.run(&[
        "init",
        "--repository",
        "synthetic-owner/synthetic-app",
        "--json",
    ]);
    assert_eq!(out.status.code(), Some(1));
    let report: Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(report["schema"], "openwiz.cli-error.v1");
    assert_eq!(report["command"], "init");
    assert_eq!(report["error"]["kind"], "unavailable");
    assert!(!bare.root.join("state").exists());
    let installed = Installed::new("usage", true);
    for args in [
        vec!["init", "--yes"],
        vec!["init", "--operation", "0123456789abcdef0123456789abcdef"],
        vec!["init", "--json", "--json"],
        vec!["init", "--repository"],
        vec!["init", "--placement", "companion"],
    ] {
        let out = installed.run(&args);
        assert_eq!(out.status.code(), Some(2), "{args:?}");
        if args.contains(&"--json") {
            let report: Value = serde_json::from_slice(&out.stdout).unwrap();
            assert_eq!(report["error"]["kind"], "usage");
        } else {
            assert!(out.stdout.is_empty(), "{args:?}");
        }
    }
    assert!(!installed.root.join("state").exists());
    assert_eq!(installed.writes(), 0);
}

#[test]
fn init_help_is_source_free_and_listed_in_agent_discovery() {
    let bare = Installed::new("help", false);
    let out = bare.run(&["init", "--help", "--json"]);
    assert_eq!(out.status.code(), Some(0));
    let help: Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(help["schema"], "openwiz.cli-help.v1");
    assert!(
        help["text"]
            .as_str()
            .unwrap()
            .contains("no placement question")
    );
    let out = bare.run(&["help", "--agent"]);
    let catalogue: Value = serde_json::from_slice(&out.stdout).unwrap();
    let names: Vec<_> = catalogue["commands"]
        .as_array()
        .unwrap()
        .iter()
        .map(|c| c["name"].as_str().unwrap())
        .collect();
    assert!(names.contains(&"init") && names.contains(&"init.apply"));
    assert!(!bare.root.join("state").exists());
}

fn write_exec(path: &Path, body: &str) {
    fs::write(path, body).unwrap();
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(path, fs::Permissions::from_mode(0o700)).unwrap();
    }
}

fn fake_gh_with_auth_status(installed: &Installed, status_code: i32, leak: &str) {
    let api_gh = installed.root.join("bin/fake_gh_api.py");
    fs::rename(installed.root.join("bin/gh"), &api_gh).unwrap();
    let script = format!(
        "#!/usr/bin/python3 -I\nimport os, sys\nif sys.argv[1:2] == ['auth']:\n    if sys.argv[1:] != ['auth', 'status', '--hostname', 'github.com']:\n        sys.exit(99)\n    sys.stdout.write({leak:?} + '\\n')\n    sys.stderr.write({leak:?} + '\\n')\n    sys.exit({status_code})\nos.execv(sys.executable, [sys.executable, '-I', {api:?}, *sys.argv[1:]])\n",
        api = api_gh.display().to_string(),
    );
    write_exec(&installed.root.join("bin/gh"), &script);
}

fn fake_gh_never_signed_in(installed: &Installed) {
    write_exec(
        &installed.root.join("bin/gh"),
        "#!/usr/bin/python3 -I\nimport sys\nsys.stderr.write('syn-gh-login-help\\n')\nsys.exit(1 if sys.argv[1:2] == ['auth'] else 4)\n",
    );
}

#[test]
fn init_tells_a_gh_with_no_login_to_sign_in() {
    let installed = Installed::new("logins-gh-never-signed-in", true);
    fs::remove_file(installed.root.join("bin/gh")).unwrap();
    fake_gh_never_signed_in(&installed);
    let args = ["init", "--repository", "synthetic-owner/synthetic-app"];
    let out = installed.run(&args);
    assert_eq!(out.status.code(), Some(5));
    let text = String::from_utf8(out.stdout).unwrap();
    assert!(
        text.lines()
            .any(|l| l == "  gh: not signed in (run: gh auth login)"),
        "catches: init reporting gh: unknown when gh itself exits 4 for a missing login\n{text}"
    );
    assert!(!text.contains("syn-gh-login-help"), "{text}");
    let json = installed.run(&[args[0], args[1], args[2], "--json"]);
    assert_eq!(json.status.code(), Some(5));
    let report: Value = serde_json::from_slice(&json.stdout).unwrap();
    assert_eq!(
        report["repository"]["visibility"]["unknown"],
        "The GitHub CLI (gh) has no login for github.com."
    );
    assert_eq!(installed.writes(), 0);
}

fn fake_agent(installed: &Installed, name: &str, expected: &[&str], exit_code: i32, leak: &str) {
    let args_log = installed.root.join(format!("{name}.args"));
    let script = format!(
        "#!/usr/bin/python3 -I\nimport json, sys\nopen({log:?}, 'w').write(json.dumps(sys.argv[1:]))\nif sys.argv[1:] != {exp:?}:\n    sys.exit(99)\nsys.stdout.write({leak:?} + '\\n')\nsys.stderr.write({leak:?} + '\\n')\nsys.exit({exit_code})\n",
        log = args_log.display().to_string(),
        exp = expected,
    );
    write_exec(&installed.root.join("bin").join(name), &script);
}

#[test]
fn init_reports_signed_in_not_signed_in_and_unknown_logins_from_path_binaries() {
    let catches = "catches: openwiz init omitting Logins, misclassifying exit codes or timeouts, printing unknown as signed in, dropping fix commands, leaking probe output, or changing JSON output";
    let leak = "syn-secret-account-token-0123456789";
    let _ = openwiz();

    std::thread::scope(|scope| {
        let mixed = scope.spawn(|| {
            let installed = Installed::new("logins-mixed", true);
            fake_gh_with_auth_status(&installed, 0, leak);
            fake_agent(&installed, "claude", &["auth", "status"], 1, leak);
            fake_agent(&installed, "codex", &["login", "status"], 2, leak);

            let out = installed.run(&["init", "--repository", "synthetic-owner/synthetic-app"]);
            assert_eq!(
                out.status.code(),
                Some(0),
                "{}",
                String::from_utf8_lossy(&out.stderr)
            );
            let text = String::from_utf8(out.stdout).unwrap();
            let stderr = String::from_utf8_lossy(&out.stderr);
            assert!(!text.contains(leak) && !stderr.contains(leak), "{text}");
            assert!(text.lines().any(|l| l == "Logins:"), "{catches}\n{text}");
            assert!(text.lines().any(|l| l == "  gh: signed in"), "{text}");
            assert!(
                text.lines()
                    .any(|l| l == "  Claude Code: not signed in (run: claude auth login)"),
                "{text}"
            );
            let codex_line = text
                .lines()
                .find(|l| l.starts_with("  Codex: "))
                .unwrap_or_else(|| panic!("missing Codex login line:\n{text}"));
            assert_eq!(codex_line, "  Codex: unknown");
            assert!(!codex_line.contains("signed in"));

            let json_out = installed.run(&[
                "init",
                "--repository",
                "synthetic-owner/synthetic-app",
                "--json",
            ]);
            assert_eq!(json_out.status.code(), Some(0));
            let report: Value = serde_json::from_slice(&json_out.stdout).unwrap();
            assert_eq!(report["schema"], "openwiz.setup-onboard.v1");
            assert!(report.get("logins").is_none());
        });

        let fixes = scope.spawn(|| {
            let missing_gh_and_codex = Installed::new("logins-fixes", true);
            fake_gh_with_auth_status(&missing_gh_and_codex, 1, leak);
            fake_agent(
                &missing_gh_and_codex,
                "codex",
                &["login", "status"],
                1,
                leak,
            );
            let out = missing_gh_and_codex.run(&[
                "init",
                "--repository",
                "synthetic-owner/synthetic-app",
            ]);
            assert_eq!(out.status.code(), Some(0));
            let text = String::from_utf8(out.stdout).unwrap();
            let gh_line = text
                .lines()
                .find(|l| l.starts_with("  gh: "))
                .unwrap_or_else(|| panic!("missing gh login line:\n{text}"));
            assert_eq!(gh_line, "  gh: unknown", "{catches}\n{text}");
            assert!(!gh_line.contains("signed in"));
            assert!(
                text.lines()
                    .any(|l| l == "  Codex: not signed in (run: codex login)"),
                "{text}"
            );
            assert!(
                !text.contains("Claude Code:"),
                "absent agent should not be listed:\n{text}"
            );
        });

        let killed = scope.spawn(|| {
            let killed = Installed::new("logins-signal", true);
            fake_gh_with_auth_status(&killed, 0, leak);
            write_exec(
                &killed.root.join("bin/claude"),
                "#!/usr/bin/python3 -I\nimport os, signal\nos.kill(os.getpid(), signal.SIGTERM)\n",
            );
            let out = killed.run(&["init", "--repository", "synthetic-owner/synthetic-app"]);
            assert_eq!(out.status.code(), Some(0));
            let text = String::from_utf8(out.stdout).unwrap();
            let claude_line = text
                .lines()
                .find(|l| l.starts_with("  Claude Code: "))
                .unwrap_or_else(|| panic!("missing Claude Code line:\n{text}"));
            assert_eq!(claude_line, "  Claude Code: unknown");
            assert!(!claude_line.contains("signed in"));
        });

        let refused = Installed::new("logins-refused-timeout", true);
        fake_gh_with_auth_status(&refused, 1, leak);
        write_exec(
            &refused.root.join("bin/codex"),
            "#!/usr/bin/python3 -I\nimport time\ntime.sleep(30)\n",
        );
        let mut world: Value =
            serde_json::from_slice(&fs::read(refused.root.join("world.json")).unwrap()).unwrap();
        world["faults"] =
            serde_json::json!([{"method": "GET", "path": "repos/", "mode": 401, "times": 1}]);
        fs::write(refused.root.join("world.json"), world.to_string()).unwrap();
        let out = refused.run(&["init", "--repository", "synthetic-owner/synthetic-app"]);
        assert_eq!(out.status.code(), Some(5));
        let text = String::from_utf8(out.stdout).unwrap();
        assert!(
            text.lines()
                .any(|l| l == "  gh: not signed in (run: gh auth login)"),
            "{text}"
        );
        assert!(text.lines().any(|l| l == "  Codex: unknown"), "{text}");
        assert!(!text.contains(leak));

        mixed.join().unwrap();
        fixes.join().unwrap();
        killed.join().unwrap();
    });
}

const HOME_TOKEN_FIFO_CATCHES: &str = "catches: openwiz init opening or reading planted HOME token files instead of calling read-only status commands";
const HOME_TOKEN_OPENED_MSG: &str = "planted HOME token file was opened during openwiz init";
const FIFO_CLEANUP_TIMEOUT: std::time::Duration = std::time::Duration::from_secs(2);

#[cfg(all(
    unix,
    not(any(
        target_vendor = "apple",
        all(
            target_os = "linux",
            any(
                target_arch = "x86",
                target_arch = "x86_64",
                target_arch = "arm",
                target_arch = "aarch64",
                target_arch = "riscv64"
            )
        )
    ))
))]
compile_error!("O_NONBLOCK's value isn't recorded for this target (tests/cli-agent/init.rs)");

#[cfg(unix)]
fn open_nonblock_flag() -> i32 {
    if cfg!(target_vendor = "apple") {
        0x0004
    } else {
        0o4000
    }
}

struct HomeTokenFifoTrap {
    fifo_paths: Vec<PathBuf>,
    finished: std::sync::Arc<std::sync::atomic::AtomicBool>,
    stop: std::sync::Arc<(std::sync::Mutex<bool>, std::sync::Condvar)>,
    opened_paths: std::sync::Arc<std::sync::Mutex<Vec<PathBuf>>>,
    done_rx: std::sync::mpsc::Receiver<()>,
    watchers: Vec<std::thread::JoinHandle<()>>,
    cleanup_timeout: std::time::Duration,
    cleaned_up: bool,
}

impl HomeTokenFifoTrap {
    fn start(fifo_paths: &[PathBuf]) -> Self {
        Self::start_with_timeout(fifo_paths, FIFO_CLEANUP_TIMEOUT)
    }

    fn start_with_timeout(fifo_paths: &[PathBuf], cleanup_timeout: std::time::Duration) -> Self {
        use std::sync::{
            Arc, Barrier, Condvar, Mutex,
            atomic::{AtomicBool, Ordering},
            mpsc,
        };
        use std::time::Duration;

        let finished = Arc::new(AtomicBool::new(false));
        let stop = Arc::new((Mutex::new(false), Condvar::new()));
        let opened_paths = Arc::new(Mutex::new(Vec::new()));
        let ready = Arc::new(Barrier::new(fifo_paths.len() + 1));
        let (done_tx, done_rx) = mpsc::channel();
        let mut watchers = Vec::with_capacity(fifo_paths.len());

        for path in fifo_paths {
            let path = path.clone();
            let fin = Arc::clone(&finished);
            let stop_pair = Arc::clone(&stop);
            let opened = Arc::clone(&opened_paths);
            let ready_bar = Arc::clone(&ready);
            let tx = done_tx.clone();
            watchers.push(std::thread::spawn(move || {
                ready_bar.wait();
                loop {
                    if fin.load(Ordering::SeqCst) {
                        break;
                    }
                    match fs::OpenOptions::new().write(true).open(&path) {
                        Ok(writer) => {
                            if fin.load(Ordering::SeqCst) {
                                drop(writer);
                                break;
                            }
                            opened.lock().unwrap().push(path.clone());
                            drop(writer);
                            let (lock, cv) = &*stop_pair;
                            let guard = lock.lock().unwrap();
                            let _ =
                                cv.wait_timeout_while(guard, Duration::from_millis(10), |done| {
                                    !*done
                                });
                        }
                        Err(_) => break,
                    }
                }
                let _ = tx.send(());
            }));
        }
        ready.wait();

        Self {
            fifo_paths: fifo_paths.to_vec(),
            finished,
            stop,
            opened_paths,
            done_rx,
            watchers,
            cleanup_timeout,
            cleaned_up: false,
        }
    }

    fn shutdown(&mut self) -> Result<(), String> {
        use std::sync::{atomic::Ordering, mpsc};
        use std::time::Instant;

        if self.cleaned_up {
            return Ok(());
        }
        self.cleaned_up = true;
        self.finished.store(true, Ordering::SeqCst);
        {
            let (lock, cv) = &*self.stop;
            let mut done = lock.lock().unwrap_or_else(|e| e.into_inner());
            *done = true;
            cv.notify_all();
        }

        let mut cleanup_readers = Vec::with_capacity(self.fifo_paths.len());
        for path in &self.fifo_paths {
            #[cfg(unix)]
            {
                use std::os::unix::fs::OpenOptionsExt;
                if let Ok(reader) = fs::OpenOptions::new()
                    .read(true)
                    .custom_flags(open_nonblock_flag())
                    .open(path)
                {
                    cleanup_readers.push(reader);
                }
            }
        }

        let deadline = Instant::now() + self.cleanup_timeout;
        let mut remaining = self.watchers.len();
        while remaining > 0 {
            let Some(wait) = deadline.checked_duration_since(Instant::now()) else {
                drop(cleanup_readers);
                return Err(format!(
                    "credential FIFO watcher did not exit within {:?}",
                    self.cleanup_timeout
                ));
            };
            match self.done_rx.recv_timeout(wait) {
                Ok(()) => remaining -= 1,
                Err(mpsc::RecvTimeoutError::Timeout) => {
                    drop(cleanup_readers);
                    return Err(format!(
                        "credential FIFO watcher did not exit within {:?}",
                        self.cleanup_timeout
                    ));
                }
                Err(mpsc::RecvTimeoutError::Disconnected) => break,
            }
        }

        for watcher in self.watchers.drain(..) {
            watcher
                .join()
                .map_err(|_| "credential FIFO watcher panicked".to_owned())?;
        }
        drop(cleanup_readers);
        Ok(())
    }

    fn finish(mut self) -> Result<Vec<PathBuf>, String> {
        self.shutdown()?;
        let mut opened = self.opened_paths.lock().unwrap().clone();
        opened.sort();
        opened.dedup();
        Ok(opened)
    }
}

impl Drop for HomeTokenFifoTrap {
    fn drop(&mut self) {
        let _ = self.shutdown();
    }
}

fn home_token_fifo_paths(home: &Path) -> [PathBuf; 3] {
    [
        home.join(".config/gh/hosts.yml"),
        home.join(".claude/.credentials.json"),
        home.join(".codex/auth.json"),
    ]
}

fn plant_home_token_fifos(home: &Path, leak: &str) -> [PathBuf; 3] {
    let fifo_paths = home_token_fifo_paths(home);
    for p in &fifo_paths {
        fs::create_dir_all(p.parent().unwrap()).unwrap();
    }
    let mkfifo = Command::new("/usr/bin/python3")
        .arg("-I")
        .arg("-c")
        .arg("import os, sys\nfor p in sys.argv[1:]: os.mkfifo(p, 0o600)\n")
        .args(&fifo_paths)
        .status()
        .unwrap();
    assert!(mkfifo.success());
    fs::write(home.join(".netrc"), format!("password {leak}\n")).unwrap();
    fifo_paths
}

fn assert_home_token_fifos_unopened<T>(fifo_paths: &[PathBuf], action: impl FnOnce() -> T) -> T {
    let trap = HomeTokenFifoTrap::start(fifo_paths);
    let result = action();
    let opened = trap
        .finish()
        .unwrap_or_else(|err| panic!("{HOME_TOKEN_FIFO_CATCHES}: {err}"));
    assert!(
        opened.is_empty(),
        "{HOME_TOKEN_FIFO_CATCHES}: {HOME_TOKEN_OPENED_MSG}: {opened:?}"
    );
    result
}

fn run_init_with_home_token_fifo_trap(installed: &Installed, leak: &str) -> Output {
    let home = installed.root.join("home");
    let fifo_paths = plant_home_token_fifos(&home, leak);
    let out = assert_home_token_fifos_unopened(&fifo_paths, || {
        installed.run(&["init", "--repository", "synthetic-owner/synthetic-app"])
    });
    assert_eq!(
        out.status.code(),
        Some(0),
        "{}",
        String::from_utf8_lossy(&out.stderr)
    );
    out
}

#[test]
fn init_login_check_never_opens_planted_home_token_files() {
    let installed = Installed::new("logins-home-trap", true);
    let leak = "syn-planted-home-token-9876543210";
    fake_gh_with_auth_status(&installed, 0, "syn-gh-out");
    fake_agent(&installed, "claude", &["auth", "status"], 0, "syn-cl-out");
    fake_agent(&installed, "codex", &["login", "status"], 0, "syn-cx-out");

    let out = run_init_with_home_token_fifo_trap(&installed, leak);
    let text = String::from_utf8(out.stdout).unwrap();
    assert!(text.lines().any(|l| l == "  gh: signed in"), "{text}");
    assert!(
        text.lines().any(|l| l == "  Claude Code: signed in"),
        "{text}"
    );
    assert!(text.lines().any(|l| l == "  Codex: signed in"), "{text}");
    assert!(!text.contains(leak));
}

struct ScratchHome(PathBuf);

impl ScratchHome {
    fn new(name: &str) -> Self {
        let root =
            std::env::temp_dir().join(format!("openwiz-init-fifo-{name}-{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        dirs::private_dir_all(&root).unwrap();
        Self(root)
    }
}

impl Drop for ScratchHome {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

#[test]
fn init_credential_fifo_trap_fails_fast_when_planted_token_file_is_opened() {
    let catches = "catches: credential FIFO cleanup hanging indefinitely when a planted credential file is opened instead of failing fast on the credential-open assertion";
    use std::sync::mpsc;
    use std::time::Duration;

    let scratch = ScratchHome::new("planted-read");
    let leak = "syn-planted-home-token-read-probe";
    let netrc = scratch.0.join(".netrc");
    let fifo_paths = plant_home_token_fifos(&scratch.0, leak);

    let (tx, rx) = mpsc::channel();
    std::thread::spawn(move || {
        let outcome = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            assert_home_token_fifos_unopened(&fifo_paths, || {
                assert_eq!(fs::read_to_string(&fifo_paths[1]).unwrap(), "");
            });
        }));
        let netrc_after = fs::read_to_string(&netrc).ok();
        let _ = tx.send((outcome, netrc_after));
        drop(scratch);
    });

    let (outcome, netrc_after) = rx.recv_timeout(Duration::from_secs(5)).unwrap_or_else(|_| {
        panic!(
            "{catches}: credential FIFO trap hung past 5s without reaching the credential-open assertion"
        )
    });
    let payload = outcome.expect_err(&format!(
        "{catches}: planted read of .claude/.credentials.json was not caught"
    ));
    let message = payload
        .downcast_ref::<String>()
        .map(String::as_str)
        .or_else(|| payload.downcast_ref::<&str>().copied())
        .unwrap_or("");
    assert!(
        message.contains(HOME_TOKEN_OPENED_MSG) && message.contains(".credentials.json"),
        "{catches}: unexpected panic message: {message}"
    );
    assert_eq!(
        netrc_after.as_deref(),
        Some("password syn-planted-home-token-read-probe\n"),
        "{catches}: unrelated .netrc file was modified or lost"
    );
}

#[test]
fn init_credential_fifo_trap_catches_planted_read_from_openwiz_init() {
    let catches = "catches: credential FIFO trap failing to catch or hanging on a real openwiz init login probe that reads a planted credential file";
    use std::sync::mpsc;
    use std::time::Duration;

    let installed = Installed::new("logins-home-trap-init-read", true);
    let leak = "syn-planted-home-token-init-probe";
    let netrc = installed.root.join("home/.netrc");
    fake_gh_with_auth_status(&installed, 0, "syn-gh-out");
    fake_agent(&installed, "codex", &["login", "status"], 0, "syn-cx-out");
    write_exec(
        &installed.root.join("bin/claude"),
        "#!/bin/sh\ncat \"$HOME/.claude/.credentials.json\" >/dev/null\nexit 0\n",
    );

    let (tx, rx) = mpsc::channel();
    std::thread::spawn(move || {
        let outcome = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            let _ = run_init_with_home_token_fifo_trap(&installed, leak);
        }));
        let netrc_after = fs::read_to_string(&netrc).ok();
        let _ = tx.send((outcome, netrc_after));
    });

    let (outcome, netrc_after) = rx.recv_timeout(Duration::from_secs(30)).unwrap_or_else(|_| {
        panic!(
            "{catches}: end-to-end credential FIFO trap hung past 30s without reaching the credential-open assertion"
        )
    });
    let payload = outcome.expect_err(&format!(
        "{catches}: planted read of .claude/.credentials.json during openwiz init was not caught"
    ));
    let message = payload
        .downcast_ref::<String>()
        .map(String::as_str)
        .or_else(|| payload.downcast_ref::<&str>().copied())
        .unwrap_or("");
    assert!(
        message.contains(HOME_TOKEN_OPENED_MSG) && message.contains(".credentials.json"),
        "{catches}: unexpected panic message: {message}"
    );
    assert_eq!(
        netrc_after.as_deref(),
        Some("password syn-planted-home-token-init-probe\n"),
        "{catches}: unrelated .netrc file was modified or lost"
    );
}

#[test]
fn init_credential_fifo_trap_bounds_repeated_reads_empty_and_missing_paths() {
    let catches = "catches: credential FIFO trap hanging on repeated reads, empty watch lists, or missing FIFOs, or corrupting unrelated files on retry";
    use std::time::Duration;

    let scratch = ScratchHome::new("edges");
    let home = &scratch.0;
    let leak = "syn-planted-home-token-edges";

    let empty_trap = HomeTokenFifoTrap::start(&[]);
    assert_eq!(empty_trap.finish().unwrap(), Vec::<PathBuf>::new());

    let netrc = home.join(".netrc");
    let expected_netrc = format!("password {leak}\n");
    fs::write(&netrc, &expected_netrc).unwrap();

    let missing_path = home.join(".config/gh/missing-fifo.yml");
    let missing_trap =
        HomeTokenFifoTrap::start_with_timeout(&[missing_path], Duration::from_millis(500));
    assert_eq!(
        missing_trap.finish().unwrap(),
        Vec::<PathBuf>::new(),
        "{catches}"
    );
    assert_eq!(fs::read_to_string(&netrc).unwrap(), expected_netrc);

    let fifo_paths = plant_home_token_fifos(home, leak);
    let trap = HomeTokenFifoTrap::start(&fifo_paths);
    assert_eq!(fs::read_to_string(&fifo_paths[0]).unwrap(), "");
    assert_eq!(fs::read_to_string(&fifo_paths[0]).unwrap(), "");
    let opened = trap.finish().unwrap();
    assert_eq!(opened, vec![fifo_paths[0].clone()], "{catches}");
    assert_eq!(fs::read_to_string(&netrc).unwrap(), expected_netrc);
}

fn find_real_gh() -> Option<PathBuf> {
    let path = std::env::var_os("PATH")?;
    std::env::split_paths(&path).find_map(|dir| {
        let candidate = dir.join("gh");
        if candidate.is_file() {
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                if fs::metadata(&candidate)
                    .map(|m| m.permissions().mode() & 0o111 != 0)
                    .unwrap_or(false)
                {
                    return Some(candidate);
                }
            }
            #[cfg(not(unix))]
            {
                return Some(candidate);
            }
        }
        None
    })
}

#[test]
fn init_gh_probe_scopes_to_github_com_and_ignores_unrelated_hosts() {
    let catches = "catches: openwiz init probing unrelated GitHub Enterprise hosts in hosts.yml or dropping --hostname github.com";

    let multi = Installed::new("logins-multi-host", true);
    let multi_gh_cfg = multi.root.join("gh-config");
    fs::create_dir_all(&multi_gh_cfg).unwrap();
    fs::write(
        multi_gh_cfg.join("hosts.yml"),
        "github.com:\n  user: synthetic-owner\n  oauth_token: syn-github-placeholder\nenterprise.example.invalid:\n  user: synthetic-ent\n  oauth_token: syn-enterprise-placeholder\n",
    )
    .unwrap();
    let api_gh = multi.root.join("bin/fake_gh_api.py");
    fs::rename(multi.root.join("bin/gh"), &api_gh).unwrap();
    let args_log = multi.root.join("gh.args");
    let ent_probed = multi.root.join("ent.probed");
    let multi_script = format!(
        "#!/usr/bin/python3 -I\nimport json, os, sys\nif sys.argv[1:2] == ['auth']:\n    open({args_log:?}, 'w').write(json.dumps(sys.argv[1:]))\n    if sys.argv[1:] == ['auth', 'status']:\n        open({ent_probed:?}, 'w').write('enterprise.example.invalid')\n        sys.exit(1)\n    if sys.argv[1:] == ['auth', 'status', '--hostname', 'github.com']:\n        sys.exit(0)\n    sys.exit(99)\nos.execv(sys.executable, [sys.executable, '-I', {api:?}, *sys.argv[1:]])\n",
        args_log = args_log.display().to_string(),
        ent_probed = ent_probed.display().to_string(),
        api = api_gh.display().to_string(),
    );
    write_exec(&multi.root.join("bin/gh"), &multi_script);

    let out = multi.run_with_env(
        &["init", "--repository", "synthetic-owner/synthetic-app"],
        &[("GH_CONFIG_DIR", &multi_gh_cfg)],
    );
    assert_eq!(
        out.status.code(),
        Some(0),
        "{}",
        String::from_utf8_lossy(&out.stderr)
    );
    let recorded: Vec<String> = serde_json::from_slice(&fs::read(&args_log).unwrap()).unwrap();
    assert_eq!(
        recorded,
        vec!["auth", "status", "--hostname", "github.com"],
        "{catches}: unexpected gh auth argv"
    );
    assert!(
        !ent_probed.exists(),
        "{catches}: unrelated Enterprise host was probed"
    );
    let text = String::from_utf8(out.stdout).unwrap();
    assert!(
        text.lines().any(|l| l == "  gh: signed in"),
        "{catches}\n{text}"
    );
}

#[test]
fn init_gh_probe_avoids_unrelated_loopback_host_and_never_falsely_reports_not_signed_in() {
    let catches = "catches: openwiz init connecting to an unrelated configured Enterprise host or reporting gh: not signed in when init already read github.com";
    use std::net::TcpListener;
    use std::sync::{
        Arc,
        atomic::{AtomicBool, AtomicUsize, Ordering},
    };
    use std::time::Duration;

    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    listener.set_nonblocking(true).unwrap();
    let port = listener.local_addr().unwrap().port();
    let stop = Arc::new(AtomicBool::new(false));
    let hits = Arc::new(AtomicUsize::new(0));
    let stop_bg = Arc::clone(&stop);
    let hits_bg = Arc::clone(&hits);
    let server = std::thread::spawn(move || {
        while !stop_bg.load(Ordering::SeqCst) {
            match listener.accept() {
                Ok((stream, _)) => {
                    hits_bg.fetch_add(1, Ordering::SeqCst);
                    drop(stream);
                }
                Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => {
                    std::thread::sleep(Duration::from_millis(5));
                }
                Err(_) => break,
            }
        }
    });

    let loopback = Installed::new("logins-loopback-enterprise", true);
    let loopback_cfg = loopback.root.join("gh-config");
    fs::create_dir_all(&loopback_cfg).unwrap();
    let secret = "syn-enterprise-placeholder-token";
    fs::write(
        loopback_cfg.join("hosts.yml"),
        format!(
            "127.0.0.1:{port}:\n  user: synthetic-ent\n  oauth_token: {secret}\n  git_protocol: https\n"
        ),
    )
    .unwrap();
    let api_gh = loopback.root.join("bin/fake_gh_api.py");
    fs::rename(loopback.root.join("bin/gh"), &api_gh).unwrap();
    let wrapper = match find_real_gh() {
        Some(real_gh) => format!(
            "#!/usr/bin/python3 -I\nimport os, sys\nif sys.argv[1:2] == ['auth']:\n    os.execv({real:?}, [{real:?}, *sys.argv[1:]])\nos.execv(sys.executable, [sys.executable, '-I', {api:?}, *sys.argv[1:]])\n",
            real = real_gh.display().to_string(),
            api = api_gh.display().to_string(),
        ),
        None => format!(
            "#!/usr/bin/python3 -I\nimport os, socket, sys\nif sys.argv[1:2] == ['auth']:\n    if '--hostname' not in sys.argv[1:]:\n        try:\n            s = socket.create_connection(('127.0.0.1', {port}), timeout=1)\n            s.close()\n        except OSError:\n            pass\n    sys.exit(1)\nos.execv(sys.executable, [sys.executable, '-I', {api:?}, *sys.argv[1:]])\n",
            port = port,
            api = api_gh.display().to_string(),
        ),
    };
    write_exec(&loopback.root.join("bin/gh"), &wrapper);

    let out = loopback.run_with_env(
        &["init", "--repository", "synthetic-owner/synthetic-app"],
        &[("GH_CONFIG_DIR", &loopback_cfg)],
    );
    stop.store(true, Ordering::SeqCst);
    server.join().unwrap();

    assert_eq!(
        out.status.code(),
        Some(0),
        "{}",
        String::from_utf8_lossy(&out.stderr)
    );
    assert_eq!(
        hits.load(Ordering::SeqCst),
        0,
        "{catches}: gh auth probe connected to unrelated configured Enterprise host"
    );
    let text = String::from_utf8(out.stdout).unwrap();
    let stderr = String::from_utf8_lossy(&out.stderr);
    assert!(text.lines().any(|l| l == "Outcome: proposed"), "{text}");
    let gh_line = text
        .lines()
        .find(|l| l.starts_with("  gh: "))
        .unwrap_or_else(|| panic!("missing gh login line:\n{text}"));
    assert_eq!(gh_line, "  gh: unknown", "{catches}\n{text}");
    assert!(!gh_line.contains("signed in"));
    assert!(!text.contains(secret) && !stderr.contains(secret));
}

#[test]
fn init_distinguishes_unavailable_github_from_confirmed_401_login_refusal() {
    let catches = "catches: openwiz init reporting gh: not signed in when GitHub is unreachable or returns a non-401 refusal instead of confirming HTTP 401";
    let leak = "syn-gh-auth-secret-token-6182";

    let unreachable = Installed::new("logins-github-unavailable", true);
    let prior = unreachable.run(&["init", "--repository", "synthetic-owner/synthetic-app"]);
    assert_eq!(prior.status.code(), Some(0));
    let prior_text = String::from_utf8(prior.stdout).unwrap();
    let prior_op = prior_text
        .lines()
        .find_map(|l| l.strip_prefix("Operation: "))
        .unwrap()
        .to_owned();
    let unrelated = unreachable.root.join("state/unrelated.txt");
    fs::write(&unrelated, "keep-existing-state\n").unwrap();

    fake_gh_with_auth_status(&unreachable, 1, leak);
    let mut world: Value =
        serde_json::from_slice(&fs::read(unreachable.root.join("world.json")).unwrap()).unwrap();
    world["faults"] =
        serde_json::json!([{"method": "GET", "path": "repos/", "mode": "drop", "times": 1}]);
    fs::write(unreachable.root.join("world.json"), world.to_string()).unwrap();

    let drop_fifos = plant_home_token_fifos(&unreachable.root.join("home"), leak);
    let drop_out = assert_home_token_fifos_unopened(&drop_fifos, || {
        unreachable.run(&["init", "--repository", "synthetic-owner/synthetic-app"])
    });
    assert_eq!(drop_out.status.code(), Some(5));
    let drop_text = String::from_utf8(drop_out.stdout).unwrap();
    let drop_stderr = String::from_utf8_lossy(&drop_out.stderr);
    assert!(
        drop_text.lines().any(|l| l == "Outcome: refused"),
        "{drop_text}"
    );
    let drop_gh = drop_text
        .lines()
        .find(|l| l.starts_with("  gh: "))
        .unwrap_or_else(|| panic!("missing gh login line:\n{drop_text}"));
    assert_eq!(drop_gh, "  gh: unknown", "{catches}\n{drop_text}");
    assert!(!drop_text.contains(leak) && !drop_stderr.contains(leak));
    assert_eq!(unreachable.writes(), 0);
    assert_eq!(
        fs::read_to_string(&unrelated).unwrap(),
        "keep-existing-state\n"
    );

    let retry = unreachable.run(&["init", "--repository", "synthetic-owner/synthetic-app"]);
    assert_eq!(retry.status.code(), Some(0));
    let retry_text = String::from_utf8(retry.stdout).unwrap();
    assert!(
        retry_text.lines().any(|l| l == "Outcome: proposed"),
        "{retry_text}"
    );
    assert!(
        retry_text
            .lines()
            .any(|l| l == format!("Operation: {prior_op}")),
        "{retry_text}"
    );
    assert!(
        retry_text.lines().any(|l| l == "  gh: unknown"),
        "{retry_text}"
    );
    assert_eq!(
        fs::read_to_string(&unrelated).unwrap(),
        "keep-existing-state\n"
    );
    assert_eq!(unreachable.writes(), 0);

    let server_err = Installed::new("logins-github-503", true);
    fake_gh_with_auth_status(&server_err, 1, leak);
    let mut world: Value =
        serde_json::from_slice(&fs::read(server_err.root.join("world.json")).unwrap()).unwrap();
    world["faults"] =
        serde_json::json!([{"method": "GET", "path": "repos/", "mode": 503, "times": 1}]);
    fs::write(server_err.root.join("world.json"), world.to_string()).unwrap();
    let err_out = server_err.run(&["init", "--repository", "synthetic-owner/synthetic-app"]);
    assert_eq!(err_out.status.code(), Some(5));
    let err_text = String::from_utf8(err_out.stdout).unwrap();
    let err_gh = err_text
        .lines()
        .find(|l| l.starts_with("  gh: "))
        .unwrap_or_else(|| panic!("missing gh login line:\n{err_text}"));
    assert_eq!(err_gh, "  gh: unknown", "{catches}\n{err_text}");
    assert!(!err_text.contains(leak));
    assert_eq!(server_err.writes(), 0);

    let unauth = Installed::new("logins-github-401", true);
    fake_gh_with_auth_status(&unauth, 1, leak);
    let mut world: Value =
        serde_json::from_slice(&fs::read(unauth.root.join("world.json")).unwrap()).unwrap();
    world["faults"] =
        serde_json::json!([{"method": "GET", "path": "repos/", "mode": 401, "times": 1}]);
    fs::write(unauth.root.join("world.json"), world.to_string()).unwrap();
    let unauth_fifos = plant_home_token_fifos(&unauth.root.join("home"), leak);
    let unauth_out = assert_home_token_fifos_unopened(&unauth_fifos, || {
        unauth.run(&["init", "--repository", "synthetic-owner/synthetic-app"])
    });
    assert_eq!(unauth_out.status.code(), Some(5));
    let unauth_text = String::from_utf8(unauth_out.stdout).unwrap();
    let unauth_stderr = String::from_utf8_lossy(&unauth_out.stderr);
    assert!(
        unauth_text.lines().any(|l| l == "Outcome: refused"),
        "{unauth_text}"
    );
    let unauth_gh = unauth_text
        .lines()
        .find(|l| l.starts_with("  gh: "))
        .unwrap_or_else(|| panic!("missing gh login line:\n{unauth_text}"));
    assert_eq!(
        unauth_gh, "  gh: not signed in (run: gh auth login)",
        "{catches}\n{unauth_text}"
    );
    assert!(!unauth_text.contains(leak) && !unauth_stderr.contains(leak));
    assert_eq!(unauth.writes(), 0);

    let mut world: Value =
        serde_json::from_slice(&fs::read(unauth.root.join("world.json")).unwrap()).unwrap();
    world["faults"] =
        serde_json::json!([{"method": "GET", "path": "repos/", "mode": "drop", "times": 1}]);
    fs::write(unauth.root.join("world.json"), world.to_string()).unwrap();
    let json_drop = unauth.run(&[
        "init",
        "--repository",
        "synthetic-owner/synthetic-app",
        "--json",
    ]);
    assert_eq!(json_drop.status.code(), Some(5));
    let report: Value = serde_json::from_slice(&json_drop.stdout).unwrap();
    assert_eq!(report["schema"], "openwiz.setup-onboard.v1");
    assert_eq!(report["outcome"], "refused");
    assert_eq!(report["reason_code"], "visibility_unknown");
    assert_eq!(
        report["repository"]["visibility"]["unknown"],
        "GitHub did not answer the visibility read."
    );
    assert!(report.get("logins").is_none());
}

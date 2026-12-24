use crate::state;
use openwiz_core::{json_once, messaging::sha256_hex};
use serde_json::Value;
use std::collections::BTreeMap;
use std::fs::{self, DirBuilder, File, OpenOptions};
use std::io::{self, Read, Write};
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt};
use std::path::{Path, PathBuf};

pub(super) struct Build {
    pub path: PathBuf,
    pub root: PathBuf,
    pub state: PathBuf,
    manifest: Value,
}

type Files = BTreeMap<PathBuf, (Vec<u8>, u32)>;
pub(super) struct Skill {
    pub version: String,
    pub pin: String,
    pub targets: Vec<PathBuf>,
    pub files: Files,
}

fn require(ok: bool) -> io::Result<()> {
    if ok {
        Ok(())
    } else {
        Err(io::Error::other(
            "unverified package or unsafe installation path",
        ))
    }
}

fn json(bytes: &[u8]) -> io::Result<Value> {
    json_once::parse(bytes, false).map_err(|_| io::Error::other("invalid package metadata"))
}

fn directory(path: &Path) -> io::Result<()> {
    require(
        path.is_absolute() && path.canonicalize()? == path && fs::symlink_metadata(path)?.is_dir(),
    )
}

pub(super) fn private_dir(path: &Path) -> io::Result<()> {
    directory(
        path.parent()
            .ok_or_else(|| io::Error::other("missing parent"))?,
    )?;
    if !path.try_exists()? {
        DirBuilder::new().mode(0o700).create(path)?;
    }
    directory(path)?;
    let meta = fs::metadata(path)?;
    require(meta.uid() == fs::metadata(path.parent().unwrap())?.uid() && meta.mode() & 0o022 == 0)
}

pub(super) fn checked_file(path: &Path) -> io::Result<Vec<u8>> {
    use rustix::fs::{Mode, OFlags, open};
    let mut file = File::from(open(
        path,
        OFlags::RDONLY | OFlags::CLOEXEC | OFlags::NOFOLLOW | OFlags::NONBLOCK,
        Mode::empty(),
    )?);
    let meta = file.metadata()?;
    require(meta.is_file() && meta.nlink() == 1)?;
    let mut bytes = Vec::new();
    file.read_to_end(&mut bytes)?;
    Ok(bytes)
}

pub(super) fn new_file(path: &Path, mode: u32) -> io::Result<File> {
    OpenOptions::new()
        .create_new(true)
        .write(true)
        .mode(mode)
        .open(path)
}

impl Build {
    pub(super) fn selected() -> io::Result<Self> {
        let exe = std::env::current_exe()?.canonicalize()?;
        let path = exe.parent().unwrap().to_owned();
        let packaged = state::packaged_state_dir_for_exe(&exe)
            .ok_or_else(|| io::Error::other("run the installed build"))?;
        let default_root =
            std::env::var_os("HOME").map(|h| PathBuf::from(h).join(".local/lib/openwiz"));
        let root = packaged
            .parent()
            .map(Path::to_owned)
            .into_iter()
            .chain(default_root)
            .find(|root| {
                root.is_absolute()
                    && fs::read_link(root.join("current")).is_ok_and(|selected| selected == path)
            })
            .ok_or_else(|| io::Error::other("no matching selected build"))?;
        directory(&root)?;
        let state = state::default_state_dir(&|name| std::env::var_os(name))
            .map_err(|e| io::Error::other(e.0))?;
        directory(&state)?;
        let manifest = json(&checked_file(&path.join("install-manifest.json"))?)?;
        require(
            manifest["schema"] == "openwiz.install.v1"
                && manifest["source"].as_str() == path.file_name().and_then(|s| s.to_str())
                && manifest["assets"].is_array(),
        )?;
        Ok(Self {
            path,
            root,
            state,
            manifest,
        })
    }

    pub(super) fn verify_owner(&self) -> io::Result<()> {
        let uid =
            state::owner::owner_uid_from_private_state(&self.state).map_err(io::Error::other)?;
        for dir in [&self.root, &self.path] {
            let meta = fs::metadata(dir)?;
            require(meta.uid() == uid && meta.mode() & 0o077 == 0)?;
        }
        require(fs::read_link(self.root.join("current"))? == self.path)
    }

    pub(super) fn asset(&self, relative: &str) -> io::Result<Vec<u8>> {
        let path = self.path.join(relative);
        directory(path.parent().unwrap())?;
        let bytes = checked_file(&path)?;
        let mut matches = self.manifest["assets"]
            .as_array()
            .unwrap()
            .iter()
            .filter(|a| a["path"] == relative);
        let asset = matches
            .next()
            .ok_or_else(|| io::Error::other("missing build asset"))?;
        let meta = fs::metadata(path)?;
        require(meta.uid() == fs::metadata(&self.path)?.uid())?;
        let mode = meta.mode() & 0o7777;
        require(
            matches.next().is_none()
                && matches!(mode, 0o600 | 0o700)
                && asset["mode"] == format!("{mode:04o}")
                && asset["bytes"] == bytes.len()
                && asset["sha256"] == sha256_hex(&bytes),
        )?;
        Ok(bytes)
    }

    pub(super) fn driver_matches(&self, p: &Value, publisher: &str) -> io::Result<()> {
        let pins = "runtime/pins.json";
        let driver = p["driver"].as_str().unwrap();
        let target = self.root.join("drivers").join(driver);
        match fs::symlink_metadata(&target) {
            Err(e) if e.kind() == io::ErrorKind::NotFound => {}
            Err(e) => return Err(e),
            Ok(_) => {
                directory(&target)?;
                let approval = json(&checked_file(&target.join("approval.json"))?)?;
                if approval["publisher"] != publisher
                    || approval["repository"] != p["repository"]
                    || approval["version"] != p["version"]
                    || approval["sha256"] != p["sha256"]
                {
                    return Err(io::Error::other(
                        "installed driver differs from the verified package",
                    ));
                }
            }
        }
        self.asset("runtime/drivers/fetch.py")?;
        if !self.manifest["assets"]
            .as_array()
            .unwrap()
            .iter()
            .any(|a| a["path"] == pins)
        {
            return match fs::symlink_metadata(self.path.join(pins)) {
                Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(()),
                Err(e) => Err(e),
                Ok(_) => Err(io::Error::other("unverified local driver pins")),
            };
        }
        let data = json(&self.asset(pins)?)?;
        if !data["pins"].as_array().is_some_and(|pins| {
            pins.iter().all(|entry| {
                entry["package"]["driver"] != p["driver"]
                    || (entry["publisher"] == publisher && entry["package"] == *p)
            })
        }) {
            return Err(io::Error::other("driver package does not match local pins"));
        }
        Ok(())
    }

    pub(super) fn skill(&self, name: &str, source: &str) -> io::Result<Skill> {
        let lock = json(&self.asset("runtime/wizskills.lock")?)?;
        let pin = lock["commit"].as_str().unwrap_or_default();
        let version = lock["version"].as_str().unwrap_or_default();
        require(super::super::is_hex40(pin) && super::valid_version(version))?;
        if source != format!("openwizdev/WizSkills@{pin}") {
            return Err(io::Error::other(
                "the market lists a different version of this skill than this OpenWiz build carries",
            ));
        }
        let prefix = format!("runtime/skills/{name}/");
        let folder = self.path.join(&prefix);
        directory(&folder)?;
        let mut files = Files::new();
        scan(&folder, &folder, &mut files)?;
        let expected = self.manifest["assets"]
            .as_array()
            .unwrap()
            .iter()
            .filter(|v| v["path"].as_str().is_some_and(|p| p.starts_with(&prefix)))
            .count();
        require(files.len() == expected && files.contains_key(Path::new("SKILL.md")))?;
        for (rel, (bytes, mode)) in &files {
            let key = rel
                .to_str()
                .ok_or_else(|| io::Error::other("invalid filename"))?;
            require(
                matches!(mode, 0o600 | 0o700) && self.asset(&format!("{prefix}{key}"))? == *bytes,
            )?;
        }
        let marker = format!(
            "openwiz.skill-copy.v1\n{}\n",
            self.manifest["source"].as_str().unwrap()
        );
        require(
            files
                .insert(".openwiz-skill".into(), (marker.into_bytes(), 0o600))
                .is_none(),
        )?;
        let home = PathBuf::from(std::env::var_os("HOME").unwrap_or_default());
        directory(&home)?;
        let mut targets = Vec::new();
        for dir in [".claude", ".codex", ".cursor", ".config/opencode", ".grok"] {
            let mut base = home.join(dir);
            if dir == ".codex"
                && let Some(custom) = std::env::var_os("CODEX_HOME").filter(|c| !c.is_empty())
            {
                base = custom.into();
            }
            match fs::symlink_metadata(&base) {
                Err(e) if e.kind() == io::ErrorKind::NotFound => continue,
                Err(e) => return Err(e),
                Ok(_) => {
                    directory(&base).map_err(|_| {
                        io::Error::other(
                            "agent directory must be a real directory without symlinks",
                        )
                    })?;
                    require(fs::metadata(&base)?.uid() == fs::metadata(&self.path)?.uid())?;
                    let target = base.join("skills").join(name);
                    if !targets.contains(&target) {
                        targets.push(target);
                    }
                }
            }
        }
        if targets.is_empty() {
            return Err(io::Error::other(
                "no agent directory found for installing skills",
            ));
        }
        targets.push(self.root.join("skills").join(name));
        Ok(Skill {
            version: version.into(),
            pin: pin.into(),
            targets,
            files,
        })
    }
}

fn scan(root: &Path, dir: &Path, files: &mut Files) -> io::Result<()> {
    for entry in fs::read_dir(dir)? {
        let path = entry?.path();
        let meta = fs::symlink_metadata(&path)?;
        if meta.is_dir() {
            scan(root, &path, files)?;
        } else {
            files.insert(
                path.strip_prefix(root).unwrap().to_owned(),
                (checked_file(&path)?, meta.mode() & 0o7777),
            );
        }
    }
    Ok(())
}

impl Skill {
    pub(super) fn copy(&self) -> io::Result<()> {
        let mut missing = Vec::new();
        for target in &self.targets {
            let parent = target.parent().unwrap();
            if parent.try_exists()? {
                directory(parent)?;
            }
            match fs::symlink_metadata(target) {
                Ok(meta) if meta.is_dir() => {
                    let marker = Path::new(".openwiz-skill");
                    if !checked_file(&target.join(marker))
                        .is_ok_and(|bytes| bytes == self.files[marker].0)
                    {
                        return Err(io::Error::other(format!(
                            "refusing to replace existing skill: {target:?}"
                        )));
                    }
                    let mut existing = Files::new();
                    scan(target, target, &mut existing)?;
                    if existing != self.files {
                        return Err(io::Error::other(format!(
                            "skill folder already exists: {target:?}; nothing replaced"
                        )));
                    }
                }
                Err(e) if e.kind() == io::ErrorKind::NotFound => missing.push(target),
                _ => return Err(io::Error::other("unsafe skill destination")),
            }
        }
        for target in missing {
            let parent = target.parent().unwrap();
            private_dir(parent)?;
            let stage = parent.join(format!(".market-{}", std::process::id()));
            DirBuilder::new().mode(0o700).create(&stage)?;
            let result = (|| {
                for (rel, (data, mode)) in &self.files {
                    let file = stage.join(rel);
                    DirBuilder::new()
                        .recursive(true)
                        .mode(0o700)
                        .create(file.parent().unwrap())?;
                    new_file(&file, *mode)?.write_all(data)?;
                }
                fs::rename(&stage, target)
            })();
            if result.is_err() {
                let _ = fs::remove_dir_all(&stage);
            }
            result?;
        }
        Ok(())
    }
}

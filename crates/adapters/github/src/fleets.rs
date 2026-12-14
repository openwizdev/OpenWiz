use std::num::NonZeroU64;
use std::path::PathBuf;
use std::time::Instant;

use openwiz_core::envelope::GapKind;
use openwiz_core::fleet::fleets::{
    FleetsSource, IssueRow, Link, Links, Listed, MERGE_BATCH_SIZE, PrFacts, PrRow, StockPr,
};
use openwiz_core::fleet::model::{
    Check, CheckResult, Commit, Failed, IssueState, MergedPr, Milestone, NonEmpty, Number,
    Repository,
};
use openwiz_core::model::Timestamp;
use openwiz_core::ops::is_version_text;
use openwiz_core::source::SourceError;
use serde_json::Value;

use crate::allowlist::{Invocation, Module};
use crate::{PROGRAM, process};

pub const TESTED_VERSION: &str = "2.100.0";

pub const LIST_LIMIT: usize = 1000;

pub const PR_FIELDS: &str = "baseRefName,closingIssuesReferences,headRefName,headRefOid,isDraft,mergeCommit,mergedAt,number,state,title";

const ISSUE_QUERY: &str = "query($owner:String!,$name:String!,$after:String){repository(owner:$owner,name:$name){issues(first:100,after:$after,states:[OPEN,CLOSED]){pageInfo{hasNextPage endCursor}nodes{number title body state id milestone{number title description dueOn}labels(first:100){pageInfo{hasNextPage}nodes{id name color description}}blockedBy(first:100){pageInfo{hasNextPage}totalCount nodes{id number state title url}}subIssues(first:100){pageInfo{hasNextPage}totalCount nodes{id number state title url}}}}}}";

const PR_QUERY: &str = "query($owner:String!,$name:String!,$after:String){repository(owner:$owner,name:$name){pullRequests(first:100,after:$after,states:[OPEN,CLOSED,MERGED]){pageInfo{hasNextPage endCursor}nodes{number title state isDraft baseRefName headRefName headRefOid mergeCommit{oid} mergedAt closingIssuesReferences(first:100){pageInfo{hasNextPage}nodes{id number url repository{id name owner{id login}}}}}}}}";

const CHECK_FIELDS: &str = "bucket,name";

const COMMENTS_JQ: &str = "[.comments[].body]";

const COMPARE_JQ: &str = "{status: .status, behind_by: .behind_by}";

const COMPARE_PATH: &str = "repos/{owner}/{repo}/compare/";

pub const ALLOWLIST: Module = Module {
    name: "fleets",
    allows,
};

fn allows(argv: &[&str]) -> bool {
    match argv {
        ["--version"] | ["repo", "view", "--json", "nameWithOwner"] => true,
        ["pr", "checks", n, "--json", CHECK_FIELDS] => is_number(n),
        ["pr", "view", n, "--json", "comments", "--jq", COMMENTS_JQ] => is_number(n),
        ["api", path, "--jq", COMPARE_JQ] => is_compare_path(path),
        ["api", "graphql", ..] => allows_batch(argv) || allows_page(argv),
        _ => false,
    }
}

fn allows_page(argv: &[&str]) -> bool {
    let (query, owner, name, after) = match argv {
        ["api", "graphql", "-f", query, "-F", owner, "-F", name] => (query, owner, name, None),
        [
            "api",
            "graphql",
            "-f",
            query,
            "-F",
            owner,
            "-F",
            name,
            "-F",
            after,
        ] => (query, owner, name, Some(after)),
        _ => return false,
    };
    let Some(query) = query.strip_prefix("query=") else {
        return false;
    };
    if query != ISSUE_QUERY && query != PR_QUERY {
        return false;
    }
    let Some(owner) = owner.strip_prefix("owner=") else {
        return false;
    };
    let Some(name) = name.strip_prefix("name=") else {
        return false;
    };
    if openwiz_core::fleet::starts::Repository::parse(&format!("{owner}/{name}")).is_err() {
        return false;
    }
    let after = match after {
        None => None,
        Some(after) => {
            let Some(cursor) = after.strip_prefix("after=") else {
                return false;
            };
            if !is_after_cursor(cursor) {
                return false;
            }
            Some(cursor)
        }
    };
    page_argv(query, owner, name, after)
        .iter()
        .map(String::as_str)
        .eq(argv.iter().copied())
}

fn page_argv(query: &str, owner: &str, name: &str, after: Option<&str>) -> Vec<String> {
    let mut argv = vec![
        "api".to_owned(),
        "graphql".to_owned(),
        "-f".to_owned(),
        format!("query={query}"),
        "-F".to_owned(),
        format!("owner={owner}"),
        "-F".to_owned(),
        format!("name={name}"),
    ];
    if let Some(after) = after {
        argv.push("-F".to_owned());
        argv.push(format!("after={after}"));
    }
    argv
}

fn is_after_cursor(cursor: &str) -> bool {
    (1..=400).contains(&cursor.len())
        && cursor.bytes().all(|b| {
            b.is_ascii_alphanumeric() || matches!(b, b'+' | b'/' | b'=' | b'_' | b'-' | b'.')
        })
}

fn allows_batch(argv: &[&str]) -> bool {
    if argv.len() < 12 || !(argv.len() - 8).is_multiple_of(4) {
        return false;
    }
    let n = (argv.len() - 8) / 4;
    if n > MERGE_BATCH_SIZE {
        return false;
    }
    let mut pairs = Vec::new();
    for i in 0..n {
        let Some(base) = argv[9 + 4 * i].strip_prefix(&format!("base{i}=refs/heads/")) else {
            return false;
        };
        let Some(head) = argv[11 + 4 * i].strip_prefix(&format!("head{i}=")) else {
            return false;
        };
        if !is_branch(base) || Commit::parse(head).is_none() {
            return false;
        }
        pairs.push((base, head));
    }
    batch_args(&pairs)
        .iter()
        .map(String::as_str)
        .eq(argv.iter().copied())
}

fn batch_args(pairs: &[(&str, &str)]) -> Vec<String> {
    let mut vars = String::new();
    let mut body = String::new();
    for i in 0..pairs.len() {
        vars.push_str(&format!(",$base{i}:String!,$head{i}:String!"));
        body.push_str(&format!("r{i}:ref(qualifiedName:$base{i}){{target{{oid}} comparison:compare(headRef:$head{i}){{status aheadBy behindBy baseTarget{{oid}} headTarget{{oid}}}}}}"));
    }
    let mut args: Vec<String> = [
        "api",
        "graphql",
        "-F",
        "owner={owner}",
        "-F",
        "name={repo}",
        "-f",
    ]
    .into_iter()
    .map(str::to_owned)
    .collect();
    args.push(format!("query=query($owner:String!,$name:String!{vars}){{repository(owner:$owner,name:$name){{{body}}}}}"));
    for (i, (base, head)) in pairs.iter().enumerate() {
        args.extend([
            "-f".into(),
            format!("base{i}=refs/heads/{base}"),
            "-f".into(),
            format!("head{i}={head}"),
        ]);
    }
    args
}

fn is_number(s: &str) -> bool {
    s.bytes().all(|b| b.is_ascii_digit()) && !s.starts_with('0') && s.parse::<NonZeroU64>().is_ok()
}

fn is_compare_path(path: &str) -> bool {
    path.strip_prefix(COMPARE_PATH)
        .and_then(|rest| rest.split_once("..."))
        .is_some_and(|(commit, branch)| Commit::parse(commit).is_some() && is_branch(branch))
}

pub fn is_branch(name: &str) -> bool {
    !name.contains("..")
        && name.split('/').all(|seg| {
            !seg.is_empty()
                && !seg.starts_with(['.', '-'])
                && seg
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'_' | b'-'))
        })
}

pub struct GitHubFleets {
    executor: process::Executor,
}

impl GitHubFleets {
    pub fn from_path() -> Self {
        Self::with_program(PROGRAM)
    }

    pub fn with_program(program: impl Into<PathBuf>) -> Self {
        Self::with_executor(process::Executor::program(program))
    }

    pub fn with_executor(executor: process::Executor) -> Self {
        Self { executor }
    }

    fn call(&self, read: &str, argv: &[&str], deadline: Instant) -> Result<Vec<u8>, Failed> {
        let Some(invocation) = Invocation::new(argv) else {
            return Err(failed(
                GapKind::CommandFailed,
                format!("{read} was not run: it isn't on the allowlist"),
            ));
        };
        self.executor
            .run(&invocation, deadline)
            .map_err(|e| failure(read, &e))
    }

    fn json<T>(
        &self,
        read: &str,
        argv: &[&str],
        deadline: Instant,
        read_answer: impl FnOnce(&Value) -> Got<T>,
    ) -> Result<T, Failed> {
        let out = self.call(read, argv, deadline)?;
        parse_with_strict_json(&out, read, read_answer)
    }

    fn inventory<T>(
        &self,
        read: &str,
        query: &str,
        deadline: Instant,
        parse: fn(&[u8]) -> Result<Vec<T>, Failed>,
    ) -> Result<Listed<T>, Failed> {
        let (owner, name) = self.json(
            "gh repo view",
            &["repo", "view", "--json", "nameWithOwner"],
            deadline,
            owner_name_of,
        )?;
        let bad_cursor = |what: &'static str| {
            Bad {
                gap: GapKind::Malformed,
                at: ".pageInfo.endCursor".to_owned(),
                what,
            }
            .failed(read)
        };
        let mut after = None;
        let mut seen = Vec::new();
        let mut rows = Vec::new();
        loop {
            let argv = page_argv(query, &owner, &name, after.as_deref());
            let argv: Vec<&str> = argv.iter().map(String::as_str).collect();
            let out = self.call(read, &argv, deadline)?;
            let (has_next, cursor, nodes) = parse_with_strict_json(&out, read, read_page)?;
            let bytes = serde_json::to_vec(&nodes).expect("a JSON value serializes");
            rows.extend(parse(&bytes)?);
            if !has_next {
                return Ok(listed(rows));
            }
            let Some(cursor) = cursor else {
                return Err(bad_cursor("missing"));
            };
            if seen.iter().any(|seen| seen == &cursor) {
                return Err(bad_cursor("repeated"));
            }
            if !is_after_cursor(&cursor) {
                return Err(bad_cursor("not a cursor"));
            }
            seen.push(cursor.clone());
            after = Some(cursor);
        }
    }
}

fn parse_with_strict_json<T>(
    out: &[u8],
    read: &str,
    read_answer: impl FnOnce(&Value) -> Got<T>,
) -> Result<T, Failed> {
    let tree = crate::json_once::parse(out, false).map_err(|_| {
        failed(
            GapKind::Malformed,
            format!("{read} printed something that isn't one JSON value with each key once"),
        )
    })?;
    read_answer(&tree).map_err(|bad| bad.failed(read))
}

fn parse_issues(out: &[u8]) -> Result<Vec<IssueRow>, Failed> {
    match fast::parse_issues(out) {
        Ok(rows) => Ok(rows),
        Err(()) => parse_with_strict_json(out, "gh issue list", |v| list(v, "", issue_row)),
    }
}

fn parse_stock_prs(out: &[u8]) -> Result<Vec<StockPr>, Failed> {
    match fast::parse_stock_prs(out) {
        Ok(rows) => Ok(rows),
        Err(()) => parse_with_strict_json(out, "gh pr list", |v| list(v, "", stock_pr_row)),
    }
}

fn parse_checks(out: &[u8], read: &str) -> Result<Vec<Check>, Failed> {
    match fast::parse_checks(out) {
        Ok(rows) => Ok(rows),
        Err(()) => parse_with_strict_json(out, read, |v| list(v, "", check)),
    }
}

fn parse_comments(out: &[u8], read: &str) -> Result<Vec<String>, Failed> {
    match serde_json::from_slice::<Vec<String>>(out) {
        Ok(rows) => Ok(rows),
        Err(_) => parse_with_strict_json(out, read, |v| {
            list(v, "", |v, at| string(v, at).map(str::to_owned))
        }),
    }
}

impl FleetsSource for GitHubFleets {
    fn tested_version(&self) -> &str {
        TESTED_VERSION
    }

    fn version(&self, deadline: Instant) -> Result<NonEmpty, Failed> {
        let read = "gh --version";
        let out = self
            .call(read, &["--version"], deadline)
            .map_err(|f| Failed {
                gap: GapKind::UntestedVersion,
                reason: f.reason,
            })?;
        version_of(&out).ok_or_else(|| {
            failed(
                GapKind::UntestedVersion,
                format!("{read} printed no recognised version (withheld)"),
            )
        })
    }

    fn repository(&self, deadline: Instant) -> Result<Repository, Failed> {
        let argv = ["repo", "view", "--json", "nameWithOwner"];
        self.json("gh repo view", &argv, deadline, repository_of)
    }

    fn issues(&self, deadline: Instant) -> Result<Listed<IssueRow>, Failed> {
        self.inventory("gh issue list", ISSUE_QUERY, deadline, parse_issues)
    }

    fn pull_requests(&self, deadline: Instant) -> Result<Listed<PrRow>, Failed> {
        self.stock_pull_requests(deadline).map(|listed| Listed {
            cut_short: listed.cut_short,
            rows: listed.rows.into_iter().map(|row| row.pr).collect(),
        })
    }

    fn stock_pull_requests(&self, deadline: Instant) -> Result<Listed<StockPr>, Failed> {
        self.inventory("gh pr list", PR_QUERY, deadline, parse_stock_prs)
    }

    fn checks(&self, pr: Number, deadline: Instant) -> Result<Vec<Check>, Failed> {
        let n = pr.to_string();
        let argv = ["pr", "checks", n.as_str(), "--json", CHECK_FIELDS];
        let read = format!("gh pr checks {n}");
        let invocation = Invocation::new(&argv).ok_or_else(|| {
            failed(
                GapKind::CommandFailed,
                format!("{read} was not run: it isn't on the allowlist"),
            )
        })?;
        let out = self
            .executor
            .checks(&invocation, deadline)
            .map_err(|e| failure(&read, &e))?;
        parse_checks(&out, &read)
    }

    fn comments(&self, pr: Number, deadline: Instant) -> Result<Vec<String>, Failed> {
        let n = pr.to_string();
        let argv = [
            "pr",
            "view",
            n.as_str(),
            "--json",
            "comments",
            "--jq",
            COMMENTS_JQ,
        ];
        let read = format!("gh pr view {n}'s comments");
        let out = self.call(&read, &argv, deadline)?;
        parse_comments(&out, &read)
    }

    fn on_base(&self, pr: &MergedPr, deadline: Instant) -> Result<bool, Failed> {
        let path = format!(
            "{COMPARE_PATH}{}...{}",
            pr.merge_commit.as_str(),
            pr.fields.base_branch.as_str()
        );
        let read = format!("the merge read back of pull request #{}", pr.fields.number);
        if !is_branch(pr.fields.base_branch.as_str()) {
            return Err(non_plain_base(pr.fields.number));
        }
        self.json(
            &read,
            &["api", path.as_str(), "--jq", COMPARE_JQ],
            deadline,
            on_base_of,
        )
    }

    fn on_bases(&self, prs: &[MergedPr], deadline: Instant) -> Vec<Result<bool, Failed>> {
        let plain: Vec<_> = prs
            .iter()
            .filter(|pr| is_branch(pr.fields.base_branch.as_str()))
            .cloned()
            .collect();
        let answers = if plain.is_empty() {
            Vec::new()
        } else {
            let read = "the merge ancestry batch";
            let pairs: Vec<_> = plain
                .iter()
                .map(|pr| (pr.fields.base_branch.as_str(), pr.merge_commit.as_str()))
                .collect();
            let argv = batch_args(&pairs);
            let argv: Vec<_> = argv.iter().map(String::as_str).collect();
            match self.json(read, &argv, deadline, |v| batch_of(v, &plain)) {
                Ok(answers) => answers
                    .into_iter()
                    .map(|a| a.map_err(|b| b.failed(read)))
                    .collect(),
                Err(f) => vec![Err(f); plain.len()],
            }
        };
        let mut answers = answers.into_iter();
        prs.iter()
            .map(|pr| {
                if is_branch(pr.fields.base_branch.as_str()) {
                    answers.next().expect("one answer per plain-base input")
                } else {
                    Err(non_plain_base(pr.fields.number))
                }
            })
            .collect()
    }
}

fn non_plain_base(pr: Number) -> Failed {
    failed(
        GapKind::Malformed,
        format!(
            "the merge read back of pull request #{pr} was not run: its base isn't a plain branch name"
        ),
    )
}

fn failed(gap: GapKind, reason: String) -> Failed {
    Failed {
        gap,
        reason: NonEmpty::new(reason).expect("a reason is never empty"),
    }
}

fn failure(read: &str, e: &SourceError) -> Failed {
    match e {
        SourceError::CommandFailed {
            exit_code: Some(code),
            detail,
        } => failed(
            GapKind::CommandFailed,
            format!("{read} exited {code}: {detail}"),
        ),
        SourceError::CommandFailed {
            exit_code: None, ..
        } => failed(
            GapKind::CommandFailed,
            format!("{read} ended without an exit code (detail withheld)"),
        ),
        SourceError::TimedOut { after_ms } => failed(
            GapKind::TimedOut,
            format!("{read} timed out after {after_ms} ms"),
        ),
        SourceError::Malformed { detail } => failed(GapKind::Malformed, format!("{read} {detail}")),
        SourceError::Unavailable { .. }
        | SourceError::NotFound { .. }
        | SourceError::InvalidId { .. } => failed(
            GapKind::CommandFailed,
            format!("{read} could not be run (detail withheld)"),
        ),
    }
}

fn listed<T>(rows: Vec<T>) -> Listed<T> {
    Listed {
        cut_short: false,
        rows,
    }
}

fn version_of(out: &[u8]) -> Option<NonEmpty> {
    let text = std::str::from_utf8(out).ok()?;
    let line = text.lines().next()?.strip_prefix("gh version ")?;
    let version = match line.split_once(" (") {
        None => line,
        Some((version, date)) => {
            let date = date.strip_suffix(')')?;
            let dated = date.len() == 10
                && date.bytes().enumerate().all(|(i, b)| match i {
                    4 | 7 => b == b'-',
                    _ => b.is_ascii_digit(),
                });
            dated.then_some(version)?
        }
    };
    (is_version_text(version) && !version.starts_with('v'))
        .then(|| NonEmpty::new(version))
        .flatten()
}

#[derive(Debug, PartialEq, Eq)]
struct Bad {
    gap: GapKind,
    at: String,
    what: &'static str,
}

impl Bad {
    fn failed(self, read: &str) -> Failed {
        let at = if self.at.is_empty() { "." } else { &self.at };
        failed(
            self.gap,
            format!(
                "{read} printed an answer OpenWiz can't read: {at}: {}",
                self.what
            ),
        )
    }
}

type Got<T> = Result<T, Bad>;

fn bad<T>(gap: GapKind, at: &str, what: &'static str) -> Got<T> {
    Err(Bad {
        gap,
        at: at.to_owned(),
        what,
    })
}

fn object<'j>(v: &'j Value, at: &str, keys: &[&str]) -> Got<Vec<&'j Value>> {
    let Value::Object(entries) = v else {
        return bad(GapKind::WrongType, at, "not an object");
    };
    if entries.keys().any(|k| !keys.contains(&k.as_str())) {
        return bad(GapKind::Malformed, at, "a key it shouldn't have");
    }
    keys.iter()
        .map(|key| match entries.get(*key) {
            Some(value) => Ok(value),
            None => bad(GapKind::MissingField, &format!("{at}.{key}"), "missing"),
        })
        .collect()
}

fn list<T>(v: &Value, at: &str, item: impl Fn(&Value, &str) -> Got<T>) -> Got<Vec<T>> {
    let Value::Array(items) = v else {
        return bad(GapKind::WrongType, at, "not a list");
    };
    items
        .iter()
        .enumerate()
        .map(|(i, v)| item(v, &format!("{at}[{i}]")))
        .collect()
}

fn string<'j>(v: &'j Value, at: &str) -> Got<&'j str> {
    match v {
        Value::String(s) => Ok(s),
        _ => bad(GapKind::WrongType, at, "not text"),
    }
}

fn non_empty(v: &Value, at: &str) -> Got<NonEmpty> {
    match NonEmpty::new(string(v, at)?) {
        Some(s) => Ok(s),
        None => bad(GapKind::Malformed, at, "empty"),
    }
}

fn boolean(v: &Value, at: &str) -> Got<bool> {
    match v {
        Value::Bool(b) => Ok(*b),
        _ => bad(GapKind::WrongType, at, "not true or false"),
    }
}

fn count(v: &Value, at: &str) -> Got<u64> {
    match v {
        Value::Number(n) => {
            if let Some(u) = n.as_u64() {
                Ok(u)
            } else if n.as_i64().is_some() {
                bad(GapKind::Malformed, at, "below zero")
            } else {
                bad(GapKind::WrongType, at, "not a whole number")
            }
        }
        _ => bad(GapKind::WrongType, at, "not a whole number"),
    }
}

fn number(v: &Value, at: &str) -> Got<Number> {
    match Number::new(count(v, at)?) {
        Some(n) => Ok(n),
        None => bad(GapKind::Malformed, at, "not 1 or more"),
    }
}

fn commit(v: &Value, at: &str) -> Got<Commit> {
    match Commit::parse(string(v, at)?) {
        Some(c) => Ok(c),
        None => bad(GapKind::Malformed, at, "not a full commit"),
    }
}

fn null_or<'j, T>(
    v: &'j Value,
    at: &str,
    read: impl FnOnce(&'j Value, &str) -> Got<T>,
) -> Got<Option<T>> {
    match v {
        Value::Null => Ok(None),
        v => read(v, at).map(Some),
    }
}

fn repository_of(v: &Value) -> Got<Repository> {
    let f = object(v, "", &["nameWithOwner"])?;
    let full = string(f[0], ".nameWithOwner")?;
    match full.split_once('/') {
        Some((owner, name)) if !owner.is_empty() && !name.is_empty() && !name.contains('/') => {
            Ok(Repository {
                name: NonEmpty::new(name).expect("not empty"),
            })
        }
        _ => bad(GapKind::Malformed, ".nameWithOwner", "not <owner>/<name>"),
    }
}

fn owner_name_of(v: &Value) -> Got<(String, String)> {
    let f = object(v, "", &["nameWithOwner"])?;
    let full = string(f[0], ".nameWithOwner")?;
    match full.split_once('/') {
        Some((owner, name)) if openwiz_core::fleet::starts::Repository::parse(full).is_ok() => {
            Ok((owner.to_owned(), name.to_owned()))
        }
        _ => bad(GapKind::Malformed, ".nameWithOwner", "not <owner>/<name>"),
    }
}

fn read_page(v: &Value) -> Got<(bool, Option<String>, Value)> {
    let data = object(v, "", &["data"])?;
    let repo = object(data[0], ".data", &["repository"])?;
    let Value::Object(fields) = repo[0] else {
        return bad(GapKind::WrongType, ".data.repository", "not an object");
    };
    if fields.len() != 1 {
        return bad(
            GapKind::Malformed,
            ".data.repository",
            "a key it shouldn't have",
        );
    }
    let (name, connection) = fields.iter().next().expect("one connection");
    if name != "issues" && name != "pullRequests" {
        return bad(
            GapKind::Malformed,
            ".data.repository",
            "a key it shouldn't have",
        );
    }
    let at = format!(".data.repository.{name}");
    let page = object(connection, &at, &["nodes", "pageInfo"])?;
    let (has_next, cursor) = page_info(page[1], &format!("{at}.pageInfo"))?;
    let nodes = Value::Array(list(page[0], &format!("{at}.nodes"), reshape_node)?);
    Ok((has_next, cursor, nodes))
}

fn page_info(v: &Value, at: &str) -> Got<(bool, Option<String>)> {
    let f = object(v, at, &["endCursor", "hasNextPage"])?;
    Ok((
        boolean(f[1], &format!("{at}.hasNextPage"))?,
        null_or(f[0], &format!("{at}.endCursor"), string)?.map(str::to_owned),
    ))
}

fn reshape_node(v: &Value, at: &str) -> Got<Value> {
    let Value::Object(entries) = v else {
        return Ok(v.clone());
    };
    let mut out = serde_json::Map::new();
    for (key, value) in entries {
        let shaped = match key.as_str() {
            "labels" | "closingIssuesReferences" => flat_nodes(value, &format!("{at}.{key}"))?,
            "blockedBy" | "subIssues" => bare_links(value, &format!("{at}.{key}"))?,
            _ => value.clone(),
        };
        out.insert(key.clone(), shaped);
    }
    Ok(Value::Object(out))
}

fn flat_nodes(v: &Value, at: &str) -> Got<Value> {
    let f = object(v, at, &["nodes", "pageInfo"])?;
    nested_done(f[1], &format!("{at}.pageInfo"))?;
    Ok(f[0].clone())
}

fn bare_links(v: &Value, at: &str) -> Got<Value> {
    let f = object(v, at, &["nodes", "pageInfo", "totalCount"])?;
    nested_done(f[1], &format!("{at}.pageInfo"))?;
    let mut map = serde_json::Map::new();
    map.insert("nodes".to_owned(), f[0].clone());
    map.insert("totalCount".to_owned(), f[2].clone());
    Ok(Value::Object(map))
}

fn nested_done(v: &Value, at: &str) -> Got<()> {
    let f = object(v, at, &["hasNextPage"])?;
    // shortcut: nested connections stop at 100, page them when one issue or pull request has more than 100
    if boolean(f[0], &format!("{at}.hasNextPage"))? {
        return bad(GapKind::Malformed, at, "a further page");
    }
    Ok(())
}

fn issue_row(v: &Value, at: &str) -> Got<IssueRow> {
    let keys = [
        "blockedBy",
        "body",
        "id",
        "labels",
        "milestone",
        "number",
        "state",
        "subIssues",
        "title",
    ];
    let f = object(v, at, &keys)?;
    let state = match string(f[6], &format!("{at}.state"))? {
        "OPEN" => IssueState::Open,
        "CLOSED" => IssueState::Closed,
        _ => {
            return bad(
                GapKind::Malformed,
                &format!("{at}.state"),
                "not OPEN or CLOSED",
            );
        }
    };
    Ok(IssueRow {
        number: number(f[5], &format!("{at}.number"))?,
        id: non_empty(f[2], &format!("{at}.id"))?,
        title: string(f[8], &format!("{at}.title"))?.to_owned(),
        state,
        milestone: null_or(f[4], &format!("{at}.milestone"), milestone)?,
        labels: list(f[3], &format!("{at}.labels"), label)?,
        body: string(f[1], &format!("{at}.body"))?.to_owned(),
        sub_issues: links(f[7], &format!("{at}.subIssues"))?,
        blocked_by: links(f[0], &format!("{at}.blockedBy"))?,
    })
}

fn milestone(v: &Value, at: &str) -> Got<Milestone> {
    let f = object(v, at, &["description", "dueOn", "number", "title"])?;
    string(f[0], &format!("{at}.description"))?;
    null_or(f[1], &format!("{at}.dueOn"), string)?;
    Ok(Milestone {
        number: number(f[2], &format!("{at}.number"))?,
        title: string(f[3], &format!("{at}.title"))?.to_owned(),
    })
}

fn label(v: &Value, at: &str) -> Got<NonEmpty> {
    let f = object(v, at, &["color", "description", "id", "name"])?;
    for (i, key) in [(0, "color"), (1, "description"), (2, "id")] {
        string(f[i], &format!("{at}.{key}"))?;
    }
    non_empty(f[3], &format!("{at}.name"))
}

fn links(v: &Value, at: &str) -> Got<Links> {
    let f = object(v, at, &["nodes", "totalCount"])?;
    let nodes = list(f[0], &format!("{at}.nodes"), |v, at| {
        let n = object(v, at, &["id", "number", "state", "title", "url"])?;
        for (i, key) in [(2, "state"), (3, "title"), (4, "url")] {
            string(n[i], &format!("{at}.{key}"))?;
        }
        Ok(Link {
            number: number(n[1], &format!("{at}.number"))?,
            id: non_empty(n[0], &format!("{at}.id"))?,
        })
    })?;
    Ok(Links {
        nodes,
        total: count(f[1], &format!("{at}.totalCount"))?,
    })
}

#[cfg(test)]
fn pr_row(v: &Value, at: &str) -> Got<PrRow> {
    stock_pr_row(v, at).map(|row| row.pr)
}
fn stock_pr_row(v: &Value, at: &str) -> Got<StockPr> {
    let keys = [
        "baseRefName",
        "closingIssuesReferences",
        "headRefName",
        "headRefOid",
        "isDraft",
        "mergeCommit",
        "mergedAt",
        "number",
        "state",
        "title",
    ];
    let f = object(v, at, &keys)?;
    let p = |key: &str| format!("{at}.{key}");
    let title = openwiz_core::model::Fact::Known(non_empty(f[9], &p("title"))?);
    let number = number(f[7], &p("number"))?;
    let draft = boolean(f[4], &p("isDraft"))?;
    let closes = list(f[1], &p("closingIssuesReferences"), closing_reference)?;
    let merge = null_or(f[5], &p("mergeCommit"), |v, at| {
        let m = object(v, at, &["oid"])?;
        Ok(m[0])
    })?;
    let merged_at = null_or(f[6], &p("mergedAt"), string)?;
    let state = string(f[8], &p("state"))?;
    if state == "CLOSED" {
        if merge.is_some() || merged_at.is_some() {
            return bad(GapKind::Malformed, at, "closed, with a merge");
        }
        for (i, key) in [(0, "baseRefName"), (2, "headRefName"), (3, "headRefOid")] {
            string(f[i], &p(key))?;
        }
        return Ok(StockPr {
            pr: PrRow::Closed { number },
            title,
        });
    }
    let facts = PrFacts {
        number,
        draft,
        head_branch: non_empty(f[2], &p("headRefName"))?,
        head_commit: commit(f[3], &p("headRefOid"))?,
        base_branch: non_empty(f[0], &p("baseRefName"))?,
        closes,
    };
    match (state, merge, merged_at) {
        ("OPEN", None, None) => Ok(StockPr {
            pr: PrRow::Open(facts),
            title,
        }),
        ("OPEN", ..) => bad(GapKind::Malformed, at, "open, with a merge"),
        ("MERGED", Some(oid), Some(at_text)) => Ok(StockPr {
            pr: PrRow::Merged {
                facts,
                merge_commit: commit(oid, &p("mergeCommit.oid"))?,
                merged_at: match time(at_text) {
                    Some(t) => t,
                    None => return bad(GapKind::Malformed, &p("mergedAt"), "not a UTC time"),
                },
            },
            title,
        }),
        ("MERGED", ..) => bad(GapKind::MissingField, at, "merged, without its merge"),
        _ => bad(
            GapKind::Malformed,
            &p("state"),
            "not OPEN, MERGED or CLOSED",
        ),
    }
}

fn closing_reference(v: &Value, at: &str) -> Got<Link> {
    let f = object(v, at, &["id", "number", "repository", "url"])?;
    let r = object(f[2], &format!("{at}.repository"), &["id", "name", "owner"])?;
    string(r[0], &format!("{at}.repository.id"))?;
    string(r[1], &format!("{at}.repository.name"))?;
    let o = object(r[2], &format!("{at}.repository.owner"), &["id", "login"])?;
    string(o[0], &format!("{at}.repository.owner.id"))?;
    string(o[1], &format!("{at}.repository.owner.login"))?;
    string(f[3], &format!("{at}.url"))?;
    Ok(Link {
        number: number(f[1], &format!("{at}.number"))?,
        id: non_empty(f[0], &format!("{at}.id"))?,
    })
}

fn check(v: &Value, at: &str) -> Got<Check> {
    let f = object(v, at, &["bucket", "name"])?;
    let result = match string(f[0], &format!("{at}.bucket"))? {
        "pass" => CheckResult::Pass,
        "fail" => CheckResult::Fail,
        "pending" => CheckResult::Pending,
        "skipping" => CheckResult::Skipping,
        "cancel" => CheckResult::Cancel,
        _ => {
            return bad(
                GapKind::Malformed,
                &format!("{at}.bucket"),
                "not one of gh's buckets",
            );
        }
    };
    Ok(Check {
        name: non_empty(f[1], &format!("{at}.name"))?,
        result,
    })
}

fn on_base_of(v: &Value) -> Got<bool> {
    let f = object(v, "", &["status", "behind_by"])?;
    let behind = count(f[1], ".behind_by")?;
    match (string(f[0], ".status")?, behind) {
        ("ahead" | "identical", 0) => Ok(true),
        ("ahead" | "identical", _) => bad(GapKind::Malformed, "", "on its base, yet behind it"),
        ("behind" | "diverged", _) => Ok(false),
        _ => bad(
            GapKind::Malformed,
            ".status",
            "not one of GitHub's compare states",
        ),
    }
}

fn batch_of(v: &Value, prs: &[MergedPr]) -> Got<Vec<Got<bool>>> {
    let Value::Object(root) = v else {
        return bad(GapKind::WrongType, "", "not an object");
    };
    let has_errors = root.contains_key("errors");
    let top = object(
        v,
        "",
        if has_errors {
            &["data", "errors"]
        } else {
            &["data"]
        },
    )?;
    if has_errors && !matches!(top[1], Value::Array(errors) if errors.is_empty()) {
        return bad(GapKind::Malformed, ".errors", "GraphQL reported errors");
    }
    let data = object(top[0], ".data", &["repository"])?;
    let Value::Object(repo) = data[0] else {
        return bad(GapKind::WrongType, ".data.repository", "not an object");
    };
    let aliases: Vec<_> = (0..prs.len()).map(|i| format!("r{i}")).collect();
    if repo.keys().any(|k| !aliases.contains(k)) {
        return bad(
            GapKind::Malformed,
            ".data.repository",
            "an unexpected alias",
        );
    }
    Ok(prs
        .iter()
        .zip(aliases)
        .map(|(pr, alias)| {
            let at = format!(".data.repository.{alias}");
            match repo.get(&alias) {
                Some(value) => ancestry_of(value, &at, &pr.merge_commit),
                None => bad(GapKind::MissingField, &at, "missing"),
            }
        })
        .collect())
}

fn ancestry_of(v: &Value, at: &str, merge: &Commit) -> Got<bool> {
    let f = object(v, at, &["target", "comparison"])?;
    let oid = |v, at: &str| -> Got<Commit> {
        let f = object(v, at, &["oid"])?;
        Commit::parse(string(f[0], at)?).ok_or(Bad {
            gap: GapKind::Malformed,
            at: at.to_owned(),
            what: "not a full commit OID",
        })
    };
    let target = oid(f[0], &format!("{at}.target"))?;
    let c = object(
        f[1],
        &format!("{at}.comparison"),
        &["status", "aheadBy", "behindBy", "baseTarget", "headTarget"],
    )?;
    let base = oid(c[3], &format!("{at}.comparison.baseTarget"))?;
    let head = oid(c[4], &format!("{at}.comparison.headTarget"))?;
    if base != target || &head != merge {
        return bad(
            GapKind::Malformed,
            at,
            "comparison targets do not match the requested ancestry",
        );
    }
    let ahead = count(c[1], &format!("{at}.comparison.aheadBy"))?;
    let behind = count(c[2], &format!("{at}.comparison.behindBy"))?;
    if ahead > i32::MAX as u64 || behind > i32::MAX as u64 {
        return bad(
            GapKind::Malformed,
            at,
            "comparison count exceeds a GraphQL Int",
        );
    }
    match (
        string(c[0], &format!("{at}.comparison.status"))?,
        ahead,
        behind,
        base == head,
    ) {
        ("IDENTICAL", 0, 0, true) | ("BEHIND", 0, 1.., false) => Ok(true),
        ("AHEAD", 1.., 0, false) | ("DIVERGED", 1.., 1.., false) => Ok(false),
        _ => bad(
            GapKind::Malformed,
            at,
            "inconsistent comparison status, counts or targets",
        ),
    }
}

fn time(s: &str) -> Option<Timestamp> {
    let b = s.as_bytes();
    let shape = b.len() == 20
        && b.iter().enumerate().all(|(i, c)| match i {
            4 | 7 => *c == b'-',
            10 => *c == b'T',
            13 | 16 => *c == b':',
            19 => *c == b'Z',
            _ => c.is_ascii_digit(),
        });
    if !shape {
        return None;
    }
    let n = |r: std::ops::Range<usize>| s[r].parse::<i64>().ok();
    let (y, m, d) = (n(0..4)?, n(5..7)?, n(8..10)?);
    let (h, min, sec) = (n(11..13)?, n(14..16)?, n(17..19)?);
    let leap = (y % 4 == 0 && y % 100 != 0) || y % 400 == 0;
    let days_in = [
        31,
        if leap { 29 } else { 28 },
        31,
        30,
        31,
        30,
        31,
        31,
        30,
        31,
        30,
        31,
    ];
    if !(1..=12).contains(&m) || d < 1 || d > days_in[usize::try_from(m - 1).ok()?] {
        return None;
    }
    if h > 23 || min > 59 || sec > 59 {
        return None;
    }
    let (y, m) = if m <= 2 { (y - 1, m + 9) } else { (y, m - 3) };
    let era = y.div_euclid(400);
    let yoe = y - era * 400;
    let doy = (153 * m + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    let days = era * 146_097 + doe - 719_468;
    Some(Timestamp(
        ((days * 24 + h) * 60 + min) * 60_000 + sec * 1000,
    ))
}

#[path = "fleets_fast.rs"]
pub(crate) mod fast;

#[cfg(test)]
mod tests {
    use super::*;

    fn tree(text: &str) -> Value {
        crate::json_once::parse(text.as_bytes(), false).expect("JSON")
    }

    #[test]
    fn a_branch_is_a_plain_name() {
        let long = "a".repeat(300);
        for good in [
            "main",
            "release-0.0.3",
            "room/syn-a1-0001",
            "a_b.c",
            "x/y/z",
            long.as_str(),
        ] {
            assert!(is_branch(good), "{good}");
        }
        for name in [
            "", "/main", "main/", "a//b", ".hidden", "-x", "a/.b", "a..b", "a b", "a?b", "a#b",
            "a%2e", "a~1", "a^", "a:b", "ü",
        ] {
            assert!(!is_branch(name), "{name:?}");
        }
    }

    #[test]
    fn the_version_is_only_a_recognised_one() {
        for (out, want) in [
            (
                "gh version 2.100.0 (2026-09-03)\nhttps://example.invalid/x\n",
                Some("2.100.0"),
            ),
            ("gh version 2.101.3 (2026-12-01)", Some("2.101.3")),
            ("gh version 2.100 (2026-09-03)", None),
            ("gh version v2.100.0 (2026-09-03)", None),
            ("gh version 2.100.0", Some("2.100.0")),
            (
                "gh version 2.100.0\nhttps://example.invalid/x\n",
                Some("2.100.0"),
            ),
            ("gh version 2.100.0 ", None),
            ("gh version 2.100.0 (", None),
            ("gh version 2.100.0 (2026-9-3)", None),
            ("gh version 2.100.0-rc1 (2026-09-03)", None),
            ("synthetic", None),
            ("", None),
        ] {
            assert_eq!(
                version_of(out.as_bytes()).as_ref().map(NonEmpty::as_str),
                want,
                "{out:?}"
            );
        }
        assert_eq!(version_of(&[0xff, 0xfe]), None);
    }

    #[test]
    fn a_time_is_gh_s_utc_form() {
        assert_eq!(time("1970-01-01T00:00:00Z"), Some(Timestamp(0)));
        assert_eq!(
            time("2026-10-30T18:30:00Z"),
            Some(Timestamp(1_793_385_000_000))
        );
        assert_eq!(
            time("2026-10-31T09:00:00Z"),
            Some(Timestamp(1_793_437_200_000))
        );
        assert_eq!(
            time("2024-02-29T23:59:59Z"),
            Some(Timestamp(1_709_251_199_000))
        );
        for t in [
            "2026-10-30T18:30:00.000Z",
            "2026-10-30T18:30:00+00:00",
            "2026-10-30 18:30:00Z",
            "2026-13-01T00:00:00Z",
            "2025-02-29T00:00:00Z",
            "2026-10-30T24:00:00Z",
            "2026-10-32T00:00:00Z",
            "",
        ] {
            assert_eq!(time(t), None, "{t}");
        }
    }

    #[test]
    fn a_reader_takes_only_the_exact_shape() {
        assert!(crate::json_once::parse(br#"{"a": 1, "a": 1}"#, false).is_err());
        assert!(
            crate::json_once::parse(
                br#"[{"bucket": "pass", "bucket": "pass", "name": "x"}]"#,
                false,
            )
            .is_err()
        );
        let good = r#"[{"bucket": "pass", "name": "syn-build"}, {"bucket": "cancel", "name": "syn-test"}]"#;
        assert_eq!(list(&tree(good), "", check).map(|c| c.len()), Ok(2));
        for (text, gap) in [
            (r#"{"bucket": "pass", "name": "x"}"#, GapKind::WrongType),
            (r#"[["pass", "x"]]"#, GapKind::WrongType),
            (r#"[{"bucket": "pass"}]"#, GapKind::MissingField),
            (
                r#"[{"bucket": "pass", "name": "x", "state": "SUCCESS"}]"#,
                GapKind::Malformed,
            ),
            (r#"[{"bucket": "PASS", "name": "x"}]"#, GapKind::Malformed),
            (
                r#"[{"bucket": {"pass": null}, "name": "x"}]"#,
                GapKind::WrongType,
            ),
            (r#"[{"bucket": "pass", "name": ""}]"#, GapKind::Malformed),
            (r#"[{"bucket": "pass", "name": 1}]"#, GapKind::WrongType),
        ] {
            assert_eq!(
                list(&tree(text), "", check).map_err(|b| b.gap),
                Err(gap),
                "{text}"
            );
        }
        for (text, gap) in [
            (
                r#"{"status": "identical", "behind_by": 1.0}"#,
                GapKind::WrongType,
            ),
            (
                r#"{"status": "identical", "behind_by": "0"}"#,
                GapKind::WrongType,
            ),
            (
                r#"{"status": "identical", "behind_by": true}"#,
                GapKind::WrongType,
            ),
            (
                r#"{"status": "identical", "behind_by": -1}"#,
                GapKind::Malformed,
            ),
            (
                r#"{"status": "identical", "behind_by": 1}"#,
                GapKind::Malformed,
            ),
            (
                r#"{"status": "IDENTICAL", "behind_by": 0}"#,
                GapKind::Malformed,
            ),
            (r#"{"status": "identical"}"#, GapKind::MissingField),
            (r#"{"status": null, "behind_by": 0}"#, GapKind::WrongType),
            (r#"["identical", 0]"#, GapKind::WrongType),
        ] {
            assert_eq!(
                on_base_of(&tree(text)).map_err(|b| b.gap),
                Err(gap),
                "{text}"
            );
        }
        for (text, want) in [
            (r#"{"status": "identical", "behind_by": 0}"#, true),
            (r#"{"behind_by": 0, "status": "ahead"}"#, true),
            (r#"{"status": "behind", "behind_by": 3}"#, false),
            (r#"{"status": "diverged", "behind_by": 2}"#, false),
        ] {
            assert_eq!(on_base_of(&tree(text)), Ok(want), "{text}");
        }
        for (text, ok) in [
            (r#"{"nameWithOwner": "syn-owner/syn-repo"}"#, true),
            (r#"{"nameWithOwner": "syn-repo"}"#, false),
            (r#"{"nameWithOwner": "/syn-repo"}"#, false),
            (r#"{"nameWithOwner": "syn-owner/"}"#, false),
            (r#"{"nameWithOwner": "a/b/c"}"#, false),
            (
                r#"{"nameWithOwner": "syn-owner/syn-repo", "name": "syn-repo"}"#,
                false,
            ),
            (r#"{"name": "syn-repo"}"#, false),
        ] {
            assert_eq!(repository_of(&tree(text)).is_ok(), ok, "{text}");
        }
        assert_eq!(
            repository_of(&tree(r#"{"nameWithOwner": "syn-owner/syn-repo"}"#))
                .map(|r| r.name.as_str().to_owned()),
            Ok("syn-repo".to_owned())
        );
    }

    fn pr(fields: &str) -> String {
        format!(
            r#"[{{"title":"Synthetic stock work", "baseRefName": "main", "closingIssuesReferences": [], "headRefName": "room/syn-a",
            "headRefOid": "{}", "isDraft": false, "number": 5{fields}}}]"#,
            "1".repeat(40)
        )
    }

    #[test]
    fn a_pull_request_row_is_open_merged_or_closed_exactly() {
        let ok = |t: &str| list(&tree(t), "", pr_row);
        let merge = format!(r#"{{"oid": "{}"}}"#, "2".repeat(40));
        assert!(matches!(
            ok(&pr(
                r#", "mergeCommit": null, "mergedAt": null, "state": "OPEN""#
            ))
            .as_deref(),
            Ok([PrRow::Open(_)])
        ));
        assert!(matches!(
            ok(&pr(&format!(
                r#", "mergeCommit": {merge}, "mergedAt": "2026-10-30T18:30:00Z", "state": "MERGED""#
            )))
            .as_deref(),
            Ok([PrRow::Merged {
                merged_at: Timestamp(1_793_385_000_000),
                ..
            }])
        ));
        assert!(matches!(
            ok(&pr(
                r#", "mergeCommit": null, "mergedAt": null, "state": "CLOSED""#
            ))
            .as_deref(),
            Ok([PrRow::Closed { .. }])
        ));
        for (fields, gap) in [
            (
                format!(r#", "mergeCommit": {merge}, "mergedAt": null, "state": "OPEN""#),
                GapKind::Malformed,
            ),
            (
                r#", "mergeCommit": null, "mergedAt": null, "state": "MERGED""#.to_owned(),
                GapKind::MissingField,
            ),
            (
                format!(r#", "mergeCommit": {merge}, "mergedAt": "2026-10-30", "state": "MERGED""#),
                GapKind::Malformed,
            ),
            (
                r#", "mergeCommit": null, "mergedAt": null, "state": "open""#.to_owned(),
                GapKind::Malformed,
            ),
            (
                r#", "mergeCommit": null, "mergedAt": null, "state": "DRAFT""#.to_owned(),
                GapKind::Malformed,
            ),
            (
                r#", "mergeCommit": null, "mergedAt": null"#.to_owned(),
                GapKind::MissingField,
            ),
            (
                r#", "mergeCommit": null, "mergedAt": null, "state": "OPEN", "unexpected": "x""#
                    .to_owned(),
                GapKind::Malformed,
            ),
        ] {
            assert_eq!(
                ok(&pr(&fields)).map(|_| ()).map_err(|b| b.gap),
                Err(gap),
                "{fields}"
            );
        }
    }
    fn page_refs(argv: &[String]) -> Vec<&str> {
        argv.iter().map(String::as_str).collect()
    }

    #[test]
    fn al1_pr_title_read_is_exactly_the_approved_field_expansion() {
        let ok = |query: &str, owner: &str, name: &str, after: Option<&str>| {
            allows(&page_refs(&page_argv(query, owner, name, after)))
        };
        assert!(
            ok(PR_QUERY, "syn-owner", "syn-repo", None),
            "AL1 title-bearing list must be allowlisted"
        );
        assert!(ok(ISSUE_QUERY, "syn-owner", "syn-repo", None));
        assert!(ok(PR_QUERY, "A", "b.c_d-e", Some("Ab+/=_.-9")));
        assert!(ok(
            ISSUE_QUERY,
            &"a".repeat(39),
            &"b".repeat(100),
            Some(&"c".repeat(400))
        ));
        let query = format!("query={ISSUE_QUERY}");
        assert_eq!(
            page_refs(&page_argv(ISSUE_QUERY, "o", "n", None)),
            [
                "api",
                "graphql",
                "-f",
                query.as_str(),
                "-F",
                "owner=o",
                "-F",
                "name=n"
            ]
        );
        assert_eq!(
            page_refs(&page_argv(PR_QUERY, "o", "n", Some("abc")))
                .last()
                .copied(),
            Some("after=abc")
        );
        assert!(!allows(&[
            "pr", "list", "--state", "all", "--limit", "1000", "--json", PR_FIELDS,
        ]));
        assert!(!allows(&[
            "issue",
            "list",
            "--state",
            "all",
            "--limit",
            "1000",
            "--json",
            "blockedBy,body,id,labels,milestone,number,state,subIssues,title",
        ]));
        for query in [
            PR_QUERY.replacen(" title ", " ", 1),
            PR_QUERY.replacen("first:100", "first:1000", 1),
            ISSUE_QUERY.replacen("first:100", "first:1000", 1),
        ] {
            assert!(!ok(&query, "syn-owner", "syn-repo", None), "{query}");
        }
        assert!(!ok(PR_QUERY, "-syn", "repo", None));
        assert!(!ok(PR_QUERY, "syn_owner", "repo", None));
        assert!(!ok(PR_QUERY, "syn", "..", None));
        assert!(!ok(PR_QUERY, "syn", ".", None));
        assert!(!ok(PR_QUERY, &"a".repeat(40), "b", None));
        assert!(!ok(PR_QUERY, "a", &"b".repeat(101), None));
        assert!(!ok(PR_QUERY, "syn-owner", "syn-repo", Some("")));
        assert!(!ok(PR_QUERY, "syn-owner", "syn-repo", Some("has space")));
        assert!(!ok(PR_QUERY, "syn-owner", "syn-repo", Some("bad?")));
        assert!(!ok(
            PR_QUERY,
            "syn-owner",
            "syn-repo",
            Some(&"a".repeat(401))
        ));
        for suffix in ["--web", "--method", "POST"] {
            let mut wrong = page_argv(PR_QUERY, "syn-owner", "syn-repo", None);
            wrong.push(suffix.to_owned());
            assert!(!allows(&page_refs(&wrong)), "{suffix}");
        }
        let head = "ab".repeat(20);
        assert!(allows(&page_refs(&batch_args(&[("main", head.as_str())]))));
    }

    fn repo_json(name: &str) -> Vec<u8> {
        serde_json::to_vec(&serde_json::json!({"nameWithOwner": name})).unwrap()
    }

    fn issue_page(
        number: u64,
        has_next: bool,
        cursor: Option<&str>,
        label_next: bool,
        links_next: bool,
    ) -> Vec<u8> {
        let cursor = match cursor {
            Some(cursor) => Value::String(cursor.to_owned()),
            None => Value::Null,
        };
        serde_json::to_vec(&serde_json::json!({
            "data": {"repository": {"issues": {
                "pageInfo": {"hasNextPage": has_next, "endCursor": cursor},
                "nodes": [{
                    "blockedBy": {
                        "nodes": [],
                        "pageInfo": {"hasNextPage": links_next},
                        "totalCount": 0
                    },
                    "body": "b",
                    "id": format!("I_{number}"),
                    "labels": {
                        "nodes": [{"color": "c", "description": "d", "id": "L", "name": "p1"}],
                        "pageInfo": {"hasNextPage": label_next}
                    },
                    "milestone": Value::Null,
                    "number": number,
                    "state": "OPEN",
                    "subIssues": {
                        "nodes": [],
                        "pageInfo": {"hasNextPage": false},
                        "totalCount": 0
                    },
                    "title": "T"
                }]
            }}}
        }))
        .unwrap()
    }

    fn pr_page(nested_next: bool) -> Vec<u8> {
        serde_json::to_vec(&serde_json::json!({
            "data": {"repository": {"pullRequests": {
                "pageInfo": {"hasNextPage": false, "endCursor": Value::Null},
                "nodes": [{
                    "baseRefName": "main",
                    "closingIssuesReferences": {
                        "nodes": [{
                            "id": "I_1",
                            "number": 1,
                            "repository": {"id": "R", "name": "n", "owner": {"id": "O", "login": "l"}},
                            "url": "u"
                        }],
                        "pageInfo": {"hasNextPage": nested_next}
                    },
                    "headRefName": "room/x",
                    "headRefOid": "a".repeat(40),
                    "isDraft": false,
                    "mergeCommit": Value::Null,
                    "mergedAt": Value::Null,
                    "number": 5,
                    "state": "OPEN",
                    "title": "PR"
                }]
            }}}
        }))
        .unwrap()
    }

    fn script(
        answers: Vec<Result<Vec<u8>, SourceError>>,
    ) -> (
        GitHubFleets,
        std::sync::Arc<std::sync::Mutex<Vec<Vec<String>>>>,
    ) {
        let answers = std::sync::Arc::new(answers);
        let n = std::sync::Arc::new(std::sync::atomic::AtomicUsize::new(0));
        let seen = std::sync::Arc::new(std::sync::Mutex::new(Vec::new()));
        let seen_run = std::sync::Arc::clone(&seen);
        let fleets = GitHubFleets::with_executor(process::Executor::supplied(std::sync::Arc::new(
            move |call, _| {
                seen_run.lock().expect("argv").push(call.argv().to_vec());
                let i = n.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
                match answers.get(i) {
                    Some(Ok(bytes)) => Ok(bytes.clone()),
                    Some(Err(err)) => Err(err.clone()),
                    None => Err(SourceError::CommandFailed {
                        exit_code: Some(1),
                        detail: "no scripted answer".to_owned(),
                    }),
                }
            },
        )));
        (fleets, seen)
    }

    #[test]
    fn a_paged_inventory_is_complete_at_any_length_and_fails_closed() {
        let deadline = std::time::Instant::now() + std::time::Duration::from_secs(30);
        let (fleets, seen) = script(vec![
            Ok(repo_json("syn-owner/syn-repo")),
            Ok(issue_page(1, true, Some("Ab+/=_.-9"), false, false)),
            Ok(issue_page(2, false, None, false, false)),
        ]);
        let got = fleets.issues(deadline).expect("two pages");
        assert!(!got.cut_short);
        assert_eq!(
            got.rows
                .iter()
                .map(|row| row.number.get())
                .collect::<Vec<_>>(),
            [1, 2]
        );
        assert_eq!(got.rows[0].labels[0].as_str(), "p1");
        let seen = seen.lock().expect("argv");
        assert_eq!(
            seen[0].iter().map(String::as_str).collect::<Vec<_>>(),
            ["repo", "view", "--json", "nameWithOwner"]
        );
        assert!(seen[1].iter().all(|arg| !arg.starts_with("after=")));
        assert_eq!(seen[2].last().map(String::as_str), Some("after=Ab+/=_.-9"));
        drop(seen);
        assert!(!listed((0..1001).collect::<Vec<u16>>()).cut_short);

        let err = script(vec![
            Ok(repo_json("syn-owner/syn-repo")),
            Ok(issue_page(1, true, Some("c1"), false, false)),
            Ok(issue_page(2, false, None, true, false)),
        ])
        .0
        .issues(deadline)
        .expect_err("nested labels");
        assert_eq!(err.gap, GapKind::Malformed);
        assert!(err.reason.as_str().contains("a further page"));

        let err = script(vec![
            Ok(repo_json("syn-owner/syn-repo")),
            Ok(issue_page(1, false, None, false, true)),
        ])
        .0
        .issues(deadline)
        .expect_err("nested blockers");
        assert!(err.reason.as_str().contains("a further page"));

        let err = script(vec![
            Ok(repo_json("syn-owner/syn-repo")),
            Ok(issue_page(1, true, Some("same"), false, false)),
            Ok(issue_page(2, true, Some("same"), false, false)),
        ])
        .0
        .issues(deadline)
        .expect_err("repeated cursor");
        assert_eq!(err.gap, GapKind::Malformed);
        assert!(err.reason.as_str().contains("repeated"));

        let (fleets, seen) = script(vec![
            Ok(repo_json("syn-owner/syn-repo")),
            Ok(issue_page(1, true, Some(""), false, false)),
        ]);
        assert!(fleets.issues(deadline).is_err());
        let seen = seen.lock().expect("argv");
        assert_eq!(seen.len(), 2);
        assert!(seen.iter().flatten().all(|arg| !arg.starts_with("after=")));
        drop(seen);

        let err = script(vec![
            Ok(repo_json("syn-owner/syn-repo")),
            Ok(issue_page(1, true, Some("c1"), false, false)),
            Err(SourceError::CommandFailed {
                exit_code: Some(2),
                detail: "nope".to_owned(),
            }),
        ])
        .0
        .issues(deadline)
        .expect_err("later page");
        assert_eq!(err.gap, GapKind::CommandFailed);

        assert_eq!(
            script(vec![
                Ok(repo_json("syn-owner/syn-repo")),
                Ok(b"[]".to_vec())
            ])
            .0
            .issues(deadline)
            .map(|_| ())
            .map_err(|err| err.gap),
            Err(GapKind::WrongType)
        );
        let missing = serde_json::to_vec(&serde_json::json!({
            "data": {"repository": {"issues": {"nodes": []}}}
        }))
        .unwrap();
        assert_eq!(
            script(vec![Ok(repo_json("syn-owner/syn-repo")), Ok(missing)])
                .0
                .issues(deadline)
                .map(|_| ())
                .map_err(|err| err.gap),
            Err(GapKind::MissingField)
        );
        let draft = String::from_utf8(issue_page(1, false, None, false, false))
            .unwrap()
            .replacen("\"OPEN\"", "\"DRAFT\"", 1);
        let err = script(vec![
            Ok(repo_json("syn-owner/syn-repo")),
            Ok(draft.into_bytes()),
        ])
        .0
        .issues(deadline)
        .expect_err("bad state");
        assert!(err.reason.as_str().contains("not OPEN or CLOSED"));

        let (fleets, seen) = script(vec![Ok(repo_json("syn-owner/.."))]);
        assert!(fleets.issues(deadline).is_err());
        assert_eq!(seen.lock().expect("argv").len(), 1);

        let got = script(vec![
            Ok(repo_json("syn-owner/syn-repo")),
            Ok(pr_page(false)),
        ])
        .0
        .stock_pull_requests(deadline)
        .expect("prs");
        assert!(!got.cut_short);
        assert!(matches!(got.rows[0].pr, PrRow::Open(_)));
        assert_eq!(
            script(vec![Ok(repo_json("syn-owner/syn-repo")), Ok(pr_page(true))])
                .0
                .stock_pull_requests(deadline)
                .map(|_| ())
                .map_err(|err| err.gap),
            Err(GapKind::Malformed)
        );
    }
    fn al1_pr_wire(extra: &str) -> String {
        pr(&format!(
            r#", "mergeCommit":null, "mergedAt":null, "state":"OPEN"{extra}"#
        ))
        .replacen(r#""title":"Synthetic stock work", "#, "", 1)
    }
    #[test]
    fn al1_pr_title_is_required_for_every_listed_row() {
        for state in ["OPEN", "MERGED", "CLOSED"] {
            let mut missing =
                al1_pr_wire("").replace("\"state\":\"OPEN\"", &format!("\"state\":\"{state}\""));
            if state == "MERGED" {
                missing = missing
                    .replace(
                        "\"mergeCommit\":null",
                        &format!("\"mergeCommit\":{{\"oid\":\"{}\"}}", "2".repeat(40)),
                    )
                    .replace("\"mergedAt\":null", "\"mergedAt\":\"2030-01-15T09:00:00Z\"");
            }
            let valid = missing.replacen('{', r#"{"title":"Synthetic stock work","#, 1);
            assert!(list(&tree(&valid), "", pr_row).is_ok());
            assert_eq!(
                list(&tree(&missing), "", pr_row).unwrap_err().gap,
                GapKind::MissingField,
                "missing title in {state}"
            );
        }
    }
    #[test]
    fn al1_pr_title_shape_is_strict_and_not_a_tagged_value() {
        let valid = al1_pr_wire(r#", "title":"Synthetic stock work""#);
        assert!(
            list(&tree(&valid), "", pr_row).is_ok(),
            "approved title-bearing shape must be accepted"
        );
        for title in [
            "null",
            "false",
            "12",
            "[]",
            r#"{}"#,
            r#"{"known":"synthetic-a"}"#,
            r#""""#,
        ] {
            let bad = al1_pr_wire(&format!(r#", "title":{title}"#));
            assert!(list(&tree(&bad), "", pr_row).is_err(), "accepted {bad}");
        }
        let extra = al1_pr_wire(r#", "title":"synthetic-a", "unexpected":"synthetic""#);
        assert!(list(&tree(&extra), "", pr_row).is_err());
        let duplicate = al1_pr_wire(r#", "title":"synthetic-a", "title":"synthetic-b""#);
        assert!(crate::json_once::parse(duplicate.as_bytes(), false).is_err());
    }

    #[test]
    fn fast_issue_reader_matches_strict_json_oracle_on_valid_and_malformed_inputs() {
        let valid_full = r#"[
            {
                "blockedBy":{"nodes":[{"id":"I_1","number":10,"state":"OPEN","title":"","url":""}],"totalCount":1},
                "body":"line1\n\"quoted\"",
                "id":"I_main",
                "labels":[{"color":"","description":"","id":"","name":"ready-for-agent"}],
                "milestone":{"description":"","dueOn":"2026-10-30T00:00:00Z","number":1,"title":""},
                "number":1,
                "state":"OPEN",
                "subIssues":{"nodes":[],"totalCount":0},
                "title":""
            },
            {
                "\u0062lockedBy":{"nodes":[],"totalCount":18446744073709551615},
                "body":"",
                "id":"I_closed",
                "labels":[],
                "milestone":null,
                "number":18446744073709551615,
                "state":"CLOSED",
                "subIssues":{"nodes":[],"totalCount":0},
                "title":"escaped \u0074itle"
            }
        ]"#;
        let cases = [
            "[]".to_owned(),
            valid_full.to_owned(),
            valid_full.replace("\"OPEN\"", "\"DRAFT\""),
            valid_full.replace("\"number\":1,", "\"number\":0,"),
            valid_full.replace("\"number\":1,", "\"number\":-1,"),
            valid_full.replace("\"number\":1,", "\"number\":1.0,"),
            valid_full.replace("\"totalCount\":1", "\"totalCount\":-1"),
            valid_full.replace("\"id\":\"I_main\",", "\"id\":\"\","),
            valid_full.replace("\"name\":\"ready-for-agent\"", "\"name\":\"\""),
            valid_full.replace("\"title\":\"\"", "\"title\":\"\", \"title\":\"dup\""),
            valid_full.replace("\"title\":\"\"", "\"title\":\"\", \"extra\":1"),
            valid_full.replace("\"milestone\":null,", ""),
            format!("{valid_full} trailing"),
            "{}".to_owned(),
            "not json".to_owned(),
        ];
        for raw in &cases {
            let bytes = raw.as_bytes();
            let old = parse_with_strict_json(bytes, "gh issue list", |v| list(v, "", issue_row));
            let new = parse_issues(bytes);
            assert_eq!(new, old, "mismatch on {raw}");
            assert_eq!(
                fast::parse_issues(bytes).ok(),
                old.ok(),
                "fast path diverged on {raw}"
            );
        }
    }

    #[test]
    fn fast_pr_and_checks_readers_match_strict_json_oracle() {
        let oid_a = "a".repeat(40);
        let oid_b = "b".repeat(40);
        let valid_prs = format!(
            r#"[
                {{"baseRefName":"main","closingIssuesReferences":[{{"id":"I_1","number":1,"repository":{{"id":"R","name":"n","owner":{{"id":"O","login":"l"}}}},"url":""}}],"headRefName":"room/a","headRefOid":"{oid_a}","isDraft":true,"mergeCommit":null,"mergedAt":null,"number":1,"state":"OPEN","title":"Open PR"}},
                {{"baseRefName":"main","closingIssuesReferences":[],"headRefName":"room/b","headRefOid":"{oid_a}","isDraft":false,"mergeCommit":{{"oid":"{oid_b}"}},"mergedAt":"2026-10-30T18:30:00Z","number":2,"state":"MERGED","title":"Merged PR"}},
                {{"\u0062aseRefName":"","closingIssuesReferences":[],"headRefName":"","headRefOid":"not-a-commit","isDraft":false,"mergeCommit":null,"mergedAt":null,"number":3,"state":"CLOSED","title":"Closed PR"}}
            ]"#
        );
        let pr_cases = [
            "[]".to_owned(),
            valid_prs.clone(),
            valid_prs.replace("\"state\":\"CLOSED\"", "\"state\":\"OPEN\""),
            valid_prs.replace("\"mergedAt\":null", "\"mergedAt\":\"2026-10-30T18:30:00Z\""),
            valid_prs.replace(
                &format!(r#""mergeCommit":{{"oid":"{oid_b}"}}"#),
                r#""mergeCommit":null"#,
            ),
            valid_prs.replace("2026-10-30T18:30:00Z", "1969-12-31T23:59:59Z"),
            valid_prs.replace("2026-10-30T18:30:00Z", "2025-02-29T00:00:00Z"),
            valid_prs.replace("\"title\":\"Open PR\"", "\"title\":\"\""),
            valid_prs.replace(
                "\"title\":\"Open PR\"",
                "\"title\":\"Open PR\",\"title\":\"dup\"",
            ),
            valid_prs.replace("\"login\":\"l\"", "\"login\":\"l\",\"extra\":true"),
            valid_prs.replace("\"isDraft\":true", "\"isDraft\":1"),
            format!("{valid_prs}[]"),
        ];
        for raw in &pr_cases {
            let bytes = raw.as_bytes();
            let old = parse_with_strict_json(bytes, "gh pr list", |v| list(v, "", stock_pr_row));
            let new = parse_stock_prs(bytes);
            assert_eq!(new, old, "PR mismatch on {raw}");
            assert_eq!(
                fast::parse_stock_prs(bytes).ok(),
                old.ok(),
                "fast PR path diverged on {raw}"
            );
        }

        let check_cases = [
            "[]",
            r#"[{"bucket":"pass","name":"a"},{"bucket":"fail","name":"b"},{"bucket":"pending","name":"c"},{"bucket":"skipping","name":"d"},{"\u0062ucket":"cancel","name":"e"}]"#,
            r#"[{"bucket":"PASS","name":"a"}]"#,
            r#"[{"bucket":"pass","name":""}]"#,
            r#"[{"bucket":"pass","name":"a","bucket":"pass"}]"#,
            r#"[{"bucket":"pass","name":"a","extra":1}]"#,
            r#"[{"bucket":"pass"}]"#,
            "{}",
        ];
        for raw in check_cases {
            let bytes = raw.as_bytes();
            let old = parse_with_strict_json(bytes, "gh pr checks 1", |v| list(v, "", check));
            let new = parse_checks(bytes, "gh pr checks 1");
            assert_eq!(new, old, "checks mismatch on {raw}");
            assert_eq!(
                fast::parse_checks(bytes).ok(),
                old.ok(),
                "fast checks path diverged on {raw}"
            );
        }

        let comment_cases = [
            "[]",
            r#"["", "hello\nworld", "escaped \u0021"]"#,
            r#"[1]"#,
            r#"[{"a":1,"a":2}]"#,
            "not json",
        ];
        for raw in comment_cases {
            let bytes = raw.as_bytes();
            let old = parse_with_strict_json(bytes, "gh pr view 1's comments", |v| {
                list(v, "", |v, at| string(v, at).map(str::to_owned))
            });
            let new = parse_comments(bytes, "gh pr view 1's comments");
            assert_eq!(new, old, "comments mismatch on {raw}");
        }
    }

    #[test]
    fn a_partial_read_fails_closed_and_a_retry_reads_the_whole_answer() {
        let oid = "a".repeat(40);
        let issues = br#"[{"blockedBy":{"nodes":[],"totalCount":0},"body":"b","id":"I_0","labels":[],"milestone":null,"number":1,"state":"OPEN","subIssues":{"nodes":[],"totalCount":0},"title":"T"}]"#.to_vec();
        let prs = format!(
            r#"[{{"baseRefName":"main","closingIssuesReferences":[],"headRefName":"room/x","headRefOid":"{oid}","isDraft":false,"mergeCommit":null,"mergedAt":null,"number":5,"state":"OPEN","title":"PR"}}]"#
        )
        .into_bytes();
        let checks = br#"[{"bucket":"pass","name":"ci"}]"#.to_vec();
        let whole_issues = parse_issues(&issues).expect("whole issue answer");
        let whole_prs = parse_stock_prs(&prs).expect("whole PR answer");
        let whole_checks = parse_checks(&checks, "gh pr checks 1").expect("whole checks answer");
        assert_eq!(
            (whole_issues.len(), whole_prs.len(), whole_checks.len()),
            (1, 1, 1)
        );
        let malformed = |read: &str| {
            failed(
                GapKind::Malformed,
                format!("{read} printed something that isn't one JSON value with each key once"),
            )
        };
        for cut in 0..issues.len() {
            assert_eq!(
                parse_issues(&issues[..cut]),
                Err(malformed("gh issue list")),
                "cut {cut}"
            );
            assert_eq!(
                parse_issues(&issues).as_ref(),
                Ok(&whole_issues),
                "retry after {cut}"
            );
        }
        for cut in 0..prs.len() {
            assert_eq!(
                parse_stock_prs(&prs[..cut]),
                Err(malformed("gh pr list")),
                "cut {cut}"
            );
            assert_eq!(
                parse_stock_prs(&prs).as_ref(),
                Ok(&whole_prs),
                "retry after {cut}"
            );
        }
        for cut in 0..checks.len() {
            assert_eq!(
                parse_checks(&checks[..cut], "gh pr checks 1"),
                Err(malformed("gh pr checks 1")),
                "cut {cut}"
            );
            assert_eq!(
                parse_checks(&checks, "gh pr checks 1").as_ref(),
                Ok(&whole_checks),
                "retry after {cut}"
            );
        }
    }

    #[test]
    fn fast_readers_match_oracle_across_deterministic_mutations() {
        let oid_a = "a".repeat(40);
        let oid_b = "b".repeat(40);
        let issue_seed = br#"[{"blockedBy":{"nodes":[{"id":"I_1","number":2,"state":"OPEN","title":"t","url":"u"}],"totalCount":1},"body":"b\n\"q\"","id":"I_0","labels":[{"color":"c","description":"d","id":"L","name":"p1"}],"milestone":{"description":"d","dueOn":null,"number":1,"title":"m"},"number":1,"state":"OPEN","subIssues":{"nodes":[],"totalCount":0},"title":"T"}]"#;
        let pr_seed = format!(
            r#"[{{"baseRefName":"main","closingIssuesReferences":[{{"id":"I_1","number":1,"repository":{{"id":"R","name":"n","owner":{{"id":"O","login":"l"}}}},"url":"u"}}],"headRefName":"room/x","headRefOid":"{oid_a}","isDraft":false,"mergeCommit":{{"oid":"{oid_b}"}},"mergedAt":"2026-10-30T18:30:00Z","number":5,"state":"MERGED","title":"PR"}},{{"baseRefName":"","closingIssuesReferences":[],"headRefName":"","headRefOid":"bad","isDraft":true,"mergeCommit":null,"mergedAt":null,"number":6,"state":"CLOSED","title":"C"}}]"#
        )
        .into_bytes();
        let check_seed = br#"[{"bucket":"pass","name":"ci"},{"bucket":"pending","name":"lint"}]"#;

        let mut rng = 0x5eed_cafe_1234_5678u64;
        let mut next = || {
            rng ^= rng << 13;
            rng ^= rng >> 7;
            rng ^= rng << 17;
            rng
        };
        let alphabet: &[u8] = b"0123456789\"{},:[]\\u0062nulltruefalse-OPENCLOSEDMRG";

        let mutate = |seed: &[u8], next: &mut dyn FnMut() -> u64| -> Vec<u8> {
            let mut buf = seed.to_vec();
            let edits = (next() % 4) as usize + 1;
            for _ in 0..edits {
                if buf.is_empty() {
                    break;
                }
                let pos = (next() as usize) % buf.len();
                match next() % 4 {
                    0 => buf[pos] = alphabet[(next() as usize) % alphabet.len()],
                    1 => {
                        buf.remove(pos);
                    }
                    2 => buf.insert(pos, alphabet[(next() as usize) % alphabet.len()]),
                    _ => buf.truncate(pos),
                }
            }
            buf
        };

        for _ in 0..600 {
            let bytes = mutate(issue_seed, &mut next);
            let old = parse_with_strict_json(&bytes, "gh issue list", |v| list(v, "", issue_row));
            assert_eq!(parse_issues(&bytes), old);
            assert_eq!(fast::parse_issues(&bytes).ok(), old.ok());

            let bytes = mutate(&pr_seed, &mut next);
            let old = parse_with_strict_json(&bytes, "gh pr list", |v| list(v, "", stock_pr_row));
            assert_eq!(parse_stock_prs(&bytes), old);
            assert_eq!(fast::parse_stock_prs(&bytes).ok(), old.ok());

            let bytes = mutate(check_seed, &mut next);
            let old = parse_with_strict_json(&bytes, "gh pr checks 1", |v| list(v, "", check));
            assert_eq!(parse_checks(&bytes, "gh pr checks 1"), old);
            assert_eq!(fast::parse_checks(&bytes).ok(), old.ok());
        }
    }
}

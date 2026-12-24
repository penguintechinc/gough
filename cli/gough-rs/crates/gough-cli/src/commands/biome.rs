//! `gough biome ...` command handlers wired to `api-manager` `/api/v1/biomes/*`.

use clap::ArgMatches;
use gough_api::{Client, Method, Request};
use gough_core::{CoreError, Env, Writer};
use serde_json::{Map, Value, json};

use crate::cli::{BiomeCmd, FrontendMode, Global};
use crate::command_path;
use crate::commands::client::{build_client, run_async, unwrap_data};

/// Runs a `gough biome` subcommand or fails loudly if its server contract is pending.
pub(crate) fn run(
    cmd: &BiomeCmd,
    matches: &ArgMatches,
    global: &Global,
    env: &dyn Env,
    w: &mut Writer<'_>,
) -> Result<(), CoreError> {
    match cmd {
        BiomeCmd::List {
            kind,
            phase,
            workload,
        } => list(
            kind.as_deref(),
            phase.as_deref(),
            workload.as_deref(),
            global,
            env,
            w,
        ),
        BiomeCmd::Show {
            name,
            biome_version,
        } => show(name, biome_version.as_deref(), global, env, w),
        BiomeCmd::Deploy {
            name,
            node,
            frontend_mode,
            frontend_endpoint,
            frontend_interface,
            frontend_baseline,
        } => {
            frontend_mode.validate_endpoint(frontend_endpoint.as_deref())?;
            deploy(
                name,
                node,
                *frontend_mode,
                frontend_endpoint.as_deref(),
                frontend_interface.as_deref(),
                frontend_baseline.as_deref(),
                global,
                env,
                w,
            )
        }
        BiomeCmd::Upgrade { name, to } => upgrade(name, to, global, env, w),
        _ => Err(CoreError::NotImplemented {
            command: command_path(matches),
        }),
    }
}

fn list(
    kind: Option<&str>,
    phase: Option<&str>,
    workload: Option<&str>,
    global: &Global,
    env: &dyn Env,
    w: &mut Writer<'_>,
) -> Result<(), CoreError> {
    let client = build_client(global, env)?;
    let data = run_async(async {
        let mut req = Request::new(Method::GET, "/api/v1/biomes/");
        if let Some(k) = kind {
            req = req.query("biome_kind", k);
        }
        if let Some(p) = phase {
            req = req.query("phase", p);
        }
        if let Some(wl) = workload {
            req = req.query("workload_type", wl);
        }
        unwrap_data(client.send(req).await?)
    })?;
    let biomes = data
        .get("biomes")
        .and_then(Value::as_array)
        .cloned()
        .unwrap_or_default();
    if biomes.is_empty() && *w.format() == gough_core::OutputFormat::Table {
        return w.info("No biomes found");
    }
    let rows: Vec<Vec<String>> = biomes
        .iter()
        .map(|b| {
            vec![
                field_str(b, "id"),
                field_str(b, "name"),
                field_str(b, "version"),
                field_str(b, "biome_kind"),
                field_str(b, "phase"),
                field_str(b, "workload_type"),
            ]
        })
        .collect();
    w.table(
        &["ID", "NAME", "VERSION", "KIND", "PHASE", "WORKLOAD"],
        &rows,
    )
}

fn show(
    name: &str,
    version: Option<&str>,
    global: &Global,
    env: &dyn Env,
    w: &mut Writer<'_>,
) -> Result<(), CoreError> {
    let client = build_client(global, env)?;
    let biome = run_async(async {
        if let Ok(id) = name.parse::<u64>() {
            let req = Request::new(Method::GET, format!("/api/v1/biomes/{id}"));
            let data = unwrap_data(client.send(req).await?)?;
            return Ok(data.get("biome").cloned().unwrap_or(data));
        }
        resolve_biome_by_name(&client, name, version).await
    })?;
    w.object(&biome)
}

#[allow(clippy::too_many_arguments)]
fn deploy(
    name: &str,
    node: &str,
    frontend_mode: FrontendMode,
    frontend_endpoint: Option<&str>,
    frontend_interface: Option<&str>,
    frontend_baseline: Option<&str>,
    global: &Global,
    env: &dyn Env,
    w: &mut Writer<'_>,
) -> Result<(), CoreError> {
    let client = build_client(global, env)?;
    let mut params = Map::new();
    params.insert("instance_name".into(), Value::String(node.to_owned()));
    params.insert(
        "frontend_mode".into(),
        Value::String(frontend_mode_str(frontend_mode).to_owned()),
    );
    if let Some(ep) = frontend_endpoint {
        params.insert("frontend_endpoint".into(), Value::String(ep.to_owned()));
    }
    if let Some(iface) = frontend_interface {
        params.insert("frontend_interface".into(), Value::String(iface.to_owned()));
    }
    if let Some(base) = frontend_baseline {
        params.insert("frontend_baseline".into(), Value::String(base.to_owned()));
    }
    let body = json!({
        "biome": name,
        "params": params,
    });
    let data = run_async(async {
        let req = Request::new(Method::POST, "/api/v1/biomes/deploy").json(body);
        unwrap_data(client.send(req).await?)
    })?;
    w.object(&data)
}

fn upgrade(
    name: &str,
    to: &str,
    global: &Global,
    env: &dyn Env,
    w: &mut Writer<'_>,
) -> Result<(), CoreError> {
    let client = build_client(global, env)?;
    let data = run_async(async {
        let id = match name.parse::<u64>() {
            Ok(id) => id,
            Err(_) => {
                let biome = resolve_biome_by_name(&client, name, None).await?;
                biome
                    .get("id")
                    .and_then(Value::as_u64)
                    .ok_or_else(|| CoreError::Other(format!("biome {name:?} has no numeric id")))?
            }
        };
        let req = Request::new(Method::POST, format!("/api/v1/biomes/{id}/upgrade"))
            .json(json!({ "target_version": to }));
        unwrap_data(client.send(req).await?)
    })?;
    w.object(&data)
}

async fn resolve_biome_by_name(
    client: &Client,
    name: &str,
    version: Option<&str>,
) -> Result<Value, CoreError> {
    let req = Request::new(Method::GET, "/api/v1/biomes/").query("name_contains", name);
    let data = unwrap_data(client.send(req).await?)?;
    let biomes = data
        .get("biomes")
        .and_then(Value::as_array)
        .ok_or_else(|| CoreError::Other("unexpected biome list response".into()))?;
    biomes
        .iter()
        .find(|b| {
            let name_ok = b.get("name").and_then(Value::as_str) == Some(name);
            let ver_ok =
                version.is_none_or(|v| b.get("version").and_then(Value::as_str) == Some(v));
            name_ok && ver_ok
        })
        .cloned()
        .ok_or_else(|| CoreError::Other(format!("biome {name:?} not found")))
}

fn frontend_mode_str(mode: FrontendMode) -> &'static str {
    match mode {
        FrontendMode::KubeVip => "kube-vip",
        FrontendMode::External => "external",
        FrontendMode::None => "none",
    }
}

fn field_str(obj: &Value, key: &str) -> String {
    match obj.get(key) {
        Some(Value::String(s)) => s.clone(),
        Some(Value::Number(n)) => n.to_string(),
        Some(Value::Bool(b)) => b.to_string(),
        _ => "-".to_owned(),
    }
}

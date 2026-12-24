//! `gough cluster ...` command handlers wired to `api-manager` `/api/v1/clusters/*`.

use clap::ArgMatches;
use gough_api::{Method, Request};
use gough_core::{CoreError, Env, Writer};
use serde_json::{Value, json};

use crate::cli::{
    AdoptKind, ClusterCmd, Global, IdentityPlaneCmd, IdentityProvider, NetworkBaselineCmd,
};
use crate::command_path;
use crate::commands::client::{build_client, parse_kv_opts, run_async, unwrap_data};

const DEFAULT_CLUSTER_ID: &str = "default";

/// Runs a `gough cluster` subcommand or fails loudly if its server contract is pending.
pub(crate) fn run(
    cmd: &ClusterCmd,
    matches: &ArgMatches,
    global: &Global,
    env: &dyn Env,
    w: &mut Writer<'_>,
) -> Result<(), CoreError> {
    match cmd {
        ClusterCmd::Status => status(global, env, w),
        ClusterCmd::Adopt { kind, opts } => adopt(*kind, opts, global, env, w),
        ClusterCmd::IdentityPlane(sub) => identity_plane(sub, global, env, w),
        ClusterCmd::NetworkBaseline(sub) => match sub {
            NetworkBaselineCmd::Status => network_baseline_status(global, env, w),
            NetworkBaselineCmd::Configure { baseline, opts } => {
                network_baseline_configure(baseline, opts, global, env, w)
            }
            NetworkBaselineCmd::Migrate { .. } => Err(CoreError::NotImplemented {
                command: command_path(matches),
            }),
        },
        _ => Err(CoreError::NotImplemented {
            command: command_path(matches),
        }),
    }
}

fn status(global: &Global, env: &dyn Env, w: &mut Writer<'_>) -> Result<(), CoreError> {
    let client = build_client(global, env)?;
    let path = format!("/api/v1/clusters/{DEFAULT_CLUSTER_ID}/lxd/status");
    let data =
        run_async(async { unwrap_data(client.send(Request::new(Method::GET, path)).await?) })?;
    w.object(&data)
}

fn adopt(
    kind: AdoptKind,
    opts: &[String],
    global: &Global,
    env: &dyn Env,
    w: &mut Writer<'_>,
) -> Result<(), CoreError> {
    let mut body = parse_kv_opts(opts)?;
    body.insert(
        "kind".into(),
        Value::String(adopt_kind_str(kind).to_owned()),
    );
    let client = build_client(global, env)?;
    let path = format!("/api/v1/clusters/{DEFAULT_CLUSTER_ID}/adopt");
    let data = run_async(async {
        let req = Request::new(Method::POST, path).json(Value::Object(body));
        unwrap_data(client.send(req).await?)
    })?;
    w.object(&data)
}

fn identity_plane(
    sub: &IdentityPlaneCmd,
    global: &Global,
    env: &dyn Env,
    w: &mut Writer<'_>,
) -> Result<(), CoreError> {
    let client = build_client(global, env)?;
    let path = format!("/api/v1/clusters/{DEFAULT_CLUSTER_ID}/identity-plane");
    let data = run_async(async {
        let req = match sub {
            IdentityPlaneCmd::Status => Request::new(Method::GET, path),
            IdentityPlaneCmd::Configure { provider } => Request::new(Method::PATCH, path)
                .json(json!({ "provider": identity_provider_str(*provider) })),
        };
        unwrap_data(client.send(req).await?)
    })?;
    w.object(&data)
}

fn network_baseline_status(
    global: &Global,
    env: &dyn Env,
    w: &mut Writer<'_>,
) -> Result<(), CoreError> {
    let client = build_client(global, env)?;
    let path = format!("/api/v1/clusters/{DEFAULT_CLUSTER_ID}/network-baseline-topology");
    let data =
        run_async(async { unwrap_data(client.send(Request::new(Method::GET, path)).await?) })?;
    w.object(&data)
}

fn network_baseline_configure(
    baseline: &str,
    opts: &[String],
    global: &Global,
    env: &dyn Env,
    w: &mut Writer<'_>,
) -> Result<(), CoreError> {
    let mut topology = parse_kv_opts(opts)?;
    topology.insert("baseline".into(), Value::String(baseline.to_owned()));
    let client = build_client(global, env)?;
    let path = format!("/api/v1/clusters/{DEFAULT_CLUSTER_ID}/network-baseline-topology");
    let data = run_async(async {
        let req = Request::new(Method::PATCH, path).json(json!({ "topology": topology }));
        unwrap_data(client.send(req).await?)
    })?;
    w.object(&data)
}

fn adopt_kind_str(kind: AdoptKind) -> &'static str {
    match kind {
        AdoptKind::K8s => "k8s",
        AdoptKind::Lxd => "lxd",
        AdoptKind::Ceph => "ceph",
        AdoptKind::Longhorn => "longhorn",
    }
}

fn identity_provider_str(provider: IdentityProvider) -> &'static str {
    match provider {
        IdentityProvider::Builtin => "builtin",
        IdentityProvider::Skauswatch => "skauswatch",
        IdentityProvider::External => "external",
    }
}

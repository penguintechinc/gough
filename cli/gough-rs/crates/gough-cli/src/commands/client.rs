//! Shared HTTP client construction, async execution, and response unwrapping.

use std::future::Future;
use std::sync::Arc;

use gough_api::{ApiResponse, Client, ClientConfig, NoToken, StaticToken, TokenProvider};
use gough_core::config::config_path;
use gough_core::{ConfigFile, CoreError, Env, Overrides};
use secrecy::SecretString;
use serde_json::{Map, Value};

use crate::cli::Global;

/// Env var carrying the bearer token (never passed on argv).
pub(crate) const ENV_TOKEN: &str = "GOUGH_TOKEN";

/// Builds a [`Client`] from global flags, env vars, and local config.
pub(crate) fn build_client(global: &Global, env: &dyn Env) -> Result<Client, CoreError> {
    let path = config_path(env)?;
    let file = ConfigFile::load(&path)?;
    let resolved = file.resolve(
        env,
        Overrides {
            cluster: global.cluster.as_deref(),
            context: global.context.as_deref(),
        },
    )?;
    let cluster_url = resolved
        .cluster_url
        .map(|s| s.value)
        .ok_or_else(|| {
            CoreError::Config(
                "cluster URL is not set; pass --cluster, set GOUGH_CLUSTER_URL, or run `gough config set cluster.url <url>`"
                    .into(),
            )
        })?;
    let mut cfg = ClientConfig::new(&cluster_url)?;
    cfg.ca_file.clone_from(&global.ca_file);
    let tokens: Arc<dyn TokenProvider> = match env.var(ENV_TOKEN) {
        Some(tok) => Arc::new(StaticToken::new(SecretString::from(tok))),
        None => Arc::new(NoToken),
    };
    Ok(Client::new(cfg, tokens)?)
}

/// Runs an async API future on a single-threaded current-thread tokio runtime.
pub(crate) fn run_async<F, T>(fut: F) -> Result<T, CoreError>
where
    F: Future<Output = Result<T, CoreError>>,
{
    let rt = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()?;
    rt.block_on(fut)
}

/// Decodes a JSON response and unwraps `{ "data": ... }` if present.
pub(crate) fn unwrap_data(resp: ApiResponse) -> Result<Value, CoreError> {
    let value: Value = resp.json()?;
    if let Some(data) = value.get("data") {
        return Ok(data.clone());
    }
    Ok(value)
}

/// Parses repeatable `--opt KEY=VALUE` flags into a JSON object.
pub(crate) fn parse_kv_opts(opts: &[String]) -> Result<Map<String, Value>, CoreError> {
    let mut map = Map::new();
    for item in opts {
        let Some((key, val)) = item.split_once('=') else {
            return Err(CoreError::Usage(format!(
                "invalid --opt {item:?}; expected KEY=VALUE"
            )));
        };
        if key.trim().is_empty() {
            return Err(CoreError::Usage(format!(
                "invalid --opt {item:?}; key cannot be empty"
            )));
        }
        map.insert(key.trim().to_owned(), Value::String(val.to_owned()));
    }
    Ok(map)
}

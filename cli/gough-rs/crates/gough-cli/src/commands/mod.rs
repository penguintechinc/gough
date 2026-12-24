//! Command handlers. Leaves without a wired server contract return
//! [`CoreError::NotImplemented`] so they can never pretend to succeed.

pub(crate) mod biome;
pub(crate) mod client;
pub(crate) mod cluster;
pub(crate) mod completion;
pub(crate) mod config;
pub(crate) mod version;

use clap::ArgMatches;
use gough_core::{CoreError, Env, Writer};

use crate::cli::{Cli, Commands};
use crate::command_path;

/// Routes a parsed invocation to its handler or fails loudly.
pub(crate) fn dispatch(
    cli: &Cli,
    matches: &ArgMatches,
    env: &dyn Env,
    w: &mut Writer<'_>,
) -> Result<(), CoreError> {
    let Some(command) = &cli.command else {
        return Err(CoreError::Usage(
            "a command is required; see `gough --help`".into(),
        ));
    };
    match command {
        Commands::Version => version::run(w),
        Commands::Config(cmd) => config::run(cmd, &cli.global, env, w),
        Commands::Completion(shell) => completion::run(shell, w),
        Commands::Biome(cmd) => biome::run(cmd, matches, &cli.global, env, w),
        Commands::Cluster(cmd) => cluster::run(cmd, matches, &cli.global, env, w),
        _ => Err(CoreError::NotImplemented {
            command: command_path(matches),
        }),
    }
}

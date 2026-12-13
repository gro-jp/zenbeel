// SPDX-License-Identifier: MIT OR Apache-2.0
use anyhow::{Result, bail};
use std::{env, fs, path::Path};

fn main() -> Result<()> {
    let args: Vec<_> = env::args().skip(1).collect();
    if args != ["codegen"] && args != ["codegen", "--check"] {
        bail!("Usage: cargo xtask codegen [--check]");
    }
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
    let document = serde_json::from_str(&fs::read_to_string(root.join("design/tokens.json"))?)?;
    let generated = xtask::tokens(&document)?;
    let path = root.join("crates/zenbeel-web-ui/assets/css/tokens.generated.css");
    if args.len() == 2 {
        if fs::read_to_string(&path)? != generated {
            bail!("Generated tokens are stale; run cargo xtask codegen");
        }
    } else {
        fs::write(path, generated)?;
    }
    Ok(())
}

// SPDX-License-Identifier: MIT OR Apache-2.0
use std::{env, fs, path::PathBuf};
fn main() {
    let mut generated = String::new();
    let mut assets = Vec::new();
    for (key, path, mime) in [
        ("CSS", "css/app.css", "text/css; charset=utf-8"),
        (
            "TOKENS",
            "css/tokens.generated.css",
            "text/css; charset=utf-8",
        ),
        ("JS", "js/app.js", "text/javascript; charset=utf-8"),
        (
            "HTMX",
            "vendor/htmx.min.js",
            "text/javascript; charset=utf-8",
        ),
    ] {
        println!("cargo:rerun-if-changed=assets/{path}");
        let bytes = fs::read(format!("assets/{path}")).expect("Asset exists");
        let hash = blake3::hash(&bytes).to_hex();
        let filename = path.rsplit('/').next().unwrap();
        let url = format!("/assets/{}-{filename}", &hash[..16]);
        generated.push_str(&format!("pub const {key}_URL: &str = {url:?};\n"));
        assets.push(format!("({url:?}, {mime:?}, include_bytes!(concat!(env!(\"CARGO_MANIFEST_DIR\"), \"/assets/{path}\")))"));
    }
    generated.push_str(&format!(
        "pub const ASSETS: &[(&str, &str, &[u8])] = &[{}];\n",
        assets.join(",")
    ));
    fs::write(
        PathBuf::from(env::var_os("OUT_DIR").unwrap()).join("assets.rs"),
        generated,
    )
    .unwrap();
}

// SPDX-License-Identifier: MIT OR Apache-2.0
use maud::{DOCTYPE, Markup, html};
use zenbeel_core::{Item, Library};
include!(concat!(env!("OUT_DIR"), "/assets.rs"));

pub fn render(library: &Library, csrf: &str, partial: bool, message: Option<&str>) -> Markup {
    let body = shell(library, csrf, message);
    if partial {
        return body;
    }
    html! {
        (DOCTYPE)
        html lang="en" {
            head {
                meta charset="utf-8";
                meta name="viewport" content="width=device-width, initial-scale=1";
                meta name="csrf-token" content=(csrf);
                meta name="htmx-config" content=r#"{"includeIndicatorCSS":false}"#;
                title { "Zenbeel — your local library" }
                link rel="icon" href="/favicon.svg" type="image/svg+xml";
                link rel="stylesheet" href=(TOKENS_URL);
                link rel="stylesheet" href=(CSS_URL);
                script defer src=(HTMX_URL) {}
                script type="module" src=(JS_URL) {}
            }
            body { a.skip href="#main" { "Skip to files" } (body) }
        }
    }
}

fn shell(lib: &Library, csrf: &str, message: Option<&str>) -> Markup {
    let current = lib
        .parent
        .as_ref()
        .map(|p| p.id.to_string())
        .unwrap_or_default();
    let title = if lib.trash {
        "Trash"
    } else if !lib.search.is_empty() {
        "Search results"
    } else if let Some(parent) = &lib.parent {
        &parent.name
    } else {
        "Your library"
    };
    html! {
        div #zb-stage .layout {
            aside.sidebar aria-label="Workspace navigation" {
                a.brand href="/" { span.brand-mark { (icon("brand")) } "zenbeel" }
                p.nav-label { "Your workspace" }
                nav aria-label="Library" {
                    a class=(if !lib.trash { "nav-item active" } else { "nav-item" }) href="/" hx-get="/" hx-target="#zb-stage" hx-swap="morph" hx-push-url="true" {
                        (icon("library")) "Library" span.nav-count { (lib.total_files) }
                    }
                    a class=(if lib.trash { "nav-item active" } else { "nav-item" }) href="/?trash=true" hx-get="/?trash=true" hx-target="#zb-stage" hx-swap="morph" hx-push-url="true" {
                        (icon("trash")) "Trash" span.nav-count { (lib.trash_count) }
                    }
                }
                div.sidebar-folders {
                    p.nav-label { "Folders" }
                    @if lib.folders.is_empty() { p.subtle { "A little space for your next project." } }
                    @for folder in lib.folders.iter().take(8) {
                        a.nav-item href=(format!("/?folder={}", folder.id)) hx-get=(format!("/?folder={}", folder.id)) hx-target="#zb-stage" hx-swap="morph" hx-push-url="true" {
                            (icon("folder")) (folder.name)
                        }
                    }
                }
                div.sidebar-bottom { span.local-dot {} "Local workspace" small { "No sign-in · this computer only" } }
            }
            div.content {
                header.topbar {
                    div.breadcrumb { (icon("home")) span { "/" } a href="/" hx-get="/" hx-target="#zb-stage" hx-swap="morph" hx-push-url="true" { "My workspace" } span { "/" } strong { (title) } }
                    div.top-right { span.version { "v" (env!("CARGO_PKG_VERSION")) } span.avatar title="Local workspace" { "Z" } }
                }
                main #main .stage {
                    div.page-heading {
                        div { p.eyebrow { "A little more organized" } h1 { (title) } p.subtle { @if lib.trash { "A second chance for files you set aside." } @else { "Everything you keep, in one place." } } }
                        @if !lib.trash {
                            div.actions {
                                @if lib.parent.is_none() { button.btn type="button" data-dialog="new-folder" { (icon("plus")) "New folder" } }
                                button.btn.primary type="button" data-upload { (icon("upload")) "Upload files" }
                            }
                        }
                    }
                    div #feedback .feedback role="status" aria-live="polite" { @if let Some(message) = message { (message) } }
                    div.stats {
                        (stat("file", &lib.total_files.to_string(), "Files in your library"))
                        (stat("folder", &lib.folders.len().to_string(), "Folders"))
                        (stat("storage", &size(lib.total_bytes), "Stored locally"))
                    }
                    zb-upload-dropzone {
                        section.library-panel aria-label="Files" {
                            div.panel-toolbar {
                                h2 { @if lib.trash { "Recently set aside" } @else if !lib.search.is_empty() { "Matching files" } @else { "All files" } small { (lib.items.len()) " items" } }
                                form.search action="/" method="get" hx-get="/" hx-target="#zb-stage" hx-swap="morph" hx-push-url="true" {
                                    @if lib.trash { input type="hidden" name="trash" value="true"; }
                                    input #search name="q" type="search" placeholder="Search your files…" aria-label="Search files" maxlength="200" value=(lib.search);
                                    button type="submit" aria-label="Search" { (icon("search")) }
                                }
                            }
                            @if lib.items.is_empty() {
                                div.empty {
                                    div.empty-art { (icon(if lib.trash { "trash" } else { "folder" })) }
                                    h3 { @if lib.trash { "Nothing in the trash" } @else if !lib.search.is_empty() { "No files found" } @else { "Room for what matters" } }
                                    p { @if lib.trash { "Files you set aside will appear here. You can restore them whenever you need." } @else if !lib.search.is_empty() { "Try a different name or a shorter search." } @else { "Your documents, photos, and little bits of life. Add your first file to get started." } }
                                    @if !lib.trash && lib.search.is_empty() { button.btn.primary type="button" data-upload { (icon("plus")) "Add your first file" } }
                                }
                            } @else {
                                table.file-table {
                                    thead { tr { th scope="col" { "Name" } th.hide-mobile scope="col" { "Privacy" } th scope="col" { "Size" } th.hide-tablet.hide-mobile scope="col" { "Added" } th scope="col" { span aria-label="Actions" {} } } }
                                    tbody { @for item in &lib.items { (item_row(item, lib, csrf)) } }
                                }
                            }
                            div.panel-footer { span { (lib.items.len()) " items" } span { (icon("lock")) "Encrypted originals. Yours to keep." } }
                        }
                        @if !lib.trash {
                            div.upload-hint { (icon("upload")) div { p { "Drop a file here. We'll keep it safe." } small { "Any file type · up to 25 MiB per file" } } a href="https://github.com/gro-jp/zenbeel" target="_blank" rel="noopener noreferrer" { "Made for your own space ↗" } }
                            form #upload-form action="/api/v1/files" method="post" enctype="multipart/form-data" hx-post="/api/v1/files" hx-encoding="multipart/form-data" hx-target="#zb-stage" hx-swap="morph" {
                                input type="hidden" name="csrf" value=(csrf);
                                input type="hidden" name="folder" value=(current);
                                input #upload-file type="file" name="file" hidden aria-label="Choose a file";
                            }
                        }
                    }
                    dialog #text-preview .text-reader aria-labelledby="preview-title" {
                        h2 #preview-title { "Text preview" }
                        p #preview-name .reader-name {}
                        p #preview-meta .subtle {}
                        p #preview-state role="status" aria-live="polite" {}
                        pre #preview-content tabindex="0" aria-label="File text" {}
                        div.actions { button.btn type="button" data-close { "Close" } }
                    }
                    dialog #new-folder {
                        h2 { "A new place for your files" }
                        form action="/api/v1/folders" method="post" hx-post="/api/v1/folders" hx-target="#zb-stage" hx-swap="morph" {
                            input type="hidden" name="csrf" value=(csrf);
                            label for="folder-name" { "Folder name" }
                            input #folder-name name="name" required maxlength="200" placeholder="e.g. Travel documents" autofocus;
                            div.actions { button.btn type="button" data-close { "Cancel" } button.btn.primary type="submit" { "Create folder" } }
                        }
                    }
                }
            }
        }
    }
}

fn stat(symbol: &str, value: &str, label: &str) -> Markup {
    html! { div.stat { div.stat-icon { (icon(symbol)) } div { strong { (value) } span { (label) } } } }
}

fn fields(lib: &Library, csrf: &str) -> Markup {
    html! {
        input type="hidden" name="csrf" value=(csrf);
        input type="hidden" name="return_folder" value=(lib.parent.as_ref().map(|p| p.id.to_string()).unwrap_or_default());
        input type="hidden" name="return_trash" value=(lib.trash.to_string());
    }
}

fn item_row(item: &Item, lib: &Library, csrf: &str) -> Markup {
    let lower = item.name.to_lowercase();
    let kind = if item.kind == "folder" {
        "folder"
    } else if lower.ends_with(".pdf") {
        "pdf"
    } else if [".png", ".jpg", ".jpeg", ".webp", ".gif"]
        .iter()
        .any(|e| lower.ends_with(e))
    {
        "image"
    } else {
        "file"
    };
    html! {
        tr id=(format!("item-{}", item.id)) {
            td { div.file-name { span class=(format!("file-icon {kind}")) { (icon(kind)) }
                div {
                    @if lib.trash { span { (item.name) } }
                    @else if item.kind == "folder" { a href=(format!("/?folder={}", item.id)) hx-get=(format!("/?folder={}", item.id)) hx-target="#zb-stage" hx-swap="morph" hx-push-url="true" { (item.name) } }
                    @else { a href=(format!("/files/{}/download", item.id)) data-download=(item.name) { (item.name) } }
                    small { @if item.kind == "folder" { "Folder" } @else { "Original file" } }
                }
            } }
            td.hide-mobile { span.pill { "Personal" } }
            td { @if item.kind == "folder" { "—" } @else { (size(item.byte_size)) } }
            td.hide-tablet.hide-mobile { (item.created_at.format("%b %d, %Y")) }
            td {
                @if lib.trash {
                    form action=(format!("/items/{}/restore", item.id)) method="post" hx-post=(format!("/items/{}/restore", item.id)) hx-target="#zb-stage" hx-swap="morph" { (fields(lib, csrf)) button.btn type="submit" { "Restore" } }
                } @else {
                    details.row-actions { summary aria-label=(format!("Actions for {}", item.name)) { "···" }
                        div.action-panel {
                            form action=(format!("/items/{}/rename", item.id)) method="post" hx-post=(format!("/items/{}/rename", item.id)) hx-target="#zb-stage" hx-swap="morph" {
                                (fields(lib, csrf))
                                label for=(format!("name-{}", item.id)) { "File name" }
                                input id=(format!("name-{}", item.id)) name="name" value=(item.name) required maxlength="200";
                                button.btn type="submit" { "Save name" }
                            }
                            @if item.kind == "file" {
                                button.btn type="button" data-preview=(format!("/files/{}/preview", item.id))
                                    data-preview-id=(item.id) data-preview-name=(item.name) { "Read text" }
                                form action=(format!("/items/{}/move", item.id)) method="post" hx-post=(format!("/items/{}/move", item.id)) hx-target="#zb-stage" hx-swap="morph" {
                                    (fields(lib, csrf)) label for=(format!("move-{}", item.id)) { "Move to" }
                                    select id=(format!("move-{}", item.id)) name="folder" {
                                        option value="" selected[item.parent_id.is_none()] { "Library (top level)" }
                                        @for folder in &lib.folders { option value=(folder.id) selected[item.parent_id == Some(folder.id)] { (folder.name) } }
                                    }
                                    button.btn type="submit" { "Move file" }
                                }
                            }
                            form action=(format!("/items/{}/trash", item.id)) method="post" hx-post=(format!("/items/{}/trash", item.id)) hx-target="#zb-stage" hx-swap="morph" {
                                (fields(lib, csrf)) button.btn.danger type="submit" { (icon("trash")) "Move to Trash" }
                            }
                        }
                    }
                }
            }
        }
    }
}

fn size(bytes: i64) -> String {
    if bytes < 1024 {
        format!("{bytes} B")
    } else if bytes < 1024 * 1024 {
        format!("{:.1} KB", bytes as f64 / 1024.0)
    } else {
        format!("{:.1} MB", bytes as f64 / (1024.0 * 1024.0))
    }
}

fn icon(name: &str) -> Markup {
    let path = match name {
        "brand" => "M5 6h14L5 18h14M5 12h14",
        "folder" => "M3 7a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v9H3z",
        "upload" => "M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5",
        "plus" => "M12 5v14M5 12h14",
        "search" => "M21 21l-5-5M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0",
        "trash" => "M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7",
        "lock" => "M6 11h12v10H6zM8 11V7a4 4 0 0 1 8 0v4",
        "home" => "M3 11l9-8 9 8M5 10v11h5v-7h4v7h5V10",
        "library" => "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
        "storage" => "M4 4h16v6H4zM4 14h16v6H4zM7 7h.01M7 17h.01",
        "image" => "M3 3h18v18H3zM3 17l6-6 4 4 3-3 5 5M15 7h.01",
        _ => "M5 3h9l5 5v13H5zM14 3v6h5M8 13h8M8 17h6",
    };
    html! { svg viewBox="0 0 24 24" aria-hidden="true" { path d=(path) {} } }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn preview_item(kind: &str) -> Item {
        Item {
            id: zenbeel_core::new_id(),
            parent_id: None,
            name: "read <me>.txt".into(),
            kind: kind.into(),
            byte_size: 10,
            blake3_hash: None,
            created_at: "2026-12-18T00:00:00Z".parse().unwrap(),
            trashed_at: None,
        }
    }

    #[test]
    fn text_preview_has_an_accessible_reader_and_only_live_files_offer_it() {
        let lib = Library {
            items: vec![preview_item("file")],
            ..Default::default()
        };
        let page = render(&lib, "token", false, None).into_string();
        assert!(page.contains("data-preview="));
        assert!(page.contains("Read text"));
        assert!(page.contains("id=\"text-preview\""));
        assert!(page.contains("aria-labelledby=\"preview-title\""));
        assert!(page.contains("id=\"preview-content\""));
        assert!(page.contains("read &lt;me&gt;.txt"));
        let trashed = Library { trash: true, ..lib };
        assert!(
            !render(&trashed, "token", true, None)
                .into_string()
                .contains("data-preview=")
        );
        let folders = Library {
            items: vec![preview_item("folder")],
            ..Default::default()
        };
        assert!(
            !render(&folders, "token", true, None)
                .into_string()
                .contains("data-preview=")
        );
    }

    #[test]
    fn full_page_has_accessible_landmarks_and_local_mode() {
        let page = render(&Library::default(), "test-token", false, None).into_string();
        assert!(page.contains("<!DOCTYPE html>"));
        assert!(page.contains("<main"));
        assert!(page.contains("Local workspace"));
        assert!(page.contains("name=\"csrf\""));
        assert!(page.contains("hx-swap=\"morph\""));
        assert!(page.contains("Upload files"));
    }

    #[test]
    fn partials_escape_untrusted_content_and_omit_the_document_shell() {
        let lib = Library {
            search: "<script>alert(1)</script>".into(),
            ..Default::default()
        };
        let page = render(&lib, "token", true, Some("<unsafe>")).into_string();
        assert!(!page.contains("<!DOCTYPE"));
        assert!(page.contains("id=\"zb-stage\""));
        assert!(!page.contains("<script>alert(1)</script>"));
        assert!(page.contains("&lt;unsafe&gt;"));
    }
}

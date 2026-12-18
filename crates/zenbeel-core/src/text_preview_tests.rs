// SPDX-License-Identifier: MIT OR Apache-2.0
use super::*;

#[test]
fn text_preview_preserves_unicode_whitespace_and_empty_files() {
    for text in [
        "",
        "家族 — notes 🦀\nline\r\n\tindent",
        "<script>literal</script>",
        "\u{feff}BOM",
    ] {
        assert_eq!(preview_text(text.as_bytes()).unwrap(), text);
    }
}

#[test]
fn text_preview_limit_counts_bytes_and_never_truncates() {
    let exact = "é".repeat(MAX_TEXT_PREVIEW_BYTES / 2);
    assert_eq!(preview_text(exact.as_bytes()).unwrap(), exact);
    let large = exact + "a";
    assert_eq!(
        preview_text(large.as_bytes()),
        Err(TextPreviewError::TooLarge)
    );
    assert_eq!(
        preview_text(&vec![0xff; MAX_TEXT_PREVIEW_BYTES + 1]),
        Err(TextPreviewError::TooLarge)
    );
}

#[test]
fn text_preview_rejects_invalid_utf8_and_non_text_controls() {
    for bytes in [
        &[0xff][..],
        &[0xc3][..],
        &[0xc0, 0xaf][..],
        b"a\0b",
        b"\x1b[31m",
    ] {
        assert_eq!(preview_text(bytes), Err(TextPreviewError::Unsupported));
    }
    for code in (0..=0x1f)
        .chain(0x7f..=0x9f)
        .filter(|c| ![9, 10, 13].contains(c))
    {
        let text = char::from_u32(code).unwrap().to_string();
        assert_eq!(
            preview_text(text.as_bytes()),
            Err(TextPreviewError::Unsupported)
        );
    }
}

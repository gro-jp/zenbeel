// SPDX-License-Identifier: MIT OR Apache-2.0
import XCTest

@MainActor final class LibraryUITests: XCTestCase {
    private func ready(_ element: XCUIElement) {
        XCTAssertTrue(element.waitForExistence(timeout: 30), "The control must appear before interaction.")
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "enabled == true AND hittable == true"),
            object: element)], timeout: 30), .completed,
            "The control must be enabled and hittable before interaction.")
    }
    private func tap(_ app: XCUIApplication, _ identifier: String) {
        let button = app.buttons[identifier]
        ready(button)
        button.tap()
    }
    private func enter(_ text: String, into input: XCUIElement, in app: XCUIApplication, replacing: Bool = false) {
        ready(input)
        input.tap()
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 30),
            "Text entry must wait for the keyboard after focusing the field.")
        if replacing, let value = input.value as? String, !value.isEmpty, value != input.placeholderValue {
            input.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: value.count))
        }
        input.typeText(text)
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "value == %@", text), object: input)], timeout: 30), .completed,
            "The intended field must contain the complete original before continuing.")
    }
    private func search(_ app: XCUIApplication, for name: String) {
        ready(app.buttons["refresh"])
        if app.buttons["clear_search"].exists { tap(app, "clear_search") }
        enter(name, into: app.textFields["search_input"], in: app)
        tap(app, "search_button")
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "count == 0"), object: app.keyboards)], timeout: 5), .completed,
            "Searching must dismiss the keyboard so file rows remain accessible.")
    }
    func testQueuedOfflineNotesCanBeInspectedAndIndividuallyDiscarded() throws {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = ["--workspace", "http://127.0.0.1:1"]
        app.launch()
        let names = ["Queue-A-\(UUID().uuidString.prefix(8)).txt", "Queue-B-\(UUID().uuidString.prefix(8)).txt"]
        for name in names {
            tap(app, "new_note")
            enter(name, into: app.textFields["name_input"], in: app)
            enter("Native queued bytes", into: app.textViews["note_body"], in: app)
            tap(app, "save_note")
            XCTAssertTrue(app.staticTexts["upload_status"].waitForExistence(timeout: 20))
        }
        tap(app, "transfers_tab")
        XCTAssertTrue(app.staticTexts["transfer_count"].label.contains("2 pending"))
        for name in names.reversed() {
            tap(app, "transfer_\(name)")
            tap(app, "discard_upload")
            tap(app, "confirm_discard_upload")
        }
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "label CONTAINS %@", "0 pending"),
            object: app.staticTexts["transfer_count"])], timeout: 20), .completed)
    }
    func testNoteRenameTrashRestoreAndOfflineRecovery() throws {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = ["--workspace", ProcessInfo.processInfo.environment["ZENBEEL_MOBILE_URL"] ?? "http://127.0.0.1:7143"]
        app.launch()
        XCTAssertTrue(app.buttons["new_note"].waitForExistence(timeout: 30))
        let name = "XCTest-\(UUID().uuidString.prefix(8)).txt"
        tap(app, "new_note")
        enter(name, into: app.textFields["name_input"], in: app)
        enter("Native XCTest bytes", into: app.textViews["note_body"], in: app)
        tap(app, "save_note")
        search(app, for: name)
        XCTAssertTrue(app.buttons["item_\(name)"].waitForExistence(timeout: 20))
        tap(app, "item_\(name)")
        tap(app, "preview_item")
        XCTAssertTrue(app.staticTexts["preview_content"].waitForExistence(timeout: 30))
        XCTAssertEqual(app.staticTexts["preview_content"].label, "Native XCTest bytes")
        tap(app, "close_preview")
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "exists == false"),
            object: app.staticTexts["preview_content"])], timeout: 10), .completed,
            "Closing the reader must dismiss its text before returning to the library.")
        tap(app, "item_\(name)")
        tap(app, "rename_item")
        let renamed = "Renamed-\(name)"
        let input = app.textFields["name_input"]
        tap(app, "clear_name")
        enter(renamed, into: input, in: app)
        XCTAssertEqual(input.value as? String, renamed)
        tap(app, "save_name")
        search(app, for: renamed)
        XCTAssertTrue(app.buttons["item_\(renamed)"].waitForExistence(timeout: 20))
        tap(app, "item_\(renamed)"); tap(app, "trash_item")
        tap(app, "trash_tab")
        search(app, for: renamed)
        XCTAssertTrue(app.buttons["item_\(renamed)"].waitForExistence(timeout: 20))
        tap(app, "item_\(renamed)"); tap(app, "restore_item")
        tap(app, "library_tab")
        search(app, for: renamed)
        XCTAssertTrue(app.buttons["item_\(renamed)"].waitForExistence(timeout: 20))
        tap(app, "settings_tab")
        let address = app.textFields["workspace_url"]
        enter("http://127.0.0.1:1", into: address, in: app, replacing: true)
        tap(app, "connect_workspace")
        XCTAssertTrue(app.staticTexts["error_message"].waitForExistence(timeout: 15))
        XCTAssertTrue(app.buttons["connect_workspace"].exists)
    }
}

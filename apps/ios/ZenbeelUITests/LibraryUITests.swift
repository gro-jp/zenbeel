// SPDX-License-Identifier: MIT OR Apache-2.0
import XCTest

@MainActor final class LibraryUITests: XCTestCase {
    private func tap(_ app: XCUIApplication, _ identifier: String) {
        let button = app.buttons[identifier]
        XCTAssertTrue(button.waitForExistence(timeout: 20))
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: NSPredicate(format: "enabled == true"), object: button)], timeout: 20), .completed)
        button.tap()
    }
    private func search(_ app: XCUIApplication, for name: String) {
        let button = app.buttons["search_button"]
        XCTAssertEqual(XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: NSPredicate(format: "enabled == true"), object: app.buttons["refresh"])], timeout: 20), .completed)
        if app.buttons["clear_search"].exists { tap(app, "clear_search") }
        app.textFields["search_input"].tap(); app.textFields["search_input"].typeText(name)
        button.tap()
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
            app.textFields["name_input"].tap(); app.textFields["name_input"].typeText(name)
            app.textViews["note_body"].tap(); app.textViews["note_body"].typeText("Native queued bytes")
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
        app.textFields["name_input"].tap(); app.textFields["name_input"].typeText(name)
        app.textViews["note_body"].tap(); app.textViews["note_body"].typeText("Native XCTest bytes")
        tap(app, "save_note")
        search(app, for: name)
        XCTAssertTrue(app.buttons["item_\(name)"].waitForExistence(timeout: 20))
        tap(app, "item_\(name)")
        tap(app, "rename_item")
        let renamed = "Renamed-\(name)"
        let input = app.textFields["name_input"]
        tap(app, "clear_name")
        input.tap(); input.typeText(renamed)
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
        address.tap(); address.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: 80)); address.typeText("http://127.0.0.1:1")
        tap(app, "connect_workspace")
        XCTAssertTrue(app.staticTexts["error_message"].waitForExistence(timeout: 15))
        XCTAssertTrue(app.buttons["connect_workspace"].exists)
    }
}

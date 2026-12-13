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
        input.tap(); input.press(forDuration: 1.2)
        if app.menuItems["Select All"].exists { app.menuItems["Select All"].tap(); input.typeText(renamed) }
        else { input.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: name.count)); input.typeText(renamed) }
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

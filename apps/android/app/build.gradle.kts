// SPDX-License-Identifier: MIT OR Apache-2.0
plugins { id("com.android.application"); kotlin("android"); id("org.jetbrains.kotlin.plugin.compose") }
android {
    namespace = "org.zenbeel.app"
    compileSdk = 35
    defaultConfig {
        applicationId = "org.zenbeel.app"
        minSdk = 26
        targetSdk = 35
        versionName = rootProject.file("../../VERSION").readText().trim()
        versionCode = versionName!!.split('.').map(String::toInt).let { it[0] * 10000 + it[1] * 100 + it[2] }
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    buildFeatures { compose = true; buildConfig = true }
    testOptions { animationsDisabled = true }
    lint {
        abortOnError = true
        warningsAsErrors = true
        // Dependency upgrades arrive as reviewed Dependabot PRs. A remote latest-version
        // lookup must not make a locked, previously tested commit fail nondeterministically.
        disable += "GradleDependency"
        // This local preview targets the API 35 emulator tested in CI. A newer
        // SDK requires its own compatibility run before changing this contract.
        // Keep API misuse, permission and target-expiry checks enabled.
        disable += "OldTargetApi"
    }
    packaging { resources.excludes += setOf("META-INF/AL2.0", "META-INF/LGPL2.1") }
}
val sourceCommit = providers.exec { commandLine("git", "rev-parse", "HEAD") }.standardOutput.asText.map { it.trim() }
val metadataDirectory = layout.buildDirectory.dir("generated/zenbeelAssets")
val generateMetadata by tasks.registering {
    inputs.property("sourceCommit", sourceCommit)
    outputs.dir(metadataDirectory)
    doLast {
        val directory = metadataDirectory.get().asFile
        directory.mkdirs()
        directory.resolve("SOURCE_COMMIT").writeText(sourceCommit.get() + "\n")
        for (name in listOf("LICENSE", "LICENSE-MIT", "LICENSE-APACHE")) {
            rootProject.file("../../$name").copyTo(directory.resolve(name), overwrite = true)
        }
    }
}
android.sourceSets["main"].assets.srcDir(metadataDirectory)
tasks.named("preBuild").configure { dependsOn(generateMetadata) }
tasks.register("exportRuntimeDependencies") {
    val output = layout.buildDirectory.file("reports/runtime-dependencies.json")
    inputs.files(configurations.named("debugRuntimeClasspath"))
    outputs.file(output)
    doLast {
        val entries = configurations["debugRuntimeClasspath"].resolvedConfiguration.resolvedArtifacts
            .filter { it.id.componentIdentifier !is org.gradle.api.artifacts.component.ProjectComponentIdentifier }
            .map { mapOf("coordinate" to it.moduleVersion.id.toString(), "file" to it.file.absolutePath) }.sortedBy { it["coordinate"] }
        output.get().asFile.apply { parentFile.mkdirs(); writeText(groovy.json.JsonOutput.prettyPrint(groovy.json.JsonOutput.toJson(entries))) }
    }
}
kotlin { compilerOptions { jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17); allWarningsAsErrors.set(true) } }
dependencies {
    implementation(project(":core"))
    implementation(platform("androidx.compose:compose-bom:2025.04.01"))
    implementation("androidx.activity:activity-compose:1.10.1")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.9.0")
    implementation("androidx.core:core-ktx:1.16.0")
    implementation("androidx.exifinterface:exifinterface:1.4.1")
    implementation("androidx.camera:camera-camera2:1.4.2")
    implementation("androidx.camera:camera-lifecycle:1.4.2")
    implementation("androidx.camera:camera-view:1.4.2")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.10.2")
    debugImplementation("androidx.compose.ui:ui-tooling")
    debugImplementation("androidx.compose.ui:ui-test-manifest")
    testImplementation("junit:junit:4.13.2")
    androidTestImplementation(platform("androidx.compose:compose-bom:2025.04.01"))
    androidTestImplementation("androidx.compose.ui:ui-test-junit4")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
    androidTestImplementation("androidx.test:runner:1.6.2")
}

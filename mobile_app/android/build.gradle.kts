val machineProperties = java.util.Properties().apply {
    val configFile = rootProject.file("local.properties")
    if (configFile.exists()) configFile.inputStream().use { load(it) }
}
val cachedFlutterRepository = providers.environmentVariable("LOCAL_FLUTTER_MAVEN").orNull
    ?: machineProperties.getProperty("flutter.localMaven")

allprojects {
    repositories {
        cachedFlutterRepository?.let { cachedRepo ->
            maven {
                url = uri(cachedRepo)
                content { includeGroup("io.flutter") }
            }
        }
        google()
        mavenCentral()
    }
}

val newBuildDir: Directory =
    rootProject.layout.buildDirectory
        .dir("../../build")
        .get()
rootProject.layout.buildDirectory.value(newBuildDir)

subprojects {
    val newSubprojectBuildDir: Directory = newBuildDir.dir(project.name)
    project.layout.buildDirectory.value(newSubprojectBuildDir)
}
subprojects {
    project.evaluationDependsOn(":app")
}

tasks.register<Delete>("clean") {
    delete(rootProject.layout.buildDirectory)
}

import AppKit
import SwiftUI

struct LaunchCommand: Decodable, Identifiable {
    let stack: String
    let action: String
    let display: String
    let ready: Bool
    var id: String { stack + ":" + action }
}

struct ProjectScan: Decodable {
    struct Preset: Decodable { let name: String; let ready: Bool }
    let stacks: [String]
    let commands: [LaunchCommand]
    let notes: [String]
    let preset: Preset?
}

struct Probe: Decodable { let responding: Bool }
struct PresetResponse: Decodable { let ok: Bool; let text: String; let url: URL? }
struct Runtime: Decodable { let python: String; let path: String; let folder: String }

/// Foundation launches the installed Flunky code directly; no shell is involved.
final class BridgeJob {
    let process = Process()

    init(runtime: Runtime, arguments: [String]) {
        process.executableURL = URL(fileURLWithPath: runtime.python)
        process.arguments = ["-u", "-m", "cli.cockpit"] + arguments
        process.currentDirectoryURL = URL(fileURLWithPath: runtime.folder, isDirectory: true)
        var environment = ProcessInfo.processInfo.environment
        environment["PATH"] = runtime.path
        environment["PYTHONIOENCODING"] = "utf-8"
        environment.removeValue(forKey: "PYTHONPATH")
        environment.removeValue(forKey: "PYTHONHOME")
        environment["PYTHONNOUSERSITE"] = "1"
        process.environment = environment
    }

    func start(onLog: @escaping (String) -> Void = { _ in },
               onEnd: @escaping (Int32, Data) -> Void) throws {
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = pipe
        process.standardInput = FileHandle.nullDevice
        try process.run()
        DispatchQueue.global(qos: .userInitiated).async {
            var output = Data()
            while let chunk = try? pipe.fileHandleForReading.read(upToCount: 4096), !chunk.isEmpty {
                output.append(chunk)
                if output.count > 128_000 { output.removeFirst(output.count - 128_000) }
                let line = String(decoding: chunk, as: UTF8.self)
                DispatchQueue.main.async { onLog(line) }
            }
            self.process.waitUntilExit()
            let result = output
            let status = self.process.terminationStatus
            DispatchQueue.main.async { onEnd(status, result) }
        }
    }

    func stop() { if process.isRunning { process.terminate() } }
}

@MainActor final class CockpitModel: ObservableObject {
    enum Phase: String {
        case idle = "Standby", inspecting = "Inspecting", starting = "Starting",
             active = "Process running", responding = "URL responding", stopping = "Stopping",
             failed = "Needs attention"

        var color: Color {
            switch self {
            case .responding: return Color(red: 0.39, green: 0.91, blue: 0.68)
            case .failed: return Color(red: 1, green: 0.58, blue: 0.49)
            case .idle: return .secondary
            default: return .orange
            }
        }
    }

    @Published var projects: [String] = UserDefaults.standard.stringArray(forKey: "cockpit.projects") ?? []
    @Published private(set) var selected: String?
    @Published private(set) var scan: ProjectScan?
    @Published var launcher = ""
    @Published var localAddress = ""
    @Published private(set) var dashboard: URL?
    @Published private(set) var phase = Phase.idle
    @Published private(set) var message = "Pick a project folder to get started."
    @Published private(set) var logs = ""
    @Published private(set) var probing = false
    @Published private(set) var sessionActive = false

    private var generation = UUID()
    private var session: BridgeJob?
    private var probeJob: BridgeJob?
    private var runtime: Runtime? {
        guard let url = Bundle.main.url(forResource: "runtime", withExtension: "json"),
              let data = try? Data(contentsOf: url) else { return nil }
        return try? JSONDecoder().decode(Runtime.self, from: data)
    }

    var choices: [LaunchCommand] { scan?.commands.filter { $0.action == "start" } ?? [] }
    var command: LaunchCommand? { choices.first { $0.stack == launcher } }
    var presetSelected: Bool { launcher == "preset" }
    var canLaunch: Bool {
        !sessionActive && phase != .inspecting &&
        (presetSelected ? scan?.preset?.ready == true : command?.ready == true)
    }
    var projectName: String { selected.map { URL(fileURLWithPath: $0).lastPathComponent } ?? "Your projects" }

    func pickFolder() {
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.canCreateDirectories = false
        panel.prompt = "Add Project"
        guard !sessionActive, panel.runModal() == .OK, let url = panel.url else { return }
        let path = url.resolvingSymlinksInPath().standardizedFileURL.path
        projects = ([path] + projects.filter { $0 != path }).prefix(20).map { $0 }
        UserDefaults.standard.set(projects, forKey: "cockpit.projects")
        select(path)
    }

    func remove(_ path: String) {
        guard !sessionActive else { return }
        projects.removeAll { $0 == path }
        UserDefaults.standard.set(projects, forKey: "cockpit.projects")
        guard selected == path else { return }
        if let next = projects.first { select(next) }
        else {
            generation = UUID()
            selected = nil
            scan = nil
            logs = ""
            dashboard = nil
            phase = .idle
            message = "Pick a project folder to get started."
        }
    }

    func select(_ path: String) {
        guard !sessionActive else { return }
        let id = UUID()
        generation = id
        selected = path
        scan = nil
        launcher = ""
        dashboard = nil
        logs = ""
        localAddress = ""
        probing = false
        probeJob?.stop()
        phase = .inspecting
        message = "Looking for the project's launch commands. Nothing is being run."
        guard let runtime else { fail("Cockpit’s Flunky runtime is missing. Rebuild the app."); return }
        let job = BridgeJob(runtime: runtime, arguments: ["inspect", path])
        do {
            try job.start(onEnd: { status, data in
                guard self.generation == id else { return }
                guard status == 0, let result = try? JSONDecoder().decode(ProjectScan.self, from: data) else {
                    self.fail(self.detail(data, fallback: "Flunky couldn’t inspect this folder."))
                    return
                }
                self.scan = result
                self.launcher = result.preset != nil ? "preset" :
                    self.choices.first(where: { $0.ready })?.stack ?? self.choices.first?.stack ?? ""
                self.phase = .idle
                if self.canLaunch {
                    self.message = "Review the launcher, then start this project when you're ready."
                } else {
                    self.message = "No ready launcher. Check the setup notes below."
                }
            })
        } catch { fail("Flunky couldn’t start its local runtime.") }
    }

    func launch() {
        guard canLaunch, let path = selected, let runtime else { return }
        let preset = presetSelected
        let id = generation
        let args = preset ? ["preset-start", path] : ["run", path, "--stack", launcher]
        let job = BridgeJob(runtime: runtime, arguments: args)
        logs = ""
        dashboard = nil
        phase = .starting
        message = preset ? "Waiting for the API and dashboard to respond." : "Starting the selected launch command."
        sessionActive = true
        session = job
        do {
            try job.start(onLog: { chunk in
                guard !preset, self.generation == id else { return }
                self.logs.append(chunk)
                if self.logs.count > 24_000 { self.logs = String(self.logs.suffix(24_000)) }
            }, onEnd: { status, data in
                guard self.generation == id, self.phase != .stopping || !preset else { return }
                self.session = nil
                if preset, status == 0,
                   let response = try? JSONDecoder().decode(PresetResponse.self, from: data),
                   response.ok, let url = response.url, Self.isLocal(url) {
                    self.dashboard = url
                    self.localAddress = url.absoluteString
                    self.phase = .responding
                    self.message = response.text
                    return
                }
                self.sessionActive = false
                self.probeJob?.stop()
                self.probing = false
                self.dashboard = nil
                if !preset && (status == 0 || self.phase == .stopping) {
                    let stopped = self.phase == .stopping
                    self.phase = .idle
                    self.message = stopped ? "Launch stopped." : "Launch session ended."
                } else if preset,
                          let response = try? JSONDecoder().decode(PresetResponse.self, from: data) {
                    self.fail(response.text)
                } else {
                    if preset { self.fail(self.detail(data, fallback: "The preset didn’t start.")) }
                    else { self.fail("The launch command exited with code \(status). Details are in Logs.") }
                }
            })
            if !preset {
                phase = .active
                message = "The launch request is running. Check its local URL before opening the app."
            }
        } catch {
            session = nil
            sessionActive = false
            fail("Flunky couldn’t start its local runtime.")
        }
    }

    func stopPreset() {
        guard let path = selected, let runtime, phase != .starting && phase != .stopping else { return }
        let id = generation
        let job = BridgeJob(runtime: runtime, arguments: ["preset-stop", path])
        phase = .stopping
        sessionActive = true
        dashboard = nil
        message = "Stopping the ChurnGuard services."
        do {
            try job.start(onEnd: { status, data in
                guard self.generation == id else { return }
                self.sessionActive = false
                if status == 0, let result = try? JSONDecoder().decode(PresetResponse.self, from: data), result.ok {
                    self.phase = .idle
                    self.message = result.text
                } else { self.fail(self.detail(data, fallback: "Flunky couldn’t stop the preset.")) }
            })
        } catch {
            sessionActive = false
            fail("Flunky couldn’t send the stop request.")
        }
    }

    func stop() {
        if presetSelected { stopPreset() }
        else {
            phase = .stopping
            message = "Stopping the launch command and its workers."
            session?.stop()
        }
    }

    func addressChanged() {
        guard !presetSelected else { return }
        probeJob?.stop()
        probeJob = nil
        probing = false
        dashboard = nil
        if sessionActive && phase == .responding {
            phase = .active
            message = "Check the new local URL before opening the app."
        }
    }

    func checkAddress() {
        guard sessionActive, !presetSelected, phase != .stopping, !probing, let runtime,
              let url = URL(string: localAddress.trimmingCharacters(in: .whitespacesAndNewlines)),
              Self.isLocal(url) else {
            message = "Enter a local HTTP URL, like http://127.0.0.1:3000."
            return
        }
        dashboard = nil
        phase = .active
        probing = true
        let job = BridgeJob(runtime: runtime, arguments: ["check", url.absoluteString])
        probeJob = job
        do {
            try job.start(onEnd: { status, data in
                guard self.probeJob === job, self.sessionActive, self.phase != .stopping else { return }
                self.probeJob = nil
                self.probing = false
                if status == 0, let result = try? JSONDecoder().decode(Probe.self, from: data), result.responding {
                    self.dashboard = url
                    self.phase = .responding
                    self.message = "The local URL responded. You can open it now."
                } else {
                    self.message = "That URL isn’t responding yet. Check the port shown in Logs and try again."
                }
            })
        } catch {
            probeJob = nil
            probing = false
            message = "Flunky couldn’t check this URL."
        }
    }

    func quit() { probeJob?.stop(); session?.stop() }

    private static func isLocal(_ url: URL) -> Bool {
        url.scheme == "http" && ["127.0.0.1", "localhost", "::1", "[::1]"].contains(url.host ?? "")
            && url.user == nil && url.password == nil && url.fragment == nil
    }
    private func detail(_ data: Data, fallback: String) -> String {
        let text = String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
        return text.isEmpty ? fallback : String(text.prefix(600))
    }
    private func fail(_ text: String) { phase = .failed; message = text }
}

private let ink = Color(red: 0.055, green: 0.065, blue: 0.11)
private let panel = Color(red: 0.092, green: 0.106, blue: 0.168)
private let violet = Color(red: 0.63, green: 0.57, blue: 1)
private let line = Color.white.opacity(0.12)

@main @MainActor struct FlunkyCockpit: App {
    @StateObject private var model = CockpitModel()
    var body: some Scene {
        WindowGroup("Flunky Cockpit") { CockpitView(model: model) }
            .defaultSize(width: 1040, height: 700)
    }
}

@MainActor struct CockpitView: View {
    @ObservedObject var model: CockpitModel
    @State private var confirmLaunch = false
    @State private var showLogs = false

    var body: some View {
        HStack(spacing: 0) {
            sidebar
            ScrollView {
                VStack(alignment: .leading, spacing: 22) {
                    hero
                    if model.selected == nil { empty }
                    else {
                        control
                        if let scan = model.scan { setup(scan) }
                        if !model.presetSelected && (model.sessionActive || !model.logs.isEmpty) { logCard }
                    }
                }
                .padding(32)
                .frame(maxWidth: 900)
                .frame(maxWidth: .infinity)
            }
        }
        .background(ink)
        .preferredColorScheme(.dark)
        .frame(minWidth: 810, minHeight: 570)
        .tint(violet)
        .onAppear {
            if model.selected == nil, let first = model.projects.first { model.select(first) }
        }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.willTerminateNotification)) { _ in
            model.quit()
        }
        .confirmationDialog("Run code from this project?", isPresented: $confirmLaunch, titleVisibility: .visible) {
            Button("Launch Project") { model.launch() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Only launch folders you trust. Flunky will run the selected local command in \(model.projectName).")
        }
    }

    private var sidebar: some View {
        VStack(alignment: .leading, spacing: 20) {
            HStack(spacing: 11) {
                Image(systemName: "command.circle.fill").font(.system(size: 30)).foregroundStyle(violet)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text("Flunky").font(.title3.bold())
                    Text("COCKPIT").font(.system(size: 10, weight: .semibold, design: .monospaced))
                        .tracking(3).foregroundStyle(.secondary)
                }
            }
            Button { model.pickFolder() } label: { Label("Add Project", systemImage: "plus") }
                .buttonStyle(.borderedProminent).keyboardShortcut("o", modifiers: .command)
                .disabled(model.sessionActive)
            Text("LOCAL PROJECTS").font(.system(size: 10, weight: .semibold, design: .monospaced))
                .tracking(2).foregroundStyle(.secondary)
            ScrollView {
                VStack(spacing: 8) {
                    ForEach(model.projects, id: \.self) { entry in
                        let name = URL(fileURLWithPath: entry).lastPathComponent
                        Button { model.select(entry) } label: {
                            HStack(spacing: 9) {
                                Image(systemName: "folder.fill").foregroundStyle(violet)
                                Text(name).font(.callout.weight(.semibold)).lineLimit(1)
                                Spacer(minLength: 0)
                                if model.selected == entry { Image(systemName: "chevron.right").font(.caption2) }
                            }
                            .padding(10)
                            .background(model.selected == entry ? violet.opacity(0.17) : .clear,
                                        in: RoundedRectangle(cornerRadius: 9))
                        }
                        .buttonStyle(.plain)
                        .disabled(model.sessionActive)
                        .help(entry)
                        .contextMenu { Button("Remove from Cockpit") { model.remove(entry) }.disabled(model.sessionActive) }
                    }
                }
            }
            Spacer(minLength: 0)
            Label("ON THIS MAC", systemImage: "laptopcomputer")
                .font(.system(size: 10, weight: .semibold, design: .monospaced))
                .tracking(2).foregroundStyle(.secondary).accessibilityLabel("Projects on this Mac")
        }
        .padding(22)
        .frame(width: 226)
        .background(panel)
        .overlay(alignment: .trailing) { Rectangle().fill(line).frame(width: 1) }
    }

    private var hero: some View {
        VStack(alignment: .leading, spacing: 13) {
            HStack {
                Text("PROJECT CONTROL").font(.system(size: 11, weight: .semibold, design: .monospaced))
                    .tracking(3).foregroundStyle(violet)
                Spacer()
                HStack(spacing: 7) {
                    Circle().fill(model.phase.color).frame(width: 7, height: 7).accessibilityHidden(true)
                    Text(model.phase.rawValue).font(.caption.weight(.semibold))
                }
                .padding(.horizontal, 10).padding(.vertical, 6)
                .background(.white.opacity(0.08), in: Capsule())
            }
            Text(model.projectName).font(.system(size: 40, weight: .bold, design: .rounded))
                .lineLimit(1).minimumScaleFactor(0.6)
            Text(model.selected ?? "One home for the things you build.")
                .font(.system(.callout, design: .monospaced)).foregroundStyle(.secondary)
                .lineLimit(2).textSelection(.enabled)
        }
        .padding(25)
        .background(
            LinearGradient(colors: [Color(red: 0.18, green: 0.14, blue: 0.31), panel],
                           startPoint: .topLeading, endPoint: .bottomTrailing),
            in: RoundedRectangle(cornerRadius: 18)
        )
        .overlay { RoundedRectangle(cornerRadius: 18).strokeBorder(line) }
    }

    private var empty: some View {
        card("Ready for your first project", icon: "folder.badge.plus") {
            Text("Add an existing Node or Python project. Cockpit will show its local launch options.")
                .foregroundStyle(.secondary)
            Button("Choose Folder…") { model.pickFolder() }.buttonStyle(.bordered)
        }
    }

    private var control: some View {
        card("Launch control", icon: "play.circle") {
            let count = model.choices.count + (model.scan?.preset == nil ? 0 : 1)
            if count > 1 && !model.sessionActive {
                Picker("Launcher", selection: $model.launcher) {
                    if let preset = model.scan?.preset { Text(preset.name).tag("preset") }
                    ForEach(model.choices) { command in Text(command.stack.capitalized).tag(command.stack) }
                }
            }
            if let command = model.command {
                Text(command.display).font(.system(.callout, design: .monospaced))
                    .foregroundStyle(violet).textSelection(.enabled)
            } else if model.presetSelected {
                Label("ChurnGuard API + Streamlit dashboard", systemImage: "point.3.connected.trianglepath.dotted")
                    .font(.callout).foregroundStyle(violet)
            }
            Text(model.message).font(.callout).foregroundStyle(.secondary).textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
            HStack {
                if model.sessionActive {
                    Button { model.stop() } label: { Label("Stop", systemImage: "stop.fill") }
                        .disabled(model.phase == .starting || model.phase == .stopping)
                } else {
                    Button { confirmLaunch = true } label: { Label("Launch", systemImage: "play.fill") }
                        .buttonStyle(.borderedProminent).disabled(!model.canLaunch)
                    if model.presetSelected {
                        Button("Stop Existing") { model.stopPreset() }.help("Stop an existing ChurnGuard preset session")
                    }
                    if let path = model.selected {
                        Button { model.select(path) } label: { Label("Rescan", systemImage: "arrow.clockwise") }
                            .disabled(model.phase == .inspecting)
                    }
                }
                if let url = model.dashboard {
                    Button { NSWorkspace.shared.open(url) } label: { Label("Open App", systemImage: "arrow.up.right") }
                        .buttonStyle(.borderedProminent)
                }
            }
            if model.sessionActive && !model.presetSelected && model.phase != .stopping {
                HStack {
                    TextField("http://127.0.0.1:3000", text: $model.localAddress)
                        .accessibilityLabel("Local app URL")
                        .onChange(of: model.localAddress) { _ in model.addressChanged() }
                    Button(model.probing ? "Checking…" : "Check URL") { model.checkAddress() }.disabled(model.probing)
                }
            }
        }
    }

    private func setup(_ scan: ProjectScan) -> some View {
        card("Project checks", icon: "checklist") {
            Label(scan.stacks.isEmpty ? "No supported project manifest found" : scan.stacks.joined(separator: " • "),
                  systemImage: scan.stacks.isEmpty ? "questionmark.circle" : "shippingbox")
                .foregroundStyle(.secondary)
            if scan.preset?.ready == false {
                Label("ChurnGuard needs its existing venv or .venv.", systemImage: "exclamationmark.circle")
                    .foregroundStyle(.secondary)
            }
            ForEach(Array(scan.notes.enumerated()), id: \.offset) { _, note in
                Label(note, systemImage: "info.circle").font(.callout).foregroundStyle(.secondary)
            }
            if let path = model.selected {
                Button { NSWorkspace.shared.selectFile(nil, inFileViewerRootedAtPath: path) } label: {
                    Label("Show in Finder", systemImage: "folder")
                }
            }
        }
    }

    private var logCard: some View {
        card("Logs", icon: "terminal") {
            DisclosureGroup("Show recent terminal output", isExpanded: $showLogs) {
                ScrollView {
                    Text(model.logs.isEmpty ? "No output yet." : model.logs)
                        .font(.system(.caption, design: .monospaced)).textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(maxHeight: 200)
                .padding(.top, 8)
            }
        }
    }

    private func card<Content: View>(_ title: String, icon: String,
                                     @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 13) {
            Label(title, systemImage: icon).font(.headline).foregroundStyle(violet)
                .accessibilityAddTraits(.isHeader)
            content()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(20)
        .background(panel, in: RoundedRectangle(cornerRadius: 15))
        .overlay { RoundedRectangle(cornerRadius: 15).strokeBorder(line) }
    }
}

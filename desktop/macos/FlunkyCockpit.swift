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
        add(url)
    }

    func add(_ url: URL) {
        guard !sessionActive else { return }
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

private let canvas = Color(red: 0.043, green: 0.052, blue: 0.068)
private let deck = Color(red: 0.074, green: 0.086, blue: 0.114)
private let edge = Color(red: 0.16, green: 0.18, blue: 0.22)
private let accent = Color(red: 0.83, green: 0.98, blue: 0.43)
private let muted = Color(red: 0.62, green: 0.66, blue: 0.72)

@main @MainActor struct FlunkyCockpit: App {
    @StateObject private var model = CockpitModel()
    var body: some Scene {
        WindowGroup("Flunky Cockpit") {
            CockpitView(model: model)
        }
        .windowStyle(.hiddenTitleBar)
        .defaultSize(width: 1130, height: 740)
    }
}

struct SignalArt: View {
    var live: Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    var body: some View {
        TimelineView(.animation(minimumInterval: 1.0 / 24.0, paused: !live || reduceMotion)) { time in
            Canvas { g, size in
                let seconds = live && !reduceMotion ? time.date.timeIntervalSinceReferenceDate : 0
                render(g, size, seconds)
            }
        }
        .mask { LinearGradient(colors: [.clear, .black, .black, .clear], startPoint: .leading, endPoint: .trailing) }
        .accessibilityHidden(true)
        .allowsHitTesting(false)
    }

    private func render(_ g: GraphicsContext, _ size: CGSize, _ t: Double) {
        let c = CGPoint(x: size.width * 0.58, y: size.height * 0.5)
        let unit = min(size.width, size.height)
        let r = unit * 0.38
        var grid = Path()
        for x in stride(from: 0.0, to: size.width, by: 21) {
            grid.move(to: CGPoint(x: x, y: 0)); grid.addLine(to: CGPoint(x: x, y: size.height))
        }
        for y in stride(from: 0.0, to: size.height, by: 21) {
            grid.move(to: CGPoint(x: 0, y: y)); grid.addLine(to: CGPoint(x: size.width, y: y))
        }
        g.stroke(grid, with: .color(accent.opacity(0.08)))
        for (i, scale) in [1.0, 0.84, 0.65, 0.42, 0.20].enumerated() {
            let rr = r * scale
            let circle = Path(ellipseIn: CGRect(x: c.x-rr, y: c.y-rr, width: 2*rr, height: 2*rr))
            g.stroke(circle, with: .color(accent.opacity(i.isMultiple(of: 2) ? 0.42 : 0.23)),
                     style: StrokeStyle(lineWidth: 1, dash: i == 0 ? [2, 6] : []))
        }
        let spin = t.truncatingRemainder(dividingBy: 9) / 9 * 360
        for ring in 0..<3 {
            let rr = r * (0.85 - Double(ring) * 0.21)
            let angle = spin * (ring == 1 ? -1 : 1) + (Double(ring) * 135) - 65
            var sweep = Path()
            sweep.addArc(center: c, radius: rr, startAngle: .degrees(angle),
                         endAngle: .degrees(angle + 78), clockwise: false)
            g.stroke(sweep, with: .color(accent.opacity(ring == 0 ? 0.85 : 0.55)),
                     style: StrokeStyle(lineWidth: ring == 0 ? 1.8 : 1.3, lineCap: .round))
            let a = angle * .pi / 180
            let p = CGPoint(x: c.x + cos(a)*rr, y: c.y + sin(a)*rr)
            g.fill(Path(ellipseIn: CGRect(x: p.x-3, y: p.y-3, width: 6, height: 6)), with: .color(accent))
        }
        var axis = Path()
        axis.move(to: CGPoint(x: c.x-r*1.16, y: c.y)); axis.addLine(to: CGPoint(x: c.x+r*1.16, y: c.y))
        axis.move(to: CGPoint(x: c.x, y: c.y-r*1.16)); axis.addLine(to: CGPoint(x: c.x, y: c.y+r*1.16))
        g.stroke(axis, with: .color(accent.opacity(0.27)), style: StrokeStyle(dash: [3, 6]))
        g.fill(Path(ellipseIn: CGRect(x: c.x-4, y: c.y-4, width: 8, height: 8)), with: .color(accent))
    }
}

@MainActor struct CockpitView: View {
    @ObservedObject var model: CockpitModel
    @FocusState private var searchFocused: Bool
    @State private var filter = ""
    @State private var confirmLaunch = false
    @State private var tab: Page = .mission
    enum Page: String, CaseIterable { case mission = "Overview", setup = "Setup", console = "Console" }

    private var filteredProjects: [String] {
        model.projects.filter { filter.isEmpty || URL(fileURLWithPath: $0).lastPathComponent.localizedCaseInsensitiveContains(filter) }
    }
    private var starter: URL? {
        let url = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Desktop/Flunky")
        return FileManager.default.fileExists(atPath: url.appendingPathComponent("pyproject.toml").path) ? url : nil
    }
    private var statusColor: Color {
        switch model.phase {
        case .responding: return accent
        case .failed: return Color(red: 1, green: 0.52, blue: 0.4)
        case .starting, .active, .inspecting, .stopping: return Color(red: 1, green: 0.76, blue: 0.38)
        case .idle: return model.canLaunch ? accent : muted
        }
    }

    var body: some View {
        HStack(spacing: 0) {
            sidebar
            VStack(spacing: 0) {
                toolbar
                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        if model.selected == nil { welcome }
                        else { workspace }
                    }
                    .padding(.horizontal, 30).padding(.top, 24).padding(.bottom, 26)
                    .frame(maxWidth: 1160)
                    .frame(maxWidth: .infinity, alignment: .top)
                }
                footer
            }
        }
        .background(canvas)
        .foregroundStyle(Color.white)
        .preferredColorScheme(.dark)
        .tint(accent)
        .frame(minWidth: 860, minHeight: 610)
        .onAppear {
            if model.selected == nil, let recent = model.projects.first { model.select(recent) }
        }
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.willTerminateNotification)) { _ in model.quit() }
        .confirmationDialog("Run code from this project?", isPresented: $confirmLaunch, titleVisibility: .visible) {
            Button("Launch Project") { model.launch() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Only launch folders you trust. Flunky will run the selected command in \(model.projectName).")
        }
    }

    private var sidebar: some View {
        VStack(alignment: .leading, spacing: 17) {
            HStack(spacing: 9) {
                ZStack {
                    RoundedRectangle(cornerRadius: 9).fill(accent).frame(width: 33, height: 33)
                    Image(systemName: "bolt.fill").font(.system(size: 15, weight: .black)).foregroundStyle(canvas)
                }.accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 1) {
                    Text("flunky").font(.system(size: 20, weight: .heavy, design: .monospaced))
                    meta("COCKPIT", color: muted)
                }
            }
            HStack(spacing: 7) {
                Image(systemName: "magnifyingglass").font(.caption)
                TextField("Find a project", text: $filter).textFieldStyle(.plain)
                    .font(.system(size: 12)).focused($searchFocused)
                    .accessibilityLabel("Filter projects")
            }
            .foregroundStyle(muted).padding(9)
            .background(canvas, in: RoundedRectangle(cornerRadius: 7))
            .overlay { RoundedRectangle(cornerRadius: 7).strokeBorder(edge) }
            HStack {
                meta("PROJECTS", color: muted)
                Spacer()
                Button { model.pickFolder(); tab = .mission } label: { Image(systemName: "plus") }
                    .buttonStyle(.plain).keyboardShortcut("o", modifiers: .command)
                    .disabled(model.sessionActive)
                    .help("Add project (⌘O)").accessibilityLabel("Add project")
            }
            if model.projects.isEmpty {
                Text("Your folders will appear here.").font(.caption).foregroundStyle(muted)
            } else if filteredProjects.isEmpty {
                Text("No matching projects.").font(.caption).foregroundStyle(muted)
            }
            ScrollView {
                VStack(spacing: 6) {
                    ForEach(filteredProjects, id: \.self) { entry in projectRow(entry) }
                }
            }
            Spacer(minLength: 0)
            if model.sessionActive {
                Label("One project running", systemImage: "waveform.path").font(.caption).foregroundStyle(accent)
            }
            Button { searchFocused = true } label: {
                HStack { meta("FIND PROJECT", color: muted); Spacer(); keycap("⌘K") }
            }
            .buttonStyle(.plain).keyboardShortcut("k", modifiers: .command)
        }
        .padding(.horizontal, 16).padding(.top, 50).padding(.bottom, 17)
        .frame(width: 216)
        .background(deck)
        .overlay(alignment: .trailing) { Rectangle().fill(edge).frame(width: 1) }
    }

    private func projectRow(_ entry: String) -> some View {
        let url = URL(fileURLWithPath: entry)
        let selected = model.selected == entry
        return Button { model.select(entry); tab = .mission } label: {
            HStack(spacing: 9) {
                Image(systemName: selected ? "folder.fill" : "folder").font(.system(size: 12))
                    .foregroundStyle(selected ? accent : muted)
                VStack(alignment: .leading, spacing: 3) {
                    Text(url.lastPathComponent).font(.system(size: 12, weight: .semibold)).lineLimit(1)
                    Text(url.deletingLastPathComponent().lastPathComponent).font(.caption2)
                        .foregroundStyle(muted).lineLimit(1)
                }
                Spacer(minLength: 0)
                if selected { Circle().fill(accent).frame(width: 5, height: 5).accessibilityHidden(true) }
            }
            .padding(9)
            .background(selected ? accent.opacity(0.09) : .clear, in: RoundedRectangle(cornerRadius: 8))
            .overlay { RoundedRectangle(cornerRadius: 8).strokeBorder(selected ? accent.opacity(0.28) : .clear) }
        }
        .buttonStyle(.plain)
        .disabled(model.sessionActive)
        .help(entry)
        .contextMenu {
            Button("Reveal in Finder") { NSWorkspace.shared.selectFile(entry, inFileViewerRootedAtPath: "") }
            Button("Remove from Cockpit", role: .destructive) { model.remove(entry) }.disabled(model.sessionActive)
        }
    }

    private var toolbar: some View {
        HStack(spacing: 15) {
            Image(systemName: "square.grid.2x2").foregroundStyle(accent)
            Text("Workspace").font(.system(size: 13, weight: .semibold))
            if model.selected != nil {
                Image(systemName: "chevron.right").font(.caption2).foregroundStyle(muted)
                Text(model.projectName).font(.system(size: 13)).lineLimit(1).foregroundStyle(muted)
            }
            Spacer()
            if let path = model.selected {
                Button { model.select(path); tab = .mission } label: {
                    Image(systemName: "arrow.clockwise").padding(6)
                }
                .buttonStyle(.plain).disabled(model.sessionActive || model.phase == .inspecting)
                .accessibilityLabel("Rescan project").help("Rescan project")
            }
            Label("On this Mac", systemImage: "laptopcomputer").font(.caption).foregroundStyle(muted)
        }
        .padding(.horizontal, 28).frame(height: 52)
        .overlay(alignment: .bottom) { Rectangle().fill(edge).frame(height: 1) }
    }

    private var welcome: some View {
        VStack(alignment: .leading, spacing: 16) {
            hero(kicker: "LOCAL DEVELOPER WORKSPACE", title: "From folder\nto running.",
                 subtitle: "Pick a project. See how it starts. Open it when it’s ready.")
            HStack(spacing: 10) {
                action("Add a project", icon: "folder.badge.plus", bright: true) { model.pickFolder(); tab = .mission }
                    .keyboardShortcut(.return, modifiers: .command)
                if let starter {
                    action("Add Flunky", icon: "shippingbox") { model.add(starter); tab = .mission }
                }
                Spacer()
            }
            HStack(spacing: 10) {
                milestone("01", "Pick a folder", "Start with an existing repo.", icon: "folder")
                milestone("02", "See what runs", "Inspect first. Nothing runs yet.", icon: "checklist")
                milestone("03", "Open your app", "Check the local URL after launch.", icon: "arrow.up.right")
            }
        }
    }

    private var workspace: some View {
        VStack(alignment: .leading, spacing: 14) {
            hero(kicker: "PROJECT / " + (model.scan?.stacks.joined(separator: " · ").uppercased() ?? "LOCAL"),
                 title: model.projectName,
                 subtitle: model.selected.map { ($0 as NSString).abbreviatingWithTildeInPath } ?? "")
            HStack(spacing: 10) {
                if let url = model.dashboard {
                    action("Open app", icon: "arrow.up.right", bright: true) { NSWorkspace.shared.open(url) }
                        .keyboardShortcut(.return, modifiers: .command)
                } else if !model.sessionActive {
                    action("Launch project", icon: "play.fill", bright: true) { confirmLaunch = true }
                        .keyboardShortcut(.return, modifiers: .command)
                        .disabled(!model.canLaunch)
                }
                if model.sessionActive {
                    action("Stop", icon: "stop.fill") { model.stop() }
                        .disabled(model.phase == .starting || model.phase == .stopping)
                } else if model.presetSelected {
                    action("Stop existing", icon: "stop.circle") { model.stopPreset() }
                }
                if let path = model.selected {
                    action("Show folder", icon: "folder") { NSWorkspace.shared.selectFile(path, inFileViewerRootedAtPath: "") }
                }
                Spacer(minLength: 0)
                keycap("⌘↵")
            }
            if model.sessionActive && !model.presetSelected && model.phase != .stopping { addressBar }
            HStack(spacing: 18) {
                ForEach(Page.allCases, id: \.self) { page in
                    if page != .console || !model.presetSelected {
                        Button { tab = page } label: {
                            VStack(spacing: 8) {
                                Text(page.rawValue).font(.system(size: 13, weight: .semibold))
                                    .foregroundStyle(tab == page ? accent : muted)
                                Rectangle().fill(tab == page ? accent : .clear).frame(height: 2)
                            }
                            .fixedSize(horizontal: true, vertical: false)
                        }
                        .buttonStyle(.plain)
                        .accessibilityAddTraits(tab == page ? .isSelected : [])
                    }
                }
                Spacer()
            }
            .overlay(alignment: .bottom) { Rectangle().fill(edge.opacity(0.5)).frame(height: 1) }
            switch tab {
            case .mission: overview
            case .setup: setup
            case .console: console
            }
        }
    }

    private func hero(kicker: String, title: String, subtitle: String) -> some View {
        ZStack(alignment: .trailing) {
            LinearGradient(colors: [deck, Color(red: 0.10, green: 0.15, blue: 0.105), canvas],
                           startPoint: .leading, endPoint: .trailing)
            SignalArt(live: model.sessionActive).frame(width: 310)
            VStack(alignment: .leading, spacing: 9) {
                HStack(spacing: 10) {
                    meta(kicker, color: accent).lineLimit(1)
                    Spacer()
                    statusBadge
                }
                Text(title).font(.system(size: title.contains("\n") ? 49 : 54, weight: .black, design: .default))
                    .tracking(-2.3).lineLimit(2).minimumScaleFactor(0.60)
                    .accessibilityAddTraits(.isHeader)
                Text(subtitle).lineLimit(2).font(.system(size: 13, weight: .medium))
                    .foregroundStyle(muted).textSelection(.enabled)
            }
            .padding(22).frame(maxWidth: .infinity, alignment: .leading)
        }
        .frame(height: title.contains("\n") ? 250 : 188)
        .clipShape(RoundedRectangle(cornerRadius: 13))
        .overlay { RoundedRectangle(cornerRadius: 13).strokeBorder(edge) }
    }

    private var statusBadge: some View {
        HStack(spacing: 6) {
            Circle().fill(statusColor).frame(width: 6, height: 6).accessibilityHidden(true)
            Text(model.canLaunch ? "Ready to launch" : model.phase.rawValue)
                .font(.system(size: 11, weight: .semibold)).lineLimit(1)
        }
        .foregroundStyle(statusColor).padding(.vertical, 6).padding(.horizontal, 8)
        .background(canvas.opacity(0.88), in: Capsule())
        .overlay { Capsule().strokeBorder(statusColor.opacity(0.38)) }
    }

    private var overview: some View {
        VStack(alignment: .leading, spacing: 11) {
            HStack(spacing: 10) {
                milestone("01", "Inspected", model.scan == nil ? "Waiting for project details" : "Manifest read",
                          icon: "checkmark.seal", active: model.scan != nil)
                milestone("02", "Launch", model.phase == .responding ? "Running" : model.sessionActive ? model.phase.rawValue : "Waiting for your go-ahead",
                          icon: "bolt", active: model.sessionActive)
                milestone("03", "Local URL", model.dashboard == nil ? "Not verified yet" : "Responding",
                          icon: "point.3.connected.trianglepath.dotted", active: model.dashboard != nil)
            }
            tile {
                VStack(alignment: .leading, spacing: 8) {
                    meta("LAUNCHER")
                    let options = model.choices.count + (model.scan?.preset == nil ? 0 : 1)
                    if options > 1 && !model.sessionActive {
                        Picker("Launcher", selection: $model.launcher) {
                            if let preset = model.scan?.preset { Text(preset.name).tag("preset") }
                            ForEach(model.choices) { Text($0.stack.capitalized).tag($0.stack) }
                        }
                        .labelsHidden().accessibilityLabel("Launcher")
                    }
                    if let command = model.command {
                        Text(command.display).font(.system(.callout, design: .monospaced))
                            .foregroundStyle(accent).textSelection(.enabled)
                    } else if model.presetSelected {
                        Label(model.scan?.preset?.name ?? "ChurnGuard", systemImage: "point.3.connected.trianglepath.dotted")
                            .font(.callout).foregroundStyle(accent)
                    }
                    Text(model.message).font(.callout).foregroundStyle(muted)
                        .fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
                }
            }
        }
    }

    private var setup: some View {
        tile {
            VStack(alignment: .leading, spacing: 12) {
                meta("PROJECT SETUP")
                if model.scan?.preset?.ready == false {
                    Label("ChurnGuard needs its existing venv or .venv.", systemImage: "exclamationmark.circle").foregroundStyle(muted)
                }
                if let notes = model.scan?.notes, !notes.isEmpty {
                    ForEach(Array(notes.enumerated()), id: \.offset) { _, note in
                        Label(note, systemImage: "info.circle").font(.callout).foregroundStyle(muted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                } else {
                    Text(model.scan == nil ? "No inspection results yet." : "Flunky didn’t detect any setup gaps.")
                        .font(.callout).foregroundStyle(muted)
                }
                Text("Inspection only reads project manifests. It never installs dependencies or runs a script.")
                    .font(.caption).foregroundStyle(muted)
            }
        }
    }

    private var console: some View {
        tile {
            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    meta("LOCAL OUTPUT")
                    Spacer()
                    action("Copy", icon: "document.on.document") {
                        NSPasteboard.general.clearContents()
                        NSPasteboard.general.setString(model.logs, forType: .string)
                    }.disabled(model.logs.isEmpty)
                }
                ScrollView {
                    Text(model.logs.isEmpty ? "Output appears here after a launch." : model.logs)
                        .font(.system(size: 12, design: .monospaced)).foregroundStyle(muted)
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                .frame(minHeight: 90, maxHeight: 240)
            }
        }
    }

    private var addressBar: some View {
        HStack(spacing: 9) {
            Image(systemName: "link").foregroundStyle(accent).accessibilityHidden(true)
            TextField("http://127.0.0.1:3000", text: $model.localAddress)
                .textFieldStyle(.plain).font(.system(.callout, design: .monospaced))
                .accessibilityLabel("Local app URL")
                .onChange(of: model.localAddress) { _ in model.addressChanged() }
                .onSubmit { if !model.probing { model.checkAddress() } }
            action(model.probing ? "Checking…" : "Check URL", icon: "waveform.path") { model.checkAddress() }
                .disabled(model.probing)
        }
        .padding(9).background(deck, in: RoundedRectangle(cornerRadius: 9))
        .overlay { RoundedRectangle(cornerRadius: 9).strokeBorder(edge) }
    }

    private var footer: some View {
        HStack {
            Circle().fill(accent.opacity(0.85)).frame(width: 5, height: 5).accessibilityHidden(true)
            meta("LOCAL MODE", color: muted)
            Spacer()
            if model.selected != nil && !model.presetSelected {
                Button { tab = tab == .console ? .mission : .console } label: {
                    HStack(spacing: 7) { meta("CONSOLE", color: muted); keycap("⌘L") }
                }.buttonStyle(.plain).keyboardShortcut("l", modifiers: .command)
            }
            keycap("⌘O").help("Add project")
        }
        .padding(.horizontal, 24).frame(height: 33)
        .overlay(alignment: .top) { Rectangle().fill(edge).frame(height: 1) }
    }

    private func milestone(_ number: String, _ title: String, _ detail: String, icon: String, active: Bool = false) -> some View {
        tile {
            VStack(alignment: .leading, spacing: 6) {
                HStack {
                    Image(systemName: icon).foregroundStyle(active ? accent : muted).accessibilityHidden(true)
                    Spacer()
                    meta(number, color: muted)
                }
                Text(title).font(.system(size: 13, weight: .semibold))
                Text(detail).font(.caption).foregroundStyle(muted).lineLimit(2)
            }
        }
    }

    private func meta(_ text: String, color: Color = accent) -> some View {
        Text(text).font(.system(size: 10, weight: .semibold, design: .monospaced))
            .tracking(1.3).foregroundStyle(color)
    }
    private func keycap(_ text: String) -> some View {
        Text(text).font(.system(size: 10, weight: .semibold, design: .monospaced)).foregroundStyle(muted)
            .padding(.horizontal, 5).padding(.vertical, 2)
            .overlay { RoundedRectangle(cornerRadius: 4).strokeBorder(edge) }
    }
    private func tile<Content: View>(@ViewBuilder _ content: () -> Content) -> some View {
        content().frame(maxWidth: .infinity, alignment: .leading)
            .padding(13).background(deck, in: RoundedRectangle(cornerRadius: 10))
            .overlay { RoundedRectangle(cornerRadius: 10).strokeBorder(edge) }
    }
    private func action(_ title: String, icon: String, bright: Bool = false,
                        perform: @escaping () -> Void) -> some View {
        Button(action: perform) {
            Label(title, systemImage: icon).font(.system(size: 12, weight: .bold))
                .lineLimit(1).padding(.vertical, 8).padding(.horizontal, 11)
                .foregroundStyle(bright ? canvas : Color.white)
                .background(bright ? accent : deck, in: RoundedRectangle(cornerRadius: 7))
                .overlay { RoundedRectangle(cornerRadius: 7).strokeBorder(bright ? .clear : edge) }
                .contentShape(RoundedRectangle(cornerRadius: 7))
        }.buttonStyle(DeckButtonStyle())
    }
}

struct DeckButtonStyle: ButtonStyle {
    @Environment(\.isEnabled) private var isEnabled
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .opacity(isEnabled ? (configuration.isPressed ? 0.76 : 1) : 0.43)
            .scaleEffect(configuration.isPressed && !reduceMotion ? 0.98 : 1)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.12), value: configuration.isPressed)
    }
}

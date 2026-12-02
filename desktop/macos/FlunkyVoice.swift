import AppKit
import AVFoundation
import Carbon

final class FlunkyApp: NSObject, NSApplicationDelegate {
    var status: NSStatusItem!
    var window: NSWindow!
    var text: NSTextView!
    var heading: NSTextField!
    var sendButton: NSButton!
    var talkButton: NSButton!
    var cancelButton: NSButton!
    var editAccess: NSButton!
    var projectLabel: NSTextField!
    var shortcutLabel: NSTextField!
    var accessLabel: NSTextField!
    var voiceMenu: NSMenu!
    var meter: NSProgressIndicator!
    var previewToken: String?
    var dashboardURL: URL?
    var languageMenu: NSMenu!
    var requestLanguage: String {
        UserDefaults.standard.string(forKey: "recognitionLanguage") ?? ""
    }
    var projectVocabulary: String {
        UserDefaults.standard.string(forKey: "vocabulary:" + folder) ?? ""
    }
    var meterTimer: Timer?
    let mint = NSColor(srgbRed: 0.49, green: 0.93, blue: 0.74, alpha: 1)
    let muted = NSColor(srgbRed: 0.66, green: 0.73, blue: 0.81, alpha: 1)
    var recorder: AVAudioRecorder?
    var audioURL: URL?
    var work: Process?
    var recordTimer: Timer?
    var chordTimer: Timer?
    var firstKey: EventHotKeyRef?
    var secondKey: EventHotKeyRef?
    var secondControlKey: EventHotKeyRef?
    var handler: EventHandlerRef?
    var localKeyMonitor: Any?
    var reviewing = false
    var confirmation = false
    var requestingPermission = false
    var permissionToken = UUID()
    var pendingGoal = ""
    let speech = AVSpeechSynthesizer()
    var config: [String: String] = [:]
    var folder: String {
        get { UserDefaults.standard.string(forKey: "projectFolder") ?? config["folder"] ?? "" }
        set { UserDefaults.standard.set(newValue, forKey: "projectFolder") }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        guard let url = Bundle.main.url(forResource: "runtime", withExtension: "json"),
              let data = try? Data(contentsOf: url),
              let values = try? JSONDecoder().decode([String: String].self, from: data) else {
            NSApp.terminate(nil); return
        }
        config = values
        buildWindow()
        status = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        status.button?.title = "Flunky"
        let menu = NSMenu()
        menu.addItem(withTitle: "Talk — Control+A, then S", action: #selector(toggle), keyEquivalent: "")
        menu.addItem(withTitle: "Show Flunky", action: #selector(show), keyEquivalent: "")
        menu.addItem(withTitle: "Choose project…", action: #selector(chooseFolder), keyEquivalent: "")
        voiceMenu = NSMenu(title: "Voice")
        let voiceItem = NSMenuItem(title: "Speaking voice", action: nil, keyEquivalent: "")
        voiceItem.submenu = voiceMenu
        menu.addItem(voiceItem)
        buildVoiceMenu()
        languageMenu = NSMenu(title: "Recognition language")
        let languageItem = NSMenuItem(title: "Recognition language", action: nil, keyEquivalent: "")
        languageItem.submenu = languageMenu
        menu.addItem(languageItem)
        buildLanguageMenu()
        menu.addItem(withTitle: "Project vocabulary…", action: #selector(editVocabulary), keyEquivalent: "")
        menu.addItem(.separator())
        menu.addItem(withTitle: "Start ChurnGuard", action: #selector(startServices), keyEquivalent: "")
        menu.addItem(withTitle: "Stop ChurnGuard", action: #selector(stopServices), keyEquivalent: "")
        menu.addItem(withTitle: "Activity history", action: #selector(showHistory), keyEquivalent: "")
        menu.addItem(.separator())
        menu.addItem(withTitle: "Quit Flunky", action: #selector(quit), keyEquivalent: "q")
        for item in menu.items { item.target = self }
        status.menu = menu
        var event = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        InstallEventHandler(GetApplicationEventTarget(), { _, event, context in
            guard let context = context, let event = event else { return noErr }
            var id = EventHotKeyID()
            GetEventParameter(event, EventParamName(kEventParamDirectObject), EventParamType(typeEventHotKeyID), nil,
                              MemoryLayout<EventHotKeyID>.size, nil, &id)
            let app = Unmanaged<FlunkyApp>.fromOpaque(context).takeUnretainedValue()
            if id.id == 1 { app.armChord() } else { app.clearChord(); app.toggle() }
            return noErr
        }, 1, &event, Unmanaged.passUnretained(self).toOpaque(), &handler)
        // App-targeted key events can go directly to AppKit instead of Carbon.
        localKeyMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] key in
            guard let self = self else { return key }
            let modifiers = key.modifierFlags.intersection([.command, .control, .option, .shift])
            if key.keyCode == kVK_ANSI_A && modifiers == .control {
                if !key.isARepeat { self.armChord() }
                return nil
            }
            if key.keyCode == kVK_ANSI_S && self.chordTimer?.isValid == true &&
                (modifiers.isEmpty || modifiers == .control) {
                self.clearChord()
                self.toggle()
                return nil
            }
            return key
        }
        let code = RegisterEventHotKey(UInt32(kVK_ANSI_A), UInt32(controlKey), EventHotKeyID(signature: 0x464C4E4B, id: 1), GetApplicationEventTarget(), 0, &firstKey)
        if code != noErr {
            shortcutLabel.stringValue = "Shortcut unavailable"
            display("Ready to listen", "Use Start talking to record your request.")
        } else {
            display("Ready to listen", "Start talking to record a request. You can review what Flunky heard before sending it to Codex.")
        }
    }

    func buildWindow() {
        let width: CGFloat = 560
        let height: CGFloat = 412
        window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: width, height: height),
            styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false
        )
        window.title = "Flunky Voice"
        window.minSize = NSSize(width: width, height: height)
        window.isReleasedWhenClosed = false
        window.backgroundColor = NSColor(srgbRed: 0.065, green: 0.09, blue: 0.14, alpha: 1)
        window.appearance = NSAppearance(named: .darkAqua)
        window.center()
        let content = window.contentView!
        let mark = NSImageView(frame: NSRect(x: 21, y: 341, width: 54, height: 54))
        mark.image = NSApp.applicationIconImage
        mark.imageScaling = .scaleProportionallyUpOrDown
        mark.autoresizingMask = [.minYMargin]
        content.addSubview(mark)

        heading = NSTextField(labelWithString: "")
        heading.font = .systemFont(ofSize: 23, weight: .semibold)
        heading.frame = NSRect(x: 84, y: 365, width: 350, height: 28)
        heading.autoresizingMask = [.width, .minYMargin]
        content.addSubview(heading)
        projectLabel = NSTextField(labelWithString: "")
        projectLabel.textColor = muted
        projectLabel.lineBreakMode = .byTruncatingMiddle
        projectLabel.frame = NSRect(x: 85, y: 343, width: 350, height: 18)
        projectLabel.autoresizingMask = [.width, .minYMargin]
        content.addSubview(projectLabel)

        let project = NSButton(title: "Change project…", target: self, action: #selector(chooseFolder))
        project.frame = NSRect(x: 421, y: 351, width: 117, height: 28)
        project.autoresizingMask = [.minXMargin, .minYMargin]
        content.addSubview(project)

        meter = NSProgressIndicator(frame: NSRect(x: 26, y: 320, width: 508, height: 8))
        meter.isIndeterminate = false
        meter.maxValue = 1
        meter.isHidden = true
        meter.autoresizingMask = [.width, .minYMargin]
        content.addSubview(meter)

        let scroll = NSScrollView(frame: NSRect(x: 24, y: 137, width: 512, height: 175))
        scroll.hasVerticalScroller = true
        scroll.autoresizingMask = [.width, .height]
        scroll.wantsLayer = true
        scroll.layer?.cornerRadius = 12
        scroll.layer?.borderWidth = 1
        scroll.layer?.borderColor = NSColor.white.withAlphaComponent(0.12).cgColor
        text = NSTextView(frame: scroll.bounds)
        text.isRichText = false
        text.font = .systemFont(ofSize: 15)
        text.textColor = .white
        text.insertionPointColor = mint
        text.backgroundColor = NSColor.white.withAlphaComponent(0.045)
        text.textContainerInset = NSSize(width: 15, height: 14)
        text.autoresizingMask = [.width]
        scroll.documentView = text
        content.addSubview(scroll)

        accessLabel = NSTextField(labelWithString: "Project only  ·  Read-only  ·  Command internet off")
        accessLabel.textColor = muted
        accessLabel.font = .systemFont(ofSize: 12, weight: .medium)
        accessLabel.frame = NSRect(x: 26, y: 109, width: 508, height: 18)
        accessLabel.autoresizingMask = [.width]
        content.addSubview(accessLabel)

        editAccess = NSButton(checkboxWithTitle: "Preview file edits before applying", target: self, action: #selector(updateAccess))
        editAccess.frame = NSRect(x: 24, y: 79, width: 510, height: 24)
        editAccess.isHidden = true
        content.addSubview(editAccess)

        talkButton = NSButton(title: "Start talking", target: self, action: #selector(toggle))
        talkButton.frame = NSRect(x: 23, y: 19, width: 129, height: 34)
        talkButton.bezelColor = mint
        shortcutLabel = NSTextField(labelWithString: "⌃A then S")
        shortcutLabel.textColor = muted
        shortcutLabel.frame = NSRect(x: 159, y: 26, width: 115, height: 18)
        sendButton = NSButton(title: "Send to Codex", target: self, action: #selector(send))
        sendButton.frame = NSRect(x: 400, y: 19, width: 137, height: 34)
        sendButton.autoresizingMask = [.minXMargin]
        sendButton.isHidden = true
        cancelButton = NSButton(title: "Cancel", target: self, action: #selector(cancel))
        cancelButton.frame = NSRect(x: 302, y: 19, width: 96, height: 34)
        cancelButton.autoresizingMask = [.minXMargin]
        cancelButton.isHidden = true
        [talkButton, shortcutLabel, sendButton, cancelButton].forEach { content.addSubview($0!) }
    }

    @objc func show() {
        NSApp.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
    }

    @objc func updateAccess() {
        let mode = editAccess.state == .on ? "Preview first" : "Read-only"
        accessLabel.stringValue = "Project only  ·  \(mode)  ·  Command internet off"
    }

    func display(_ title: String, _ message: String, working: Bool = false) {
        heading.stringValue = title
        text.string = message
        let project = folder.isEmpty ? "Choose a project" : URL(fileURLWithPath: folder).lastPathComponent
        projectLabel.stringValue = project
        projectLabel.toolTip = folder
        let recording = recorder != nil
        let canReview = reviewing && !confirmation && !recording && !working
        let isPreview = previewToken != nil && !working
        let canOpenDashboard = dashboardURL != nil && !working && !canReview && !recording
        let launching = canReview && serviceAction(message) != nil
        text.isEditable = canReview
        text.font = isPreview ? .monospacedSystemFont(ofSize: 13, weight: .regular) : .systemFont(ofSize: 15)
        sendButton.isHidden = !(canReview || isPreview || canOpenDashboard)
        sendButton.isEnabled = !sendButton.isHidden
        sendButton.title = isPreview ? "Apply changes" : (canOpenDashboard ? "Open dashboard" : (launching ? "Run locally" : "Send to Codex"))
        editAccess.isHidden = !canReview || launching
        cancelButton.isHidden = !(canReview || recording || working || isPreview)
        cancelButton.title = isPreview ? "Discard" : (working ? "Stop task" : "Cancel")
        talkButton.title = recording ? "Stop recording" : (canReview ? "Confirm by voice" : "Start talking")
        talkButton.isEnabled = !working && !isPreview
        meter.isHidden = !recording
        updateAccess()
        if launching { accessLabel.stringValue = "Local ChurnGuard launcher  ·  Loopback only" }
        show()
    }

    func buildLanguageMenu() {
        languageMenu.removeAllItems()
        for (title, value) in [("Auto detect", ""), ("English", "en"), ("Hindi", "hi")] {
            let item = NSMenuItem(title: title, action: #selector(selectLanguage(_:)), keyEquivalent: "")
            item.target = self
            item.representedObject = value
            item.state = requestLanguage == value ? .on : .off
            languageMenu.addItem(item)
        }
    }

    @objc func selectLanguage(_ item: NSMenuItem) {
        UserDefaults.standard.set(item.representedObject, forKey: "recognitionLanguage")
        buildLanguageMenu()
    }

    @objc func editVocabulary() {
        guard work == nil && recorder == nil else { return }
        let dialog = NSAlert()
        dialog.messageText = "Project vocabulary"
        dialog.informativeText = "Add project names and technical terms, separated by commas."
        let words = NSTextField(string: projectVocabulary)
        words.frame = NSRect(x: 0, y: 0, width: 300, height: 24)
        dialog.accessoryView = words
        dialog.addButton(withTitle: "Save")
        dialog.addButton(withTitle: "Cancel")
        show()
        if dialog.runModal() == .alertFirstButtonReturn {
            UserDefaults.standard.set(String(words.stringValue.prefix(400)), forKey: "vocabulary:" + folder)
        }
    }

    func serviceAction(_ goal: String) -> String? {
        let name = URL(fileURLWithPath: folder).lastPathComponent.lowercased()
        guard name == "churnguard" else { return nil }
        let words = goal.lowercased().components(separatedBy: CharacterSet.alphanumerics.inverted)
            .filter { !$0.isEmpty }.joined(separator: " ").replacingOccurrences(of: "churn guard", with: "churnguard")
        if ["start churnguard", "launch churnguard", "run churnguard"].contains(words) { return "start" }
        if words == "stop churnguard" { return "stop" }
        return nil
    }

    @objc func startServices() { runServices("start") }
    @objc func stopServices() { runServices("stop") }

    func runServices(_ action: String) {
        guard work == nil && recorder == nil && previewToken == nil && !requestingPermission else { return }
        reviewing = false
        dashboardURL = nil
        editAccess.state = .off
        display(action == "start" ? "Starting ChurnGuard…" : "Stopping ChurnGuard…", "Checking the local API and dashboard.", working: true)
        bridge(["action": action, "folder": folder]) { ok, result, details in
            self.dashboardURL = (details["url"] as? String).flatMap(URL.init(string:))
            self.display(ok ? "ChurnGuard" : "Launcher needs attention", result)
            self.say(ok ? (action == "start" ? "ChurnGuard is ready. The API and dashboard are responding." : "ChurnGuard has stopped.") : result)
        }
    }

    @objc func showHistory() {
        guard work == nil && recorder == nil && previewToken == nil && !requestingPermission else { return }
        reviewing = false
        dashboardURL = nil
        bridge(["action": "history"]) { ok, result, _ in
            self.display(ok ? "Activity history" : "History unavailable", result)
        }
    }

    func buildVoiceMenu() {
        voiceMenu.removeAllItems()
        let automatic = NSMenuItem(title: "Automatic", action: #selector(selectVoice(_:)), keyEquivalent: "")
        automatic.target = self
        automatic.state = UserDefaults.standard.string(forKey: "speechVoice") == nil ? .on : .off
        voiceMenu.addItem(automatic)
        let voices = AVSpeechSynthesisVoice.speechVoices()
            .filter { $0.language.hasPrefix("en-") && !$0.name.contains("(Novelty)") }
            .sorted { ($0.quality.rawValue, $0.name) > ($1.quality.rawValue, $1.name) }
        for voice in voices {
            let quality = voice.quality == .premium ? "Premium" : (voice.quality == .enhanced ? "Enhanced" : voice.language)
            let item = NSMenuItem(title: "\(voice.name) · \(quality)", action: #selector(selectVoice(_:)), keyEquivalent: "")
            item.target = self
            item.representedObject = voice.identifier
            item.state = UserDefaults.standard.string(forKey: "speechVoice") == voice.identifier ? .on : .off
            voiceMenu.addItem(item)
        }
    }

    @objc func selectVoice(_ item: NSMenuItem) {
        UserDefaults.standard.set(item.representedObject as? String, forKey: "speechVoice")
        buildVoiceMenu()
        if recorder == nil { say("Hi, I’m Flunky. I’m ready when you are.") }
    }

    func say(_ words: String) {
        speech.stopSpeaking(at: .immediate)
        let clean = words.replacingOccurrences(of: #"`([^`]+)`"#, with: "$1", options: .regularExpression)
            .replacingOccurrences(of: #"(?m)^\s*(#{1,6} |[-*] )"#, with: "", options: .regularExpression)
            .replacingOccurrences(of: "**", with: "")
        let utterance = AVSpeechUtterance(string: clean)
        let preferred = UserDefaults.standard.string(forKey: "speechVoice")
        utterance.voice = preferred.flatMap(AVSpeechSynthesisVoice.init(identifier:)) ??
            AVSpeechSynthesisVoice.speechVoices().filter { $0.language.hasPrefix("en-") && $0.quality != .default }
                .max { $0.quality.rawValue < $1.quality.rawValue } ??
            AVSpeechSynthesisVoice(language: "en-IN")
        utterance.rate = AVSpeechUtteranceDefaultSpeechRate * 0.92
        speech.speak(utterance)
    }

    func armChord() {
        clearChord()
        let target = GetApplicationEventTarget()
        RegisterEventHotKey(UInt32(kVK_ANSI_S), 0, EventHotKeyID(signature: 0x464C4E4B, id: 2), target, 0, &secondKey)
        RegisterEventHotKey(UInt32(kVK_ANSI_S), UInt32(controlKey), EventHotKeyID(signature: 0x464C4E4B, id: 3), target, 0, &secondControlKey)
        chordTimer = Timer.scheduledTimer(withTimeInterval: 1.5, repeats: false) { _ in self.clearChord() }
    }
    func clearChord() {
        chordTimer?.invalidate()
        if let key = secondKey { UnregisterEventHotKey(key) }; secondKey = nil
        if let key = secondControlKey { UnregisterEventHotKey(key) }; secondControlKey = nil
    }
    @objc func chooseFolder() {
        guard work == nil && recorder == nil && !requestingPermission && previewToken == nil else { return }
        let panel = NSOpenPanel()
        panel.canChooseFiles = false; panel.canChooseDirectories = true; panel.allowsMultipleSelection = false
        NSApp.activate(ignoringOtherApps: true)
        if panel.runModal() == .OK, let url = panel.url {
            folder = url.path; reviewing = false; dashboardURL = nil
            editAccess.state = .off
            display("Project selected", folder)
        }
    }
    @objc func toggle() {
        guard work == nil && !requestingPermission && previewToken == nil else { NSSound.beep(); return }
        if recorder != nil { finishRecording(); return }
        if folder.isEmpty { chooseFolder(); return }
        confirmation = reviewing
        if reviewing { pendingGoal = text.string }
        else { editAccess.state = .off; dashboardURL = nil }
        speech.stopSpeaking(at: .immediate)
        requestingPermission = true
        sendButton.isEnabled = false
        let token = UUID(); permissionToken = token
        AVCaptureDevice.requestAccess(for: .audio) { granted in
            DispatchQueue.main.async {
                guard self.permissionToken == token else { return }
                self.requestingPermission = false
                if granted { self.beginRecording() }
                else { self.reviewing = false; self.display("Microphone permission needed", "Allow Flunky Voice in System Settings → Privacy & Security → Microphone, then try again.") }
            }
        }
    }
    func beginRecording() {
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent("flunky-voice-\(UUID().uuidString)")
        do {
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
            audioURL = directory.appendingPathComponent("request.wav")
            recorder = try AVAudioRecorder(url: audioURL!, settings: [AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: 16000, AVNumberOfChannelsKey: 1, AVLinearPCMBitDepthKey: 16, AVLinearPCMIsFloatKey: false, AVLinearPCMIsBigEndianKey: false])
            guard recorder!.record() else { throw NSError(domain: "Flunky", code: 1) }
            recorder?.isMeteringEnabled = true
            meterTimer = Timer.scheduledTimer(withTimeInterval: 0.06, repeats: true) { [weak self] _ in
                guard let self = self, let recorder = self.recorder else { return }
                recorder.updateMeters()
                self.meter.doubleValue = Double(max(0, min(1, (recorder.averagePower(forChannel: 0) + 55) / 55)))
            }
            status.button?.title = "● Listening"
            display(confirmation ? "Say send or cancel" : "Listening…", "Speak now. Control+A, then S stops recording.\nAutomatically stops after 30 seconds.")
            recordTimer = Timer.scheduledTimer(withTimeInterval: 30, repeats: false) { _ in self.finishRecording() }
        } catch { reviewing = false; cleanAudio(); display("Recording failed", "Check your selected microphone and microphone permissions.") }
    }
    func cleanAudio() {
        recordTimer?.invalidate(); meterTimer?.invalidate(); recorder?.stop(); recorder = nil
        status.button?.title = "Flunky"
        if let url = audioURL { try? FileManager.default.removeItem(at: url.deletingLastPathComponent()) }; audioURL = nil
    }
    func finishRecording() {
        recordTimer?.invalidate(); meterTimer?.invalidate(); recorder?.stop(); recorder = nil
        guard let url = audioURL else { return }
        status.button?.title = "Transcribing…"
        display("Transcribing…", "Turning your recording into text on this Mac.", working: true)
        let vocabulary = confirmation ? "send, cancel" :
            URL(fileURLWithPath: folder).lastPathComponent + ", " + projectVocabulary
        bridge(["action": "transcribe", "audio": url.path, "language": confirmation ? "en" : requestLanguage,
                "vocabulary": vocabulary]) { ok, result, _ in
            self.cleanAudio()
            let wasConfirmation = self.confirmation
            self.confirmation = false
            if !ok { self.reviewing = false; self.editAccess.state = .off; self.display("Could not understand", result); self.say("I couldn't understand that. Please try again."); return }
            if wasConfirmation {
                let words = result.lowercased().trimmingCharacters(in: .whitespacesAndNewlines.union(.punctuationCharacters))
                if ["send", "send it", "yes", "yes send it", "go ahead"].contains(words) {
                    self.text.string = self.pendingGoal; self.send()
                } else if ["cancel", "stop", "no", "cancel it"].contains(words) { self.cancel() }
                else { self.review(self.pendingGoal); self.say("Please say send or cancel.") }
            } else { self.review(result) }
        }
    }
    func review(_ goal: String) {
        reviewing = true; pendingGoal = goal
        display("Your request — ready to send", goal)
        say("Here’s what I heard. \(goal). Use the shortcut again to say send or cancel.")
    }
    @objc func send() {
        if let token = previewToken { finishPreview(token, apply: true); return }
        if let url = dashboardURL { NSWorkspace.shared.open(url); return }
        guard reviewing && work == nil && recorder == nil && !requestingPermission && !confirmation else { return }
        let goal = text.string.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !goal.isEmpty && goal.count <= 4000 else { return }
        if let action = serviceAction(goal) { runServices(action); return }
        let access = editAccess.state == .on ? "preview" : "read"
        let token = UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
        reviewing = false
        display("Working on it…", goal, working: true)
        say("I'm working on it.")
        status.button?.title = "Flunky · Working"
        bridge(["action": "run", "folder": folder, "goal": goal, "access": access, "token": token, "codex": config["codex"] ?? "codex"]) { ok, result, details in
            self.previewToken = details["preview"] as? String
            self.editAccess.state = .off
            if self.previewToken != nil {
                self.display("Review proposed edits", result)
                self.say("Your edit preview is ready. Review the changes, then choose Apply changes or Discard.")
            } else {
                self.display(ok ? "Codex result" : "Task needs attention", result)
                self.say(String(result.prefix(550)))
            }
        }
    }
    func finishPreview(_ token: String, apply: Bool) {
        guard work == nil else { return }
        let action = apply ? "apply" : "discard"
        display(apply ? "Applying changes…" : "Discarding preview…", "", working: true)
        bridge(["action": action, "token": token, "folder": folder]) { ok, result, _ in
            self.previewToken = nil
            self.display(ok ? (apply ? "Changes applied" : "Preview discarded") : "Preview needs attention", result)
            self.say(result)
        }
    }

    func bridge(_ request: [String: String], completion: @escaping (Bool, String, [String: Any]) -> Void) {
        let task = Process(); let input = Pipe(); let output = Pipe()
        task.executableURL = URL(fileURLWithPath: config["python"] ?? "")
        task.arguments = ["-m", "cli.ai.desktop"]
        task.standardInput = input; task.standardOutput = output; task.standardError = FileHandle.nullDevice
        var env = ProcessInfo.processInfo.environment
        env["PYTHONUNBUFFERED"] = "1"
        task.environment = env
        do {
            try task.run(); work = task
            input.fileHandleForWriting.write(try JSONSerialization.data(withJSONObject: request))
            try? input.fileHandleForWriting.close()
        } catch { completion(false, "Could not start Flunky's local runtime. Reinstall the desktop app.", [:]); return }
        DispatchQueue.global().async {
            let data = output.fileHandleForReading.readDataToEndOfFile()
            task.waitUntilExit()
            let result = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
            DispatchQueue.main.async {
                guard self.work === task else { return }
                self.work = nil; self.status.button?.title = "Flunky"
                completion(result?["ok"] as? Bool ?? false, result?["text"] as? String ?? "The task stopped unexpectedly. Please try again.", result ?? [:])
            }
        }
    }
    @objc func cancel() {
        if let token = previewToken { finishPreview(token, apply: false); return }
        dashboardURL = nil
        permissionToken = UUID(); requestingPermission = false
        work?.terminate(); work = nil; cleanAudio(); reviewing = false; confirmation = false
        status.button?.title = "Flunky"
        editAccess.state = .off
        display("Stopped", "Start talking when you’re ready for another request.")
        say("Cancelled.")
    }
    @objc func quit() { work?.terminate(); cleanAudio(); NSApp.terminate(nil) }
    func applicationWillTerminate(_ notification: Notification) { work?.terminate(); cleanAudio(); clearChord(); if let monitor = localKeyMonitor { NSEvent.removeMonitor(monitor) }; if let key = firstKey { UnregisterEventHotKey(key) } }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let delegate = FlunkyApp()
app.delegate = delegate
app.run()

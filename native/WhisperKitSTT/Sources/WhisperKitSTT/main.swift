import Foundation
import WhisperKit
import CoreML

// stdout is a JSON-lines protocol. Send all SDK/Swift print output to stderr.
let protocolOutput = FileHandle(fileDescriptor: dup(STDOUT_FILENO), closeOnDealloc: true)
let outputLock = NSLock()
dup2(STDERR_FILENO, STDOUT_FILENO)

func send(_ value: [String: Any]) throws {
    let data = try JSONSerialization.data(withJSONObject: value, options: [.sortedKeys])
    outputLock.lock()
    defer { outputLock.unlock() }
    protocolOutput.write(data)
    protocolOutput.write(Data([10]))
}

// Decoder callbacks run in detached tasks and can arrive out of order. Close
// each stream before its response so no old token can leak into the next request.
final class LiveProgress: @unchecked Sendable {
    private let lock = NSLock()
    private var active = true
    private var tokenCount = 0
    private let id: Int

    init(id: Int) { self.id = id }

    func update(_ progress: TranscriptionProgress) {
        lock.lock()
        defer { lock.unlock() }
        let text = progress.text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard active, !text.isEmpty, progress.tokens.count > tokenCount else { return }
        tokenCount = progress.tokens.count
        try? send(["type": "partial", "id": id, "text": text])
    }

    func finish() {
        lock.lock()
        active = false
        lock.unlock()
    }
}

struct Request: Decodable {
    let id: Int
    let audio: String // base64 little-endian signed 16-bit mono PCM, 16 kHz
    let language: String?
    let final: Bool
}

do {
    let env = ProcessInfo.processInfo.environment
    let model = env["WHISPERKIT_MODEL"] ?? "openai_whisper-large-v3"
    let cache = URL(fileURLWithPath: env["WHISPERKIT_CACHE_DIR"] ?? "data/whisperkit", isDirectory: true)
    try FileManager.default.createDirectory(at: cache, withIntermediateDirectories: true)
    // Reuse a complete local download without asking the model hub again.
    let cachedModel = cache.appendingPathComponent("models/argmaxinc/whisperkit-coreml/\(model)")
    let requiredFiles = ["config.json", "MelSpectrogram.mlmodelc/model.mil",
                         "AudioEncoder.mlmodelc/weights/weight.bin",
                         "TextDecoder.mlmodelc/weights/weight.bin"]
    let isCached = requiredFiles.allSatisfy {
        FileManager.default.fileExists(atPath: cachedModel.appendingPathComponent($0).path)
    }
    let localModel = env["WHISPERKIT_MODEL_PATH"] ?? (isCached ? cachedModel.path : nil)
    // Large-v3 can execute poorly on the default Neural Engine route on this
    // Mac. Keep the route configurable and measure actual on-device timings.
    let route = env["WHISPERKIT_COMPUTE_UNITS"] ?? "default"
    let liveFallbacks = max(0, min(2, Int(env["WHISPERKIT_TEMPERATURE_FALLBACKS"] ?? "0") ?? 0))
    let encoderGPU = route == "gpu" || route == "gpu_encoder"
    let compute = encoderGPU ? ModelComputeOptions(audioEncoderCompute: .cpuAndGPU,
        textDecoderCompute: route == "gpu" ? .cpuAndGPU : .cpuAndNeuralEngine) : ModelComputeOptions()
    let pipe = try await WhisperKit(WhisperKitConfig(
        model: model,
        downloadBase: cache,
        modelFolder: localModel,
        tokenizerFolder: cache,
        computeOptions: compute,
        verbose: false,
        logLevel: .error,
        prewarm: true,
        load: true,
        download: localModel == nil
    ))
    // Specialization alone doesn't warm the first decoder invocation.
    // Do it before announcing readiness so the first live partial isn't delayed.
    if env["WHISPERKIT_WARMUP"] == "1" {
      _ = try await pipe.transcribe(
        audioArray: [Float](repeating: 0, count: 16000),
        decodeOptions: DecodingOptions(language: "en", temperatureFallbackCount: 0,
                                      sampleLength: 8, skipSpecialTokens: true,
                                      windowClipTime: 0,
                                      concurrentWorkerCount: 1)
      )
    }
    try send(["type": "ready", "model": model, "sample_rate": 16000,
              "compute_units": route])

    while let line = readLine() {
        var requestID = -1
        do {
            let request = try JSONDecoder().decode(Request.self, from: Data(line.utf8))
            requestID = request.id
            guard let pcm = Data(base64Encoded: request.audio), pcm.count % 2 == 0 else {
                throw NSError(domain: "WhisperKitSTT", code: 1,
                              userInfo: [NSLocalizedDescriptionKey: "Expected base64 PCM16 audio"])
            }
            let samples: [Float] = stride(from: 0, to: pcm.count, by: 2).map { index in
                let value = UInt16(pcm[index]) | (UInt16(pcm[index + 1]) << 8)
                return Float(Int16(bitPattern: value)) / 32768.0
            }
            let options = DecodingOptions(
                language: request.language,
                temperatureFallbackCount: request.final ? liveFallbacks : 0,
                detectLanguage: request.language == nil,
                skipSpecialTokens: true,
                wordTimestamps: true,
                windowClipTime: request.final ? 1.0 : 0,
                concurrentWorkerCount: 1,
                chunkingStrategy: .vad
            )
            let progress = LiveProgress(id: request.id)
            defer { progress.finish() }
            let callback: TranscriptionCallback = { update in
                progress.update(update)
                return nil
            }
            let results = try await pipe.transcribe(audioArray: samples, decodeOptions: options,
                                                    callback: request.final ? nil : callback)
            progress.finish()
            let segments = results.flatMap(\.segments)
            let words = segments.flatMap { $0.words ?? [] }.map { word -> [String: Any] in
                ["word": word.word, "start": word.start, "end": word.end,
                 "probability": word.probability]
            }
            let timings = results.map(\.timings)
            try send(["type": "transcription", "id": request.id,
                      "text": results.map(\.text).joined(separator: " ").trimmingCharacters(in: .whitespacesAndNewlines),
                      "words": words, "language": results.first?.language ?? request.language ?? "",
                      "is_final": request.final,
                      "timings": ["encoding_seconds": timings.reduce(0) { $0 + $1.encoding },
                                  "decoding_seconds": timings.reduce(0) { $0 + $1.decodingLoop },
                                  "alignment_seconds": timings.reduce(0) { $0 + $1.decodingWordTimestamps },
                                  "fallbacks": timings.reduce(0) { $0 + $1.totalDecodingFallbacks },
                                  "windows": timings.reduce(0) { $0 + $1.totalDecodingWindows }]])
        } catch {
            try send(["type": "error", "id": requestID, "error": error.localizedDescription])
        }
    }
} catch {
    try? send(["type": "error", "error": error.localizedDescription])
    exit(1)
}

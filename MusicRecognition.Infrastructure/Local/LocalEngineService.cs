using System.Text.Json;
using MusicRecognition.Application.DTOs;
using MusicRecognition.Application.Exceptions;
using MusicRecognition.Infrastructure.Configuration;

namespace MusicRecognition.Infrastructure.Local;

// 读取本机 runtime.json 并逐项检查关键文件。
// 状态检查、受限清理和引擎删除在本类完成；安装/修复由 LocalEngineProvisioner 在后台执行。
public sealed class LocalEngineService(LocalHostOptions host, RecognitionOptions recognition)
{
    public LocalEngineStatusView GetStatus()
    {
        if (!OperatingSystem.IsWindows())
            return new LocalEngineStatusView(host.Enabled, "unsupported", null, null, null, null, null,
                [new LocalEngineCheckView("platform", "unsupported", null)]);

        var root = host.ResolveRuntimeRoot();
        var manifestPath = Path.Combine(root, "runtime.json");
        if (!File.Exists(manifestPath))
            return new LocalEngineStatusView(host.Enabled, "missing", null, null, null, null, null,
                [new LocalEngineCheckView("runtime", "missing", null)]);

        JsonDocument document;
        try
        {
            document = JsonDocument.Parse(File.ReadAllText(manifestPath));
        }
        catch (JsonException)
        {
            return new LocalEngineStatusView(host.Enabled, "incomplete", null, null, null, null, null,
                [new LocalEngineCheckView("runtime", "invalid", null)]);
        }

        using (document)
        {
            var rootElement = document.RootElement;
            var declaredRoot = RootText(rootElement, "runtimeRoot");
            var engineRoot = Text(rootElement, "engine", "root");
            var engineSource = Text(rootElement, "engine", "source");
            var engineVersion = Text(rootElement, "engine", "version");
            var javaPath = Text(rootElement, "engine", "java");
            var adapterVersion = Text(rootElement, "adapter", "version");
            var adapterClasses = Text(rootElement, "adapter", "classes");
            var adapterHash = Text(rootElement, "adapter", "classSha256");
            var pythonPath = Text(rootElement, "python", "executable");
            var pythonVersion = Text(rootElement, "python", "version");
            var popplerPath = Text(rootElement, "poppler", "executable");
            var popplerVersion = Text(rootElement, "poppler", "version");
            var fontPath = Text(rootElement, "font", "path");
            var generatedAt = DateTimeOffset.TryParse(RootText(rootElement, "generatedAt"), out var parsed) ? parsed : (DateTimeOffset?)null;

            // 受管组件必须落在 runtime 根内；只有用户显式选择的已有 Audiveris 安装允许位于根外。
            var rootMatches = string.IsNullOrWhiteSpace(declaredRoot) || SamePath(declaredRoot, root);
            var externalEngine = RuntimePathGuard.IsExternalEngine(engineSource);
            var engineExists = Exists(engineRoot, "Audiveris.exe");
            var enginePathOk = engineExists && (externalEngine || RuntimePathGuard.IsWithin(engineRoot, root));
            var javaExists = Exists(javaPath);
            var javaPathOk = javaExists && RuntimePathGuard.IsWithin(javaPath, engineRoot);
            var adapterFile = string.IsNullOrWhiteSpace(adapterClasses)
                ? null
                : Path.Combine(adapterClasses, "musicrecognition", "poc", "ExportNotes.class");
            var adapterExists = adapterFile is not null && File.Exists(adapterFile);
            var adapterPathOk = adapterExists && RuntimePathGuard.IsWithin(adapterClasses, root);
            var adapterHashOk = adapterPathOk && !string.IsNullOrWhiteSpace(adapterHash) &&
                string.Equals(RuntimePathGuard.Sha256(adapterFile), adapterHash, StringComparison.OrdinalIgnoreCase);
            var pythonExists = Exists(pythonPath);
            var pythonPathOk = pythonExists && RuntimePathGuard.IsWithin(pythonPath, root);
            var popplerExists = Exists(popplerPath);
            var popplerPathOk = popplerExists && RuntimePathGuard.IsWithin(popplerPath, root);
            var fontExists = Exists(fontPath);
            var fontPathOk = fontExists && RuntimePathGuard.IsWithin(fontPath, root);

            var checks = new List<LocalEngineCheckView>
            {
                new("runtime", rootMatches ? "ok" : "invalid", null),
                PathCheck("engine", engineExists, enginePathOk),
                PathCheck("java", javaExists, javaPathOk),
                HashCheck("adapter", adapterExists, adapterPathOk, adapterHashOk),
                PathCheck("python", pythonExists, pythonPathOk),
                PathCheck("poppler", popplerExists, popplerPathOk),
                PathCheck("font", fontExists, fontPathOk),
                Check("opencv", Boolean(rootElement, "python", "openCv") ? "ok" : "skipped"),
                DiskCheck(root),
            };
            if (string.IsNullOrWhiteSpace(engineVersion) || !string.Equals(engineVersion, host.ExpectedEngineVersion, StringComparison.OrdinalIgnoreCase))
                checks.Add(new LocalEngineCheckView("version", "warning", null));

            var missing = checks.Any(check => check.Id is "runtime" or "engine" or "java" or "adapter" or "python" or "poppler" or "font" && check.Status is "missing" or "invalid")
                || checks.Any(check => check.Id == "version" && check.Status == "warning");
            var state = missing ? "incomplete" : "ready";
            return new LocalEngineStatusView(host.Enabled, state, engineVersion, adapterVersion, pythonVersion, popplerVersion, generatedAt, checks);
        }
    }

    public LocalEngineStorageView GetStorage()
    {
        var runtime = host.ResolveRuntimeRoot();
        var cache = Size(Path.Combine(runtime, "cache"));
        var logs = Size(Path.Combine(recognition.DataRoot, "logs"));
        return new LocalEngineStorageView(cache.Bytes, cache.Files, logs.Bytes, logs.Files);
    }

    // 删除托管引擎：只移除 Audiveris 目录和 runtime.json，保留 Python、Poppler、字体与缓存。
    // 用户显式选择的已有安装不归应用所有，拒绝删除。
    public LocalEngineStatusView DeleteEngine()
    {
        if (!OperatingSystem.IsWindows())
            throw new RequestFailure(400, "local-engine-unsupported", "本机引擎删除只支持 Windows。");

        var root = host.ResolveRuntimeRoot();
        var manifestPath = Path.Combine(root, "runtime.json");
        var managedRoot = Path.Combine(root, "engines", "audiveris");

        if (File.Exists(manifestPath))
        {
            JsonDocument document;
            try
            {
                document = JsonDocument.Parse(File.ReadAllText(manifestPath));
            }
            catch (JsonException)
            {
                throw new RequestFailure(409, "local-engine-manifest-invalid", "本机运行清单已损坏，无法确认引擎位置。");
            }
            catch (IOException)
            {
                throw new RequestFailure(409, "local-engine-delete-busy", "运行清单正在使用，请先停止识谱任务后重试。");
            }
            catch (UnauthorizedAccessException)
            {
                throw new RequestFailure(409, "local-engine-delete-denied", "没有权限读取本机运行清单。");
            }

            using (document)
            {
                var engineRoot = Text(document.RootElement, "engine", "root");
                var source = Text(document.RootElement, "engine", "source");
                if (RuntimePathGuard.IsExternalEngine(source))
                    throw new RequestFailure(409, "local-engine-external", "当前使用已有 Audiveris 安装，不能在应用内删除。");
                if (!string.IsNullOrWhiteSpace(engineRoot) &&
                    !SamePath(engineRoot, managedRoot) &&
                    !RuntimePathGuard.IsWithin(engineRoot, managedRoot))
                    throw new RequestFailure(409, "local-engine-path-invalid", "引擎目录不在本机运行时目录内。");
            }
        }

        DeleteDirectory(managedRoot);
        if (File.Exists(manifestPath))
        {
            try { File.Delete(manifestPath); }
            catch (IOException) { throw new RequestFailure(409, "local-engine-delete-busy", "运行清单正在使用，请先停止识谱任务后重试。"); }
            catch (UnauthorizedAccessException) { throw new RequestFailure(409, "local-engine-delete-denied", "没有权限删除本机运行清单。"); }
        }

        return GetStatus();
    }

    private static void DeleteDirectory(string path)
    {
        if (!Directory.Exists(path)) return;
        if (IsReparsePoint(path))
            throw new RequestFailure(409, "local-engine-delete-unsafe", "引擎目录是链接，已停止删除。");
        try { Directory.Delete(path, true); }
        catch (IOException) { throw new RequestFailure(409, "local-engine-delete-busy", "引擎文件正在使用，请先停止识谱任务后重试。"); }
        catch (UnauthorizedAccessException) { throw new RequestFailure(409, "local-engine-delete-denied", "没有权限删除引擎文件。"); }
    }

    public LocalEngineStorageView Cleanup(LocalEngineCleanupRequest request)
    {
        var runtime = host.ResolveRuntimeRoot();
        if (request.Cache)
        {
            var cache = Path.Combine(runtime, "cache");
            if (Directory.Exists(cache))
            {
                foreach (var entry in Directory.EnumerateFileSystemEntries(cache))
                {
                    if (IsReparsePoint(entry)) continue;
                    try { if (Directory.Exists(entry)) Directory.Delete(entry, true); else File.Delete(entry); }
                    catch (IOException) { }
                    catch (UnauthorizedAccessException) { }
                }
            }
        }
        if (request.Logs)
        {
            var logs = Path.Combine(recognition.DataRoot, "logs");
            if (Directory.Exists(logs))
            {
                foreach (var file in Directory.EnumerateFiles(logs, "*.log"))
                {
                    if (IsReparsePoint(file)) continue;
                    try { File.Delete(file); } catch (IOException) { } catch (UnauthorizedAccessException) { }
                }
            }
        }
        return GetStorage();
    }

    private static (long Bytes, int Files) Size(string path)
    {
        if (!Directory.Exists(path) || IsReparsePoint(path)) return (0, 0);
        long bytes = 0; var files = 0;
        var options = new EnumerationOptions
        {
            RecurseSubdirectories = true,
            IgnoreInaccessible = true,
            AttributesToSkip = FileAttributes.ReparsePoint,
        };
        try
        {
            foreach (var file in Directory.EnumerateFiles(path, "*", options))
            {
                try { bytes += new FileInfo(file).Length; files++; } catch (IOException) { } catch (UnauthorizedAccessException) { }
            }
        }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
        return (bytes, files);
    }

    private static LocalEngineCheckView Check(string id, bool present) => new(id, present ? "ok" : "missing", null);

    private static LocalEngineCheckView Check(string id, string status) => new(id, status, null);

    private static LocalEngineCheckView PathCheck(string id, bool exists, bool pathOk) =>
        new(id, !exists ? "missing" : pathOk ? "ok" : "invalid", null);

    private static LocalEngineCheckView HashCheck(string id, bool exists, bool pathOk, bool hashOk) =>
        new(id, !exists ? "missing" : pathOk && hashOk ? "ok" : "invalid", null);

    private static bool SamePath(string? left, string? right)
    {
        if (string.IsNullOrWhiteSpace(left) || string.IsNullOrWhiteSpace(right)) return false;
        try
        {
            return string.Equals(Path.GetFullPath(left), Path.GetFullPath(right), StringComparison.OrdinalIgnoreCase);
        }
        catch (ArgumentException) { return false; }
        catch (NotSupportedException) { return false; }
        catch (PathTooLongException) { return false; }
    }

    private static bool IsReparsePoint(string path)
    {
        try { return (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0; }
        catch (IOException) { return true; }
        catch (UnauthorizedAccessException) { return true; }
    }

    private static bool Exists(string? directory, params string[] relative)
    {
        if (string.IsNullOrWhiteSpace(directory)) return false;
        var path = relative.Length == 0 ? directory : Path.Combine([directory, .. relative]);
        return File.Exists(path);
    }

    private static bool Exists(string? file) => !string.IsNullOrWhiteSpace(file) && File.Exists(file);

    private static string? RootText(JsonElement root, string name) =>
        root.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String ? value.GetString() : null;

    private static string? Text(JsonElement root, string section, string name)
    {
        return root.TryGetProperty(section, out var group) && group.ValueKind == JsonValueKind.Object &&
               group.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String
            ? value.GetString()
            : null;
    }

    private static bool Boolean(JsonElement root, string section, string name)
    {
        return root.TryGetProperty(section, out var group) && group.ValueKind == JsonValueKind.Object &&
               group.TryGetProperty(name, out var value) && value.ValueKind is JsonValueKind.True;
    }

    private static LocalEngineCheckView DiskCheck(string root)
    {
        try
        {
            var path = Path.GetPathRoot(root);
            if (string.IsNullOrWhiteSpace(path)) return new LocalEngineCheckView("disk", "warning", null);
            var free = new DriveInfo(path).AvailableFreeSpace;
            return new LocalEngineCheckView("disk", free >= 512L * 1024 * 1024 ? "ok" : "warning", null);
        }
        catch (IOException) { return new LocalEngineCheckView("disk", "warning", null); }
        catch (UnauthorizedAccessException) { return new LocalEngineCheckView("disk", "warning", null); }
    }
}

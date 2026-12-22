using System.Text.Json;

namespace MusicRecognition.Infrastructure.Configuration.Layout;

// 本机 runtime.json 的解析结果：开发 AppHost 的可选 LocalRuntime 模式用它把每用户工具路径
// 注入 API/Worker，同时校验安装/修复后的运行时文件确实存在。
public sealed record LocalRuntimeManifest(
    string RuntimeRoot,
    string EngineVersion,
    string EngineRoot,
    string AdapterClasses,
    string Python,
    string Pdftoppm,
    string Font)
{
    public static LocalRuntimeManifest Read(string runtimeRoot)
    {
        var layout = LayoutResolver.ResolveRuntime(runtimeRoot);
        if (!File.Exists(layout.ManifestPath))
            throw new InvalidOperationException($"Local runtime manifest was not found: {layout.ManifestPath}. Run scripts/setup/bootstrap-local-runtime.ps1 -RuntimeRoot \"{layout.RuntimeRoot}\" -WithOpenCV first.");

        JsonDocument document;
        try
        {
            document = JsonDocument.Parse(File.ReadAllText(layout.ManifestPath));
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or JsonException)
        {
            throw new InvalidOperationException($"Could not read local runtime manifest {layout.ManifestPath}: {error.Message}", error);
        }

        using (document)
        {
            var root = document.RootElement;
            if (root.ValueKind != JsonValueKind.Object || ReadString(root, "status") != "ready")
                throw new InvalidOperationException($"Local runtime manifest {layout.ManifestPath} is not ready.");

            var engine = RequireObject(root, "engine");
            var adapter = RequireObject(root, "adapter");
            var python = RequireObject(root, "python");
            var poppler = RequireObject(root, "poppler");
            var font = RequireObject(root, "font");
            var manifest = new LocalRuntimeManifest(
                layout.RuntimeRoot,
                ReadString(engine, "version"),
                ResolvePath(ReadString(engine, "root"), layout.RuntimeRoot),
                ResolvePath(ReadString(adapter, "classes"), layout.RuntimeRoot),
                ResolvePath(ReadString(python, "executable"), layout.RuntimeRoot),
                ResolvePath(ReadString(poppler, "executable"), layout.RuntimeRoot),
                ResolvePath(ReadString(font, "path"), layout.RuntimeRoot));

            RequireDirectory(manifest.EngineRoot, "engine");
            RequireFile(Path.Combine(manifest.EngineRoot, "runtime", "bin", OperatingSystem.IsWindows() ? "java.exe" : "java"), "engine Java runtime");
            RequireDirectory(manifest.AdapterClasses, "adapter classes");
            RequireFile(Path.Combine(manifest.AdapterClasses, "musicrecognition", "poc", "ExportNotes.class"), "adapter ExportNotes.class");
            RequireFile(manifest.Python, "Python");
            RequireFile(manifest.Pdftoppm, "Poppler pdftoppm");
            RequireFile(manifest.Font, "music font");
            return manifest;
        }
    }

    private static JsonElement RequireObject(JsonElement parent, string name)
    {
        if (!parent.TryGetProperty(name, out var value) || value.ValueKind != JsonValueKind.Object)
            throw new InvalidOperationException($"Local runtime manifest is missing an object '{name}'.");
        return value;
    }

    private static string ReadString(JsonElement parent, string name)
    {
        if (!parent.TryGetProperty(name, out var value) || value.ValueKind != JsonValueKind.String || string.IsNullOrWhiteSpace(value.GetString()))
            throw new InvalidOperationException($"Local runtime manifest is missing a non-empty string '{name}'.");
        return value.GetString()!.Trim();
    }

    private static string ResolvePath(string path, string runtimeRoot)
    {
        return Path.IsPathFullyQualified(path)
            ? LayoutPaths.NormalizeAbsolute(path)
            : LayoutPaths.ResolvePath(path, runtimeRoot);
    }

    private static void RequireDirectory(string path, string label)
    {
        if (!Directory.Exists(path))
            throw new InvalidOperationException($"Local runtime {label} directory was not found: {path}");
    }

    private static void RequireFile(string path, string label)
    {
        if (!File.Exists(path))
            throw new InvalidOperationException($"Local runtime {label} file was not found: {path}");
    }
}
